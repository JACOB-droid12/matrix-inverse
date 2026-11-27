import importlib
import os
from fractions import Fraction
from types import SimpleNamespace
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient
from core.inverse_solver import invert_matrix,solve_inverse_system
from web_api.service_store import ServiceStore,visitor,SharedExplorations
from web_api.public_jobs import PublicJobs
from web_api.transformation import transformation

A=[['2','1'],['1','3']]
P={'a':A,'labels':['x','y'],'generation':1,'task':'inverse'}

def test_inverse_has_no_fabricated_solution():
    result=invert_matrix(A)
    assert result.inverse==((Fraction(3,5),Fraction(-1,5)),(Fraction(-1,5),Fraction(2,5)))
    assert result.right_hand_side is None and result.solution is None and result.original_product is None
    assert result.coefficient_identity_product==result.reverse_identity_product
    assert solve_inverse_system(A,['5','7']).solution==(Fraction(8,5),Fraction(9,5))
    with pytest.raises(TypeError):solve_inverse_system(A,None)

@pytest.mark.parametrize('a,det',[([['1','0'],['0','1']],'1'),([['0','-1'],['1','0']],'1'),([['1','1'],['0','1']],'1'),([['-1','0'],['0','1']],'-1'),([['2','0'],['0','1/2']],'1'),([['1','2'],['2','4']],'0')])
def test_transformation_exact_return(a,det):
    result=transformation({'a':a,'vector':['2/3','-5/7']})
    assert result['determinant']==det
    assert result['returned']==(['2/3','-5/7'] if det!='0' else None)

def test_inverse_validation_and_report():
    module=importlib.import_module('web_api.app')
    with TestClient(module.app) as client:
        assert client.post('/api/matrices/inverse/jobs',json={'a':[['1/0']],'labels':['x']}).status_code==422
        assert client.post('/api/matrices/inverse/jobs',json={'a':[['1']],'labels':['x'],'b':['0']}).status_code==422
        key=client.post('/api/matrices/inverse/jobs',json={'a':A,'labels':['x','y']}).json()['id']
        for _ in range(100):
            status=client.get('/api/jobs/'+key).json()
            if status['state'] not in ('running','cancelling'):break
            time.sleep(.05)
        result=client.get(f'/api/inverse/jobs/{key}/result').json()
        assert result['b'] is None and result['solution'] is None and result['task']=='inverse'
        report=client.get(f'/api/inverse/jobs/{key}/report?format=text')
        assert report.status_code==200 and 'AX = B' not in report.text and 'Inverse A^-1' in report.text
        pdf=client.get(f'/api/inverse/jobs/{key}/report?format=pdf')
        assert pdf.status_code==200 and pdf.content.startswith(b'%PDF')

def test_durable_queue_ownership_idempotency_and_cancel(tmp_path):
    store=ServiceStore(tmp_path/'service.db');jobs=PublicJobs(store)
    token=visitor.set('one')
    try:
        job=jobs.start(P,idempotency_key='retry')
        assert jobs.start(P,idempotency_key='retry').id==job.id
        with pytest.raises(RuntimeError):jobs.start({**P,'generation':2})
        visitor.set('two')
        assert jobs.get(job.id) is None
        other=jobs.start({**P,'generation':2})
        assert other.id!=job.id
        assert jobs.cancel(other)['state']=='cancelled'
        visitor.set('one')
        assert PublicJobs(ServiceStore(tmp_path/'service.db')).get(job.id).state=='queued'
        assert jobs.cancel(job)['state']=='cancelled'
    finally:visitor.reset(token)

def test_worker_publishes_result(tmp_path):
    path=tmp_path/'worker.db';jobs=PublicJobs(ServiceStore(path));job=jobs.start(P)
    env={**os.environ,'MATRIX_DATA_PATH':str(path)}
    completed=subprocess.run([sys.executable,'-m','web_api.worker','--once'],env=env,capture_output=True,timeout=20)
    assert completed.returncode==0,completed.stderr.decode()
    result=jobs.get(job.id)
    assert result.state=='succeeded' and result.result.right_hand_side is None

def test_shared_explorations_are_isolated_and_persisted(tmp_path):
    store=ServiceStore(tmp_path/'branches.db');registry=SharedExplorations(store)
    job=SimpleNamespace(id='job',result=invert_matrix(A),state='succeeded',kind='inverse')
    token=visitor.set('one')
    try:
        state=registry.create(job,[])
        assert SharedExplorations(store).state(state['id'])['matrix']==state['matrix']
        visitor.set('two')
        with pytest.raises(ValueError):registry.state(state['id'])
    finally:visitor.reset(token)

def test_immutable_share_and_revocation(tmp_path):
    store=ServiceStore(tmp_path/'share.db');payload={'problem':{'a':A}}
    link=store.share(payload);payload['problem']['a']=[['99']]
    assert store.read_share(link['id'])['problem']['a']==A
    assert not store.revoke(link['id'],'incorrect')
    assert store.revoke(link['id'],link['revokeToken'])
    assert store.read_share(link['id']) is None

def test_public_cookie_origin_and_private_jobs(tmp_path,monkeypatch):
    module=importlib.import_module('web_api.app')
    monkeypatch.setattr(module,'public_config',(True,'https://localhost','k'*40))
    monkeypatch.setenv('MATRIX_DATA_PATH',str(tmp_path/'http.db'))
    with TestClient(module.app,base_url='https://localhost') as first, TestClient(module.app,base_url='https://localhost') as second:
        first.get('/api/health');second.get('/api/health')
        assert 'matrix_visitor' in first.cookies
        payload={'a':A,'labels':['x','y']}
        assert first.post('/api/matrices/inverse/jobs',json=payload).status_code==403
        response=first.post('/api/matrices/inverse/jobs',json=payload,headers={'Origin':'https://localhost'})
        assert response.status_code==202
        key=response.json()['id']
        assert first.get('/api/jobs/'+key).status_code==200
        assert second.get('/api/jobs/'+key).status_code==404
        assert second.post('/api/jobs/'+key+'/cancel',headers={'Origin':'https://localhost'}).status_code==404

def test_sharing_routes_allowlist(tmp_path,monkeypatch):
    module=importlib.import_module('web_api.app');monkeypatch.setenv('MATRIX_DATA_PATH',str(tmp_path/'routes.db'))
    with TestClient(module.app) as client:
        payload={'task':'inverse','problem':{'a':A,'labels':['x','y']}}
        assert client.post('/api/shares',json={**payload,'notes':'private'}).status_code==422
        link=client.post('/api/shares',json=payload).json()
        snap=client.get('/api/shares/'+link['id'])
        assert snap.status_code==200 and snap.json()['result'] is None and 'no-store' in snap.headers['cache-control']
        assert 'b' not in snap.json()['problem']
        assert client.request('DELETE','/api/shares/'+link['id'],json={'token':'wrong'}).status_code==404


def test_twenty_visitors_have_independent_queue_entries(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    store=ServiceStore(tmp_path/'concurrent.db')
    def submit(i):
        token=visitor.set(f'visitor-{i}')
        try:return PublicJobs(store).start({**P,'generation':i}).id
        finally:visitor.reset(token)
    with ThreadPoolExecutor(max_workers=5) as pool:keys=list(pool.map(submit,range(20)))
    assert len(set(keys))==20
    token=visitor.set('visitor-0')
    try:
        assert PublicJobs(store).get(keys[0]) is not None
        assert all(PublicJobs(store).get(key) is None for key in keys[1:])
    finally:visitor.reset(token)


def test_stale_worker_cannot_keep_a_visitor_slot(tmp_path):
    store=ServiceStore(tmp_path/'stale.db');jobs=PublicJobs(store);job=jobs.start(P)
    with store.connection(True) as db:
        db.execute("UPDATE jobs SET state='running',deadline=? WHERE id=?",(time.time()-1,job.id))
    newer=jobs.start({**P,'generation':2})
    assert newer.id!=job.id and jobs.get(job.id).state=='failed'


def test_backup_can_restore_a_share(tmp_path):
    from web_api.service_admin import backup
    store=ServiceStore(tmp_path/'original.db');link=store.share({'problem':{'a':A}})
    snapshot=tmp_path/'backup.db';backup(store,snapshot)
    restored=ServiceStore(snapshot)
    assert restored.read_share(link['id'])['problem']['a']==A
    with pytest.raises(ValueError):backup(store,snapshot)


def test_public_http_worker_and_snapshot_flow(tmp_path,monkeypatch):
    module=importlib.import_module('web_api.app');path=tmp_path/'end-to-end.db'
    monkeypatch.setattr(module,'public_config',(True,'https://localhost','s'*40))
    monkeypatch.setenv('MATRIX_DATA_PATH',str(path))
    headers={'Origin':'https://localhost'}
    with TestClient(module.app,base_url='https://localhost') as client:
        client.get('/api/health')
        job=client.post('/api/matrices/inverse/jobs',json={'a':A,'labels':['x','y']},headers=headers).json()['id']
        assert client.get('/api/jobs/'+job).json()['state']=='queued'
        completed=subprocess.run([sys.executable,'-m','web_api.worker','--once'],env=os.environ.copy(),capture_output=True,timeout=20)
        assert completed.returncode==0,completed.stderr.decode()
        assert client.get('/health/ready').status_code==200
        result=client.get(f'/api/inverse/jobs/{job}/result').json()
        assert result['inverse']==[['3/5','-1/5'],['-1/5','2/5']]
        branch=client.post('/api/explorations',json={'jobId':job},headers=headers).json()
        assert client.get(f"/api/explorations/{branch['id']}/goal?revision=0").status_code==200
        link=client.post('/api/shares',json={'task':'inverse','problem':{'a':A,'labels':['x','y']},'jobId':job,'cursor':1},headers=headers).json()
        snap=client.get('/api/shares/'+link['id']).json()
        assert snap['operation']['index']==1 and snap['result']['inverse']==result['inverse']
        assert client.get('/s/'+link['id']).status_code==200
        assert client.request('DELETE','/api/shares/'+link['id'],json={'token':link['revokeToken']},headers=headers).status_code==200
        assert client.get('/api/shares/'+link['id']).status_code==404
