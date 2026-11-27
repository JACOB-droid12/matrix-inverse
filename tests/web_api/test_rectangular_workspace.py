"""Mathematical evidence, real worker integration and snapshot compatibility."""
from fractions import Fraction as F
import time
import pytest
from fastapi.testclient import TestClient
from web_api.app import app
from web_api.workspace_math import calculate
from web_api.workspace_routes import WorkspaceRequest
from core.job_control import CancellationToken
from core.exact_operations import RowOperation, apply_operation

def problem(a,b=None,task='reduction'):
    return {'a':[[str(v) for v in row] for row in a],'labels':[f'x{i+1}' for i in range(len(a[0]))],'generation':4,'task':task,**({'b':[str(v) for v in b]} if b is not None else {})}

@pytest.mark.parametrize('a,rank,expected',[
    ([[1,2,3],[2,4,6]],1,[['1','2','3'],['0','0','0']]),
    ([[1,0],[0,1],[1,1]],2,[['1','0'],['0','1'],['0','0']]),
    ([[0]],0,[['0']]),([[2]],1,[['1']]),
    ([[0,1],[1,0]],2,[['1','0'],['0','1']]),
    ([['1/2','1/3']],1,[['1','2/3']]),
    ([[1],[2],[3]],1,[['1'],['0'],['0']]),
    ([[0,0,0,0,0]],0,[['0','0','0','0','0']]),
])
def test_rref_and_replay_preserve_every_record(a,rank,expected):
    r=calculate(problem(a),CancellationToken())
    assert r['rank']==rank and r['final']==expected and r['b'] is None
    snapshot=tuple(tuple(F(v) for v in row) for row in r['initial'])
    for op in r['operations']:
        assert [[str(v) for v in row] for row in snapshot]==op['before']
        operation=RowOperation(op['kind'],op['target'],op['source'],F(op['factor']) if op['factor'] else None)
        snapshot=apply_operation(snapshot,operation)
        assert [[str(v) for v in row] for row in snapshot]==op['after']
        for cell in op['arithmetic']:assert cell['after']==op['after'][cell['row']][cell['column']]
    assert [[str(v) for v in row] for row in snapshot]==expected
    for v in r['basis']:
        assert any(F(x) for x in v)
        assert all(sum(F(x)*F(y) for x,y in zip(row,v))==0 for row in a)

@pytest.mark.parametrize('a,b,kind,particular',[
    ([[1,0],[0,1],[1,1]],[2,3,5],'unique',['2','3']),
    ([[1,0],[0,1],[1,1]],[2,3,6],'no_solution',None),
    ([[1,1,0],[0,1,1]],[2,3],'infinite',['-1','3','0']),
    ([[0,0]],[0],'infinite',['0','0']),
    ([[0,0]],[1],'no_solution',None),
])
def test_rectangular_system_outcomes(a,b,kind,particular):
    r=calculate(problem(a,b,'system'),CancellationToken())
    assert r['kind']==kind and r['particular']==particular
    assert len(r['initial'][0])==len(a[0])+1

@pytest.mark.parametrize('candidate,correct',[
    ([['3/5','-1/5'],['-1/5','2/5']],True),
    ([['1','0'],['0','1']],False),
])
def test_candidate_checks_both_products(candidate,correct):
    r=calculate({**problem([[2,1],[1,3]],task='candidate'),'candidate':candidate},CancellationToken())
    assert r['correct'] is correct
    assert (r['ac']==[['1','0'],['0','1']]) is correct
    assert (r['ca']==[['1','0'],['0','1']]) is correct
    assert bool(r['mismatches']) is not correct

def test_limits_shape_and_cancellation():
    for invalid in [problem([[1,2],[3]]),problem([[1]*21]),{**problem([[1,2]],task='system'),'b':['1','2']},{**problem([[1]]),'b':['0']}]:
        with pytest.raises(ValueError):WorkspaceRequest.model_validate(invalid)
    token=CancellationToken();token.cancel()
    with pytest.raises(Exception,match='cancel'):calculate(problem([[1,2]]),token)

def completed(client,data):
    submitted=client.post('/api/workspace/jobs',json=data)
    assert submitted.status_code==202,submitted.text
    key=submitted.json()['id']
    for _ in range(300):
        state=client.get('/api/jobs/'+key).json()
        if state['state'] not in ('queued','running','cancelling'):break
        time.sleep(.02)
    assert state['state']=='succeeded',state
    return key

def test_http_worker_trace_report_shared_snapshot_and_editable_input(tmp_path,monkeypatch):
    monkeypatch.setenv('MATRIX_DATA_PATH',str(tmp_path/'service.sqlite'))
    with TestClient(app) as client:
        data=problem([[1,1,0],[0,1,1]],[2,3],'system')
        key=completed(client,data)
        result=client.get(f'/api/workspace/jobs/{key}/result').json()
        assert result['kind']=='infinite' and result['rank']==2
        trace=client.get(f'/api/workspace/jobs/{key}/trace?start=0').json()
        assert trace['operations'][0]['arithmetic']
        assert client.get(f'/api/workspace/jobs/{key}/trace?start=2001').status_code==422
        assert 'RREF' in client.get(f'/api/workspace/jobs/{key}/report').text
        assert client.get(f'/api/workspace/jobs/{key}/report?format=pdf').content.startswith(b'%PDF')
        share=client.post('/api/shares',json={'task':'system','problem':{k:data[k] for k in ('a','b','labels')},'jobId':key,'cursor':1})
        assert share.status_code==201,share.text
        snapshot=client.get('/api/shares/'+share.json()['id']).json()
        assert snapshot['schema']==2 and snapshot['general']['kind']=='infinite'
        assert snapshot['operation']['after']==trace['operations'][0]['after']
        assert 'notes' not in str(snapshot)
        assert client.post('/api/matrices/inverse/jobs',json={'a':data['a'],'labels':data['labels']}).status_code==422
        assert client.get(f'/api/inverse/jobs/{key}/result').status_code==404
        fractional=completed(client,problem([[1,'3/2']]))
        decimal=client.get(f'/api/workspace/jobs/{fractional}/result?display=decimal&precision=3').json()
        assert decimal['final']==[['1','1.5']]
        assert client.get(f'/api/workspace/jobs/{fractional}/result').json()['final']==[['1','3/2']]
        assert '3/2' in client.get(f'/api/workspace/jobs/{fractional}/report').text

def test_general_evidence_at_twenty_by_twenty():
    a=[[int(r==c) for c in range(20)] for r in range(20)]
    r=calculate(problem(a),CancellationToken())
    assert r['rank']==20 and not r['operations'] and not r['basis']

def test_public_rectangular_jobs_use_durable_worker_and_private_ownership(tmp_path,monkeypatch):
    import importlib,subprocess,sys,os
    module=importlib.import_module('web_api.app')
    monkeypatch.setattr(module,'public_config',(True,'https://localhost','s'*40))
    monkeypatch.setenv('MATRIX_DATA_PATH',str(tmp_path/'public.db'))
    headers={'Origin':'https://localhost','Idempotency-Key':'rectangular-test'}
    with TestClient(app,base_url='https://localhost') as client:
        client.get('/health/live')
        data=problem([[1,2,3]])
        submitted=client.post('/api/workspace/jobs',json=data,headers=headers)
        assert submitted.status_code==202,submitted.text
        key=submitted.json()['id']
        assert client.post('/api/workspace/jobs',json=data,headers=headers).json()['id']==key
        worker=subprocess.run([sys.executable,'-m','web_api.worker','--once'],env=os.environ.copy(),capture_output=True,timeout=20)
        assert worker.returncode==0,worker.stderr.decode()
        result=client.get(f'/api/workspace/jobs/{key}/result')
        assert result.status_code==200 and result.json()['rank']==1
        with TestClient(app,base_url='https://localhost') as outsider:
            assert outsider.get(f'/api/workspace/jobs/{key}/result').status_code==404
        link=client.post('/api/shares',json={'task':'reduction','problem':{'a':data['a'],'labels':data['labels']},'jobId':key},headers={'Origin':'https://localhost'})
        assert link.status_code==201,link.text
        assert client.get('/api/shares/'+link.json()['id']).json()['general']['columns']==3
