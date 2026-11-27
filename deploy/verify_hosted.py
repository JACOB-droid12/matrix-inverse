"""Exercise the deployed public contract, optionally through authenticated Vercel curl."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile


def verify(base, protected=False):
    import httpx
    base=base.rstrip('/')
    with tempfile.TemporaryDirectory(prefix='matrix-verify-') as temp, httpx.Client(base_url=base,timeout=160) as client:
        def request(path, method='GET', data=None, visitor='one', origin=None):
            if protected:
                jar=str(Path(temp)/(visitor+'.cookies'))
                args=[shutil.which('npx.cmd') or 'npx','--yes','vercel@64.5.0','curl',base+path,'--scope','marvillarq20-3593s-projects','--','-sS','-X',method,'-b',jar,'-c',jar,'-w','%{http_code}']
                if method!='GET':args+=['-H','Origin: '+(origin or base)]
                if data is not None:
                    payload=Path(temp)/'payload.json';payload.write_text(json.dumps(data),encoding='utf-8')
                    args+=['-H','Content-Type: application/json','--data-binary','@'+str(payload)]
                result=subprocess.run(args,capture_output=True,timeout=180)
                if result.returncode:raise RuntimeError('Authenticated deployment request failed.')
                return int(result.stdout[-3:]),result.stdout[:-3]
            headers={'Origin':origin or base} if method!='GET' else {}
            # Independent cookie jar for the outsider ownership test.
            target=client if visitor=='one' else httpx.Client(base_url=base,timeout=30)
            try:
                r=target.request(method,path,json=data,headers=headers)
                return r.status_code,r.content
            finally:
                if target is not client:target.close()

        def checked(path,method='GET',data=None,expected=200,**kwargs):
            status,body=request(path,method,data,**kwargs)
            assert status==expected,(path,status,body[:250])
            return body

        assert json.loads(checked('/health/ready'))['status']=='ok'
        print('Hosted readiness passed.',flush=True)
        problem={'a':[['2','1'],['1','3']],'labels':['x','y']}
        key=json.loads(checked('/api/matrices/inverse/jobs','POST',problem,202))['id']
        status=json.loads(checked('/api/jobs/'+key))
        assert status['state']=='succeeded',status
        result=json.loads(checked('/api/inverse/jobs/'+key+'/result'))
        assert result['inverse']==[['3/5','-1/5'],['-1/5','2/5']],result
        checked('/api/jobs/'+key,expected=404,visitor='two')
        assert checked('/api/inverse/jobs/'+key+'/report?format=pdf').startswith(b'%PDF')
        print('Hosted exact inverse, ownership isolation, and PDF passed.',flush=True)
        p={'task':'reduction','a':[['1','2','3'],['2','4','6']],'labels':['x','y','z']}
        other=json.loads(checked('/api/workspace/jobs','POST',p,202))['id']
        assert json.loads(checked('/api/jobs/'+other))['state']=='succeeded'
        assert json.loads(checked('/api/workspace/jobs/'+other+'/result'))['rank']==1
        print('Hosted rectangular row reduction passed.',flush=True)
        study={'task':'method','a':problem['a']}
        other=json.loads(checked('/api/study/jobs','POST',study,202))['id']
        assert json.loads(checked('/api/jobs/'+other))['state']=='succeeded'
        checked('/api/workspace/jobs/'+other+'/result')
        print('Hosted study calculation passed.',flush=True)
        link=json.loads(checked('/api/shares','POST',{'task':'inverse','problem':problem,'jobId':key},201))
        checked('/api/shares/'+link['id'],visitor='two')
        checked('/api/shares/'+link['id'],'DELETE',{'token':link['revokeToken']})
        checked('/api/shares/'+link['id'],expected=404)
        checked('/api/matrices/inverse/jobs','POST',{'a':[['1/0']],'labels':['x']},422)
        checked('/api/matrices/inverse/jobs','POST',problem,403,origin='https://invalid.example')
        print('Hosted sharing, revocation, input validation, and origin rejection passed.',flush=True)
        for path in ('/','/inverse','/solve','/reduction','/understand','/investigations','/learning','/study','/study?tab=saved'):
            assert b'<div id="root"' in checked(path)
        print('Hosted SPA entry routes passed.',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('url');parser.add_argument('--protected',action='store_true')
    args=parser.parse_args();verify(args.url,args.protected)
