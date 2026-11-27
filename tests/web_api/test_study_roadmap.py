"""Independent known answers, exact bounds, queue isolation and replay evidence."""
from fractions import Fraction as F
import time
import importlib
import os
import subprocess
import sys
import pytest
from fastapi.testclient import TestClient
from core.job_control import CancellationToken,JobCancelledError
from core.exact_operations import RowOperation,apply_operation,INVERSE_MATRIX_POLICY
from web_api.study_math import calculate
from web_api.study_routes import StudyRequest
from web_api.app import app

def study(task,a,**kwargs):
    return {'task':task,'a':[[str(x) for x in row] for row in a],'generation':0,**kwargs}
def run(task,a,**kwargs):return calculate(study(task,a,**kwargs),CancellationToken())

@pytest.mark.parametrize('a,rank,det,invertible',[
    ([[2,1],[1,3]],2,'5',True),([[0,1],[1,0]],2,'-1',True),
    ([[1,2],[2,4]],1,'0',False),([[0,0],[0,0]],0,'0',False),
    ([['1/1000',0],[0,'1/1000']],2,'1/1000000',True),
    ([[1,0],[0,1],[1,1]],2,None,False),
    ([[1,0,0],[0,1,0]],2,None,False),([[3]],1,'3',True),
    ([[1,2,3],[0,2,4],[0,0,3]],3,'6',True)
])
def test_invertibility_evidence(a,rank,det,invertible):
    value=run('invertibility',a)['left']
    assert value['rank']==rank and value['determinant']==det
    assert bool(value['inverse'])==invertible
    if len(a)==2 and a==[['1/1000',0],[0,'1/1000']]:assert value['conditionInfinity']=='1'

def test_comparison_different_shapes_and_exact_difference():
    value=run('comparison',[[1,0],[0,1]],other=[['2','0'],['0','3']])
    assert value['difference']==[['1','0'],['0','2']]
    assert value['right']['inverse']==[['1/2','0'],['0','1/3']]
    value=run('comparison',[[1,2]],other=[['1'],['2']])
    assert not value['sameShape'] and value['difference'] is None

def test_noncommuting_composition_and_reverse_undo():
    value=run('composition',[[2,0],[0,1]],other=[['0','-1'],['1','0']],vector=['1','1'])
    assert value['ba']==[['0','-1'],['2','0']]
    assert value['ab']==[['0','-2'],['1','0']]
    assert not value['commute']
    assert value['chainAB']==[['1','1'],['2','1'],['-1','2']]
    assert value['chainBA']==[['1','1'],['-1','1'],['-2','1']]
    assert value['undo']==[['-1','2'],['2','1'],['1','1']]
    assert value['inverseProduct']==[['0','1/2'],['-1','0']]

def test_commuting_and_singular_composition():
    value=run('composition',[[2,0],[0,2]],other=[['3','0'],['0','3']],vector=['1','-1'])
    assert value['commute'] and value['undo'][-1]==['1','-1']
    singular=run('composition',[[1,0],[0,0]],other=[['1','0'],['0','1']],vector=['2','3'])
    assert singular['undo'] is None and singular['inverseProduct'] is None

@pytest.mark.parametrize('a',[[[2,1],[1,3]],[[0,1],[1,0]],[['1/2','2/3'],['3/4','4/5']],[[1,2],[2,4]],[[0,0],[0,0]]])
def test_method_formula_matches_independent_adjugate_and_trace(a):
    value=run('method',a);raw=[[F(x) for x in row] for row in a]
    det=raw[0][0]*raw[1][1]-raw[0][1]*raw[1][0]
    assert value['determinant']==str(det)
    expected=[[str(raw[1][1]/det),str(-raw[0][1]/det)],[str(-raw[1][0]/det),str(raw[0][0]/det)]] if det else None
    assert value['direct']==expected==value['left']['inverse']
    snapshot=tuple(tuple(F(v) for v in row) for row in value['left']['initial'])
    for op in value['operations']:
        assert [[str(v) for v in row] for row in snapshot]==op['before']
        snapshot=apply_operation(snapshot,RowOperation(op['kind'],op['target'],op['source'],F(op['factor']) if op['factor'] else None),policy=INVERSE_MATRIX_POLICY)
        assert [[str(v) for v in row] for row in snapshot]==op['after']

def test_sensitivity_known_condition_exact_change_and_bound():
    value=run('sensitivity',[[1,0],[0,2]],row=0,column=0,delta='1/100',rhs=['1','2'])
    assert value['left']['conditionInfinity']=='2'
    assert value['matrixRelativeChange']=='1/200'
    assert value['originalSolution']==['1','1'] and value['changedSolution']==['100/101','1']
    assert value['absoluteSolutionChange']==value['relativeSolutionChange']=='1/101'
    assert value['relativeBound']=='1/99'
    assert value['singularDelta']=='-1' and value['singularValue']=='0'

@pytest.mark.parametrize('a,row,column,delta,rhs,singular,always',[
    ([[1,0],[0,1]],0,0,'-1',['1','1'],'0',False),
    ([[1,0],[0,1]],0,1,'5',['0','0'],None,False),
    ([[0,0],[0,0]],0,0,'1',['0','0'],None,True),
    ([[0]],0,0,'1',['1'],'0',False),
    ([[1]],0,0,'0',['0'],'0',False),
])
def test_sensitivity_undefined_and_singular_cases(a,row,column,delta,rhs,singular,always):
    value=run('sensitivity',a,row=row,column=column,delta=delta,rhs=rhs)
    assert value['singularValue']==singular and value['alwaysSingular']==always
    if not any(F(v) for v in rhs):
        assert value['relativeSolutionChange'] is None and value['relativeBound'] is None
    if value['right']['inverse'] is None:assert value['changedSolution'] is None

def test_study_shape_value_limits_and_cancellation():
    for value in [study('method',[[1,2,3]]),study('composition',[[1,0],[0,1]],other=[['1']],vector=['1','1']),study('sensitivity',[[1]],row=1,column=0,delta='1',rhs=['0']),study('comparison',[[1]]),study('invertibility',[[1]],rhs=['1'])]:
        with pytest.raises(ValueError):StudyRequest.model_validate(value)
    with pytest.raises(ValueError):StudyRequest.model_validate(study('invertibility',[[1]*21]))
    invalid=StudyRequest.model_validate(study('invertibility',[['1/0']]))
    with pytest.raises(ValueError):invalid.validate_values()
    token=CancellationToken();token.cancel()
    with pytest.raises(JobCancelledError):calculate(study('invertibility',[[1]]),token)

def wait(client,key):
    for _ in range(400):
        value=client.get('/api/jobs/'+key).json()
        if value['state'] not in ('running','queued','cancelling'):break
        time.sleep(.02)
    assert value['state']=='succeeded',value

def test_http_method_job_trace_reports_and_wrong_kind(tmp_path,monkeypatch):
    monkeypatch.setenv('MATRIX_DATA_PATH',str(tmp_path/'study.db'))
    with TestClient(app) as client:
        submit=client.post('/api/study/jobs',json=study('method',[[2,1],[1,3]]))
        assert submit.status_code==202,submit.text
        key=submit.json()['id'];wait(client,key)
        value=client.get(f'/api/workspace/jobs/{key}/result').json()
        assert value['agree'] and value['left']['inverse']==[['3/5','-1/5'],['-1/5','2/5']]
        assert 'operations' not in value and value['traceCount']>0
        assert client.get(f'/api/workspace/jobs/{key}/trace').json()['operations'][0]['arithmetic']
        report=client.get(f'/api/workspace/jobs/{key}/report').text
        assert 'method' in report and '3/5' in report
        assert client.get(f'/api/workspace/jobs/{key}/report?format=pdf').content.startswith(b'%PDF')
        assert client.get(f'/api/inverse/jobs/{key}/result').status_code==404

def test_public_study_queue_idempotency_and_ownership(tmp_path,monkeypatch):
    module=importlib.import_module('web_api.app');monkeypatch.setattr(module,'public_config',(True,'https://localhost','s'*40));monkeypatch.setenv('MATRIX_DATA_PATH',str(tmp_path/'public-study.db'))
    headers={'Origin':'https://localhost','Idempotency-Key':'study-identity'}
    with TestClient(app,base_url='https://localhost') as client:
        client.get('/health/live');data=study('invertibility',[[1,2],[2,4]])
        submit=client.post('/api/study/jobs',json=data,headers=headers);assert submit.status_code==202,submit.text
        key=submit.json()['id'];assert client.post('/api/study/jobs',json=data,headers=headers).json()['id']==key
        worker=subprocess.run([sys.executable,'-m','web_api.worker','--once'],env=os.environ.copy(),capture_output=True,timeout=25)
        assert worker.returncode==0,worker.stderr.decode();wait(client,key)
        assert client.get(f'/api/workspace/jobs/{key}/result').json()['left']['rank']==1
        with TestClient(app,base_url='https://localhost') as outsider:assert outsider.get(f'/api/workspace/jobs/{key}/result').status_code==404


def test_local_studies_preserve_latest_main_proofs_within_four_job_limit():
    from web_api.jobs import Jobs,Job
    manager=Jobs()
    for i,kind in enumerate(('inverse','workspace','study','study')):
        key=str(i);manager.jobs[key]=Job(key,{'generation':0},kind,state='succeeded',created=float(i))
    manager._make_room()
    assert set(manager.jobs)=={'0','1','3'}
    manager.jobs['4']=Job('4',{'generation':0},'study',state='succeeded',created=4.)
    manager._make_room()
    assert set(manager.jobs)=={'0','1','4'}
    manager.close()
