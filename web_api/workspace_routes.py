"""Rectangular workflows share the same admission, ownership and cancellation as inverses."""
from typing import Annotated, Literal
from fastapi import APIRouter, HTTPException, Request, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from web_api.schemas import Cell, Label, InputError, InvertRequest
from web_api.serialization import json_size, MAX_RESPONSE_BYTES
from web_api.reports import pdf_report

router=APIRouter()
Rows=Annotated[list[Annotated[list[Cell],Field(min_length=1,max_length=20)]],Field(min_length=1,max_length=20)]

class WorkspaceRequest(BaseModel):
    model_config=ConfigDict(strict=True,extra='forbid')
    task:Literal['system','reduction','candidate']
    a:Rows
    labels:Annotated[list[Label],Field(min_length=1,max_length=20)]
    b:Annotated[list[Cell],Field(min_length=1,max_length=20)]|None=None
    candidate:Rows|None=None
    generation:Annotated[int,Field(ge=0,le=2**53-1)]=0

    @model_validator(mode='after')
    def shape(self):
        m,n=len(self.a),len(self.a[0])
        if any(len(row)!=n for row in self.a) or len(self.labels)!=n:raise ValueError('Use equal column counts and one label per column.')
        if self.task=='system':
            if self.b is None or len(self.b)!=m:raise ValueError('Supply one B entry per equation (row).')
            if self.candidate is not None:raise ValueError('Candidate input is only valid for candidate verification.')
        elif self.b is not None:raise ValueError('This task does not accept a B vector.')
        if self.task=='candidate':
            if m!=n or self.candidate is None or len(self.candidate)!=n or any(len(row)!=n for row in self.candidate):raise ValueError('A and its proposed inverse must be square and have matching dimensions.')
        elif self.candidate is not None:raise ValueError('This task does not accept a candidate inverse.')
        return self

    def validate_values(self):
        from core.exact_numbers import parse_exact
        seen=set()
        for c,label in enumerate(self.labels):
            if not label.strip() or label in seen:raise InputError('Variable labels must be nonblank and unique.','labels',column=c)
            seen.add(label)
        for field,rows in [('a',self.a),('candidate',self.candidate or []),('b',[[v] for v in self.b or []])]:
            for r,row in enumerate(rows):
                for c,value in enumerate(row):
                    try:parse_exact(value)
                    except (ValueError,TypeError,ZeroDivisionError) as exc:
                        context=f'B row {r+1}' if field=='b' else f'{field.upper()} row {r+1}, column {c+1}'
                        raise InputError(f'{context}: {exc}',field,r,None if field=='b' else c) from exc

@router.post('/api/workspace/jobs',status_code=202)
def start(data:WorkspaceRequest,request:Request):
    try:
        data.validate_values()
        kwargs={'idempotency_key':request.headers.get('Idempotency-Key','')[:128] or None} if request.app.state.public_config[0] else {}
        return request.app.state.jobs.start(data.model_dump(exclude_none=True),'workspace',**kwargs).status()
    except InputError as exc:raise HTTPException(422,exc.detail) from exc
    except RuntimeError as exc:raise HTTPException(409,{'code':'busy','message':str(exc)}) from exc

def owned(request,key):
    job=request.app.state.jobs.get(key)
    if not job or job.kind not in ('workspace','study'):raise HTTPException(404,'Calculation not found. Recalculate your input.')
    if job.state!='succeeded':raise HTTPException(409,'The calculation has not completed successfully.')
    return job

def summary(job):
    return {k:v for k,v in job.result.items() if k!='operations'}|{'jobId':job.id,'generation':job.problem['generation']}

@router.get('/api/workspace/jobs/{key}/result')
def result(key:str,request:Request,display:Literal['fraction','decimal']='fraction',precision:int=Query(6,ge=1,le=15)):
    data=summary(owned(request,key))
    if display=='decimal':
        from web_api.serialization import shown
        from core.exact_numbers import parse_exact
        for field in ('final','basis','ac','ca'):
            if data.get(field) is not None:data[field]=[[shown(parse_exact(v),display,precision) for v in row] for row in data[field]]
        if data.get('particular') is not None:data['particular']=[shown(parse_exact(v),display,precision) for v in data['particular']]
    data['display']=display
    if json_size(data)>MAX_RESPONSE_BYTES:raise HTTPException(413,'The result exceeds the display limit.')
    return data

@router.get('/api/workspace/jobs/{key}/trace')
def trace(key:str,request:Request,start:int=Query(0,ge=0),count:int=Query(1,ge=1,le=8)):
    records=owned(request,key).result['operations']
    if start>len(records):raise HTTPException(422,'That step does not exist.')
    selected=[];used=0
    for record in records[start:start+count]:
        size=json_size(record)
        if used+size>MAX_RESPONSE_BYTES:
            if not selected:raise HTTPException(413,'This step exceeds the display limit.')
            break
        selected.append(record);used+=size
    return {'operations':selected,'total':len(records),'start':start,'next':start+len(selected)}

@router.get('/api/workspace/jobs/{key}/report')
def report(key:str,request:Request,format:Literal['text','pdf','json']='text'):
    job=owned(request,key);r=summary(job)
    lines=['Matrix Inverse — exact '+r['task'],'A:']+['\t'.join(row) for row in r['a']]
    if r.get('b') is not None:lines+=['B: '+', '.join(r['b'])]
    if format=='json':
        import json
        return Response(json.dumps(r,ensure_ascii=False,indent=2),media_type='application/json',headers={'Content-Disposition':'attachment; filename="matrix-investigation.json"'})
    if job.kind=='study':
        from web_api.study_reports import study_report
        lines=study_report(r,job.result['operations']).splitlines()
    elif r['task']=='candidate':
        lines+=['Candidate C:']+['\t'.join(row) for row in r['candidate']]+['Both identity products verified.' if r['correct'] else 'Candidate fails the identity check.']
        for name in ('ac','ca'):lines+=[name.upper()+':']+['\t'.join(row) for row in r[name]]
    else:
        lines+=['RREF:']+['\t'.join(row) for row in r['final']]+[f"Rank(A): {r['rank']}",f"Pivot columns: {[c+1 for c in r['pivotColumns']]}",f"Free columns: {[c+1 for c in r['freeColumns']]}"]
        if r['task']=='system':lines+=[r['kind'],'Particular: '+str(r['particular']),'Contradiction: '+str(r['contradiction'])]
        lines+=['Nullspace basis: '+str(r['basis'])]
        for op in job.result['operations']:lines += [op['description']]+['\t'.join(row) for row in op['after']]
    text='\n'.join(lines)
    try:raw=pdf_report(text) if format=='pdf' else text.encode('utf-8')
    except ValueError as exc:raise HTTPException(413,str(exc)+' Download text instead.') from exc
    return Response(raw,media_type='application/pdf' if format=='pdf' else 'text/plain; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="matrix-workspace.{"pdf" if format=="pdf" else "txt"}"'})

