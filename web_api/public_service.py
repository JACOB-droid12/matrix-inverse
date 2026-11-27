"""Explicit local/public configuration and request-scoped visitor identity."""
import hashlib
import hmac
import os
import secrets
from urllib.parse import urlparse
from starlette.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from web_api.service_store import visitor

def trusted_origins(origin):
    origins = {origin}
    if os.environ.get('MATRIX_SERVERLESS') == '1':
        for key in ('VERCEL_URL', 'VERCEL_BRANCH_URL'):
            host = os.environ.get(key, '')
            if host.endswith('.vercel.app') and all(c.isalnum() or c in '.-' for c in host):
                origins.add('https://' + host)
    return origins


def configuration():
    public=os.environ.get('MATRIX_PUBLIC','0')=='1'
    origin=os.environ.get('MATRIX_ORIGIN','')
    secret=os.environ.get('MATRIX_SESSION_SECRET','')
    if public:
        parsed=urlparse(origin)
        if parsed.scheme!='https' or not parsed.hostname or parsed.path not in ('','/') or parsed.query or parsed.fragment or parsed.username:
            raise RuntimeError('MATRIX_ORIGIN must be the exact HTTPS public origin.')
        if len(secret)<32:raise RuntimeError('Set MATRIX_SESSION_SECRET to a stable random secret of at least 32 characters.')
        if os.environ.get('MATRIX_SERVERLESS') == '1':
            if not os.environ.get('DATABASE_URL'):raise RuntimeError('Set DATABASE_URL to the private Postgres connection.')
        elif not os.environ.get('MATRIX_DATA_PATH'):raise RuntimeError('Set MATRIX_DATA_PATH to a persistent private data volume.')
    return public,origin.rstrip('/'),secret

async def identity(request,call_next):
    public,origin,secret=request.app.state.public_config
    if not public:return await call_next(request)
    cookie=request.cookies.get('matrix_visitor','');parts=cookie.split('.')
    valid=False
    if len(parts)==2 and len(parts[0])==43:
        expected=hmac.new(secret.encode(),parts[0].encode(),hashlib.sha256).hexdigest()
        valid=hmac.compare_digest(parts[1],expected)
    key=parts[0] if valid else secrets.token_urlsafe(32)
    if request.method in ('POST','PUT','PATCH','DELETE'):
        if request.headers.get('origin') not in trusted_origins(origin):
            return JSONResponse({'error':{'code':'origin_rejected','message':'Open this action from the website.'}},status_code=403)
        address=request.client.host if request.client else 'unknown'
        network_key=hmac.new(secret.encode(),address.encode(),hashlib.sha256).hexdigest()
        try:
            admitted = await run_in_threadpool(request.app.state.store.admit_network, network_key)
        except Exception:
            return JSONResponse({'error':{'code':'service_unavailable','message':'The service is temporarily unavailable. Retry shortly.'}},status_code=503,headers={'Retry-After':'5'})
        if not admitted:
            return JSONResponse({'error':{'code':'rate_limit','message':'Too many requests from this network. Retry in a minute.'}},status_code=429,headers={'Retry-After':'60'})
    token=visitor.set(key)
    try:
        response=await call_next(request)
        if not valid:
            signed=key+'.'+hmac.new(secret.encode(),key.encode(),hashlib.sha256).hexdigest()
            response.set_cookie('matrix_visitor',signed,httponly=True,secure=True,samesite='lax',max_age=30*86400,path='/')
        if request.url.path.startswith('/api/') or request.url.path.startswith('/s/'):
            response.headers['Cache-Control']='no-store'
            response.headers['Referrer-Policy']='no-referrer'
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['X-Frame-Options']='DENY'
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
        if request.url.path == '/redoc':
            response.headers['Content-Security-Policy'] += "; worker-src 'self' blob:"
        return response
    finally:visitor.reset(token)
