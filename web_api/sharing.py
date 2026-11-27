"""Allowlisted immutable snapshots; no client answers or notes are trusted."""
from fastapi import APIRouter,HTTPException,Request
from pydantic import ValidationError
from web_api.schemas import SolveRequest,InvertRequest,InputError
from web_api.serialization import result_dto,operation_dto

router=APIRouter()

@router.post('/api/shares',status_code=201)
def create_share(data:dict,request:Request):
    if set(data)-{'task','problem','jobId','cursor'} or not {'task','problem'}.issubset(data) or data['task'] not in ('inverse','system','reduction'):
        raise HTTPException(422,{'code':'invalid_share','message':'Choose a task and a problem to share.'})
    if ('jobId' in data and (type(data['jobId']) is not str or len(data['jobId'])>64)) or ('cursor' in data and (type(data['cursor']) is not int or not 0<=data['cursor']<=2000)):
        raise HTTPException(422,{'code':'invalid_share','message':'Provide a valid result reference and recorded step.'})
    if not isinstance(data['problem'], dict):
        raise HTTPException(422,{'code':'invalid_share','message':'Check the matrix and task inputs before sharing.'})
    try:
        from web_api.workspace_routes import WorkspaceRequest
        model=InvertRequest.model_validate(data['problem']) if data['task']=='inverse' else WorkspaceRequest.model_validate({**data['problem'],'task':data['task']})
        model.validate_values()
    except (ValidationError,InputError,ValueError):
        raise HTTPException(422,{'code':'invalid_share','message':'Check the matrix and task inputs before sharing.'}) from None
    payload={'schema':1,'engineVersion':'exact-inverse-1','task':data['task'],'problem':model.model_dump(),'result':None,'operation':None,'cursor':0}
    if data.get('jobId'):
        job=request.app.state.jobs.get(data['jobId'])
        if not job or job.state!='succeeded' or job.kind not in ('inverse','workspace'):raise HTTPException(404,{'code':'job_missing','message':'Recalculate this problem before sharing its explanation.'})
        supplied=model.model_dump();original=job.problem
        if data['task']!=original.get('task','system') or any(supplied.get(k)!=original.get(k) for k in ('a','labels')) or (data['task']=='system' and supplied['b']!=original['b']):
            raise HTTPException(409,{'code':'share_mismatch','message':'This result belongs to different input. Recalculate before sharing.'})
        cursor=data.get('cursor',0)
        records=job.result['operations'] if job.kind=='workspace' else job.result.operations
        if type(cursor) is not int or not 0<=cursor<=len(records):raise HTTPException(422,{'code':'invalid_cursor','message':'Select an available explanation step.'})
        if job.kind=='workspace':
            from web_api.workspace_routes import summary
            payload.update(schema=2,general=summary(job),cursor=cursor,operation=records[cursor-1] if cursor else None)
        else:payload.update(result=result_dto(job),cursor=cursor,operation=operation_dto(records[cursor-1],cursor) if cursor else None)
    try:return request.app.state.store.share(payload)
    except ValueError as exc:raise HTTPException(422,{'code':'share_limit','message':str(exc)}) from exc

@router.get('/api/shares/{key}')
def shared(key:str,request:Request):
    data=request.app.state.store.read_share(key)
    if data is None:raise HTTPException(404,{'code':'share_unavailable','message':'This link has expired, was revoked, or does not exist.'})
    from fastapi.responses import JSONResponse
    return JSONResponse(data,headers={'Cache-Control':'no-store','X-Robots-Tag':'noindex, nofollow','Referrer-Policy':'no-referrer'})

@router.delete('/api/shares/{key}')
def revoke(key:str,data:dict,request:Request):
    if set(data)!={'token'} or type(data['token']) is not str or len(data['token'])>128:raise HTTPException(422,'Provide the revocation key.')
    if not request.app.state.store.revoke(key,data['token']):raise HTTPException(404,{'code':'share_unavailable','message':'Link not found or revocation key is incorrect.'})
    return {'revoked':True}
