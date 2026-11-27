from fractions import Fraction
import time
import pytest
from web_api.function_jobs import FunctionJobs
from web_api.service_store import ServiceStore, visitor
from web_api.postgres_store import Connection, Record


P={'a':[['2','1'],['1','3']],'labels':['x','y'],'generation':1,'task':'inverse'}


def test_request_bound_exact_result_and_owner(tmp_path):
    jobs=FunctionJobs(ServiceStore(tmp_path/'jobs.db'))
    token=visitor.set('one')
    try:
        job=jobs.start(P,idempotency_key='retry')
        assert jobs.start(P,idempotency_key='retry').id==job.id
        result=jobs.run(job)
        assert result.state=='succeeded',result.error
        assert result.result.inverse[0]==(Fraction(3,5),Fraction(-1,5))
        assert FunctionJobs(ServiceStore(tmp_path/'jobs.db')).get(job.id).state=='succeeded'
        visitor.set('two')
        assert jobs.get(job.id) is None
    finally:
        visitor.reset(token)


def test_cancel_before_status_and_abandoned_job(tmp_path):
    store=ServiceStore(tmp_path/'jobs.db');jobs=FunctionJobs(store)
    job=jobs.start(P)
    assert jobs.cancel(job)['state']=='cancelled'
    assert jobs.run(jobs.get(job.id)).state=='cancelled'
    other=jobs.start(P)
    with store.connection(True) as db:
        db.execute("UPDATE jobs SET state='running',deadline=? WHERE id=?",(time.time()-1,other.id))
    assert jobs.get(other.id).state=='failed'


def test_driver_translation_keeps_values_parameterized():
    class Raw:
        def execute(self,sql,params):return sql,params
    db=Connection(Raw())
    sql,params=db.execute('INSERT OR REPLACE INTO branches VALUES(?,?,?)',('owner',b'payload',1))
    assert 'ON CONFLICT(owner)' in sql and '%s' in sql and params==('owner',b'payload',1)
    assert Record(a=2,b=3)[0]==2


def test_running_child_can_be_cancelled_and_cannot_publish(tmp_path,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import subprocess
    import sys
    import web_api.function_jobs as module
    original=subprocess.Popen
    def slow_child(args,**kwargs):
        assert 'DATABASE_URL' not in kwargs['env']
        assert 'MATRIX_SESSION_SECRET' not in kwargs['env']
        return original([sys.executable,'-c','import time; time.sleep(30)'],**kwargs)
    monkeypatch.setattr(module.subprocess,'Popen',slow_child)
    jobs=FunctionJobs(ServiceStore(tmp_path/'jobs.db'));job=jobs.start(P)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(jobs.run,job)
        for _ in range(100):
            current=jobs.get(job.id)
            if current.state=='running':break
            time.sleep(.01)
        assert current.state=='running'
        assert jobs.cancel(current)['state']=='cancelling'
        assert future.result(timeout=5).state=='cancelled'
    assert jobs.get(job.id).result is None
