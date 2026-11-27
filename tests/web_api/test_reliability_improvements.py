from fractions import Fraction as F
import time
import pytest
from pydantic import ValidationError
from core.job_control import CancellationToken, JobCancelledError
from core.exact_numbers import parse_exact
from web_api.study_math import calculate
from web_api.study_routes import StudyRequest
from web_api.study_reports import study_report
from web_api.jobs import Jobs, Job

def run(task,a,**kw):
    return calculate({'task':task,'a':a,'generation':0,**kw},CancellationToken())

@pytest.mark.parametrize('value',['1e256','1e-256','1e300','1e-300'])
@pytest.mark.parametrize('task',['invertibility','comparison','method','composition','sensitivity'])
def test_long_canonical_intermediates(value,task):
    a=[[value,'0'],['0','1']]
    kw={'other':[['1','0'],['0','1']]} if task in ('comparison','composition') else {}
    if task=='composition':kw['vector']=['1','1']
    if task=='sensitivity':kw.update(row=0,column=0,delta='1/100',rhs=['1','1'])
    r=run(task,a,**kw)
    assert F(r['left']['determinant'])==parse_exact(value)
    assert F(r['left']['inverse'][0][0])==1/parse_exact(value)

def test_main_rref_retention_survives_candidate_and_studies():
    jobs=Jobs()
    try:
        now=time.monotonic()
        entries=[('main','workspace','reduction'),('candidate','workspace','candidate'),('study1','study','method'),('study2','study','comparison')]
        for i,(id,kind,task) in enumerate(entries):jobs.jobs[id]=Job(id,{'task':task,'generation':0},kind,state='succeeded',created=now+i)
        jobs._make_room()
        assert jobs.get('main') is not None
        assert jobs.get('candidate') is None
        assert len(jobs.jobs)==3
    finally:jobs.close()

def test_trend_samples_singular_marker_and_fixed_rhs():
    r=run('trend',[['2','1'],['1','3']],row=0,column=0,lower='-2',upper='2',rhs=['5','7'])
    assert len(r['samples'])==21 and r['singularDelta']=='-5/3'
    assert r['samples'][10]=={'delta':'0','determinant':'5','rank':2,'absoluteSolutionChange':'0'}
    for sample in r['samples']:
        delta=F(sample['delta'])
        assert F(sample['determinant'])==5+3*delta
        # Independently evaluated inverse times B.
        x0=(15-7)/(5+3*delta)
        x1=((2+delta)*7-5)/(5+3*delta)
        expected=max(abs(x0-F(8,5)),abs(x1-F(9,5)))
        assert F(sample['absoluteSolutionChange'])==expected

def test_trend_marks_sample_singularity_as_undefined():
    r=run('trend',[['1']],row=0,column=0,lower='-2',upper='0',rhs=['1'])
    assert r['singularDelta']=='-1'
    assert r['samples'][10]['absoluteSolutionChange'] is None
    assert r['samples'][10]['rank']==0

def test_trend_singular_origin_and_constant_determinant():
    r=run('trend',[['0','0'],['0','0']],row=0,column=0,lower='0',upper='1',rhs=['0','0'])
    assert r['alwaysSingular'] and r['singularDelta'] is None
    assert all(s['absoluteSolutionChange'] is None for s in r['samples'])

def test_trend_request_limits_and_cancellation():
    base={'task':'trend','a':[['1']],'row':0,'column':0,'lower':'-2','upper':'2','rhs':['1']}
    StudyRequest.model_validate(base).validate_values()
    for patch in [{'a':[['1']]*6},{'delta':'1'},{'lower':None},{'vector':['1','1']}]:
        with pytest.raises(ValidationError):StudyRequest.model_validate(base|patch)
    with pytest.raises(ValueError):run('trend',[['1']],row=0,column=0,lower='2',upper='1',rhs=['1'])
    token=CancellationToken();token.cancel()
    with pytest.raises(JobCancelledError):calculate(base,token)

@pytest.mark.parametrize('task,kw',[
    ('invertibility',{}),('comparison',{'other':[['1','0'],['0','1']]}),
    ('composition',{'other':[['0','-1'],['1','0']],'vector':['1','1']}),
    ('method',{}),('sensitivity',{'row':0,'column':0,'delta':'1/100','rhs':['5','7']})])
def test_readable_reports_are_mathematical_not_infrastructure(task,kw):
    result=run(task,[['2','1'],['1','3']],**kw)
    text=study_report(result,result['operations'])
    assert 'Matrix Inverse' in text and 'Shape: 2 × 2' in text
    assert 'jobId' not in text and '"left"' not in text
    if task=='method':assert 'Appendix' in text and 'same verified inverse' in text

def test_singular_method_report_does_not_claim_success():
    r=run('method',[['2','1'],['1','1/2']])
    text=study_report(r,r['operations'])
    assert 'cannot reduce to I' in text
    assert 'same verified inverse' not in text

def test_real_trend_worker_and_readable_downloads(monkeypatch):
    from fastapi.testclient import TestClient
    from web_api.app import app
    monkeypatch.delenv('MATRIX_PUBLIC_MODE',raising=False)
    with TestClient(app) as client:
        response=client.post('/api/study/jobs',json={'task':'trend','a':[['1']],'row':0,'column':0,'lower':'-2','upper':'0','rhs':['1'],'generation':0})
        assert response.status_code==202
        key=response.json()['id']
        for _ in range(200):
            state=client.get(f'/api/jobs/{key}').json()
            if state['state'] not in ('running','queued'):break
            time.sleep(.02)
        assert state['state']=='succeeded',state
        result=client.get(f'/api/workspace/jobs/{key}/result').json()
        assert result['singularDelta']=='-1'
        report=client.get(f'/api/workspace/jobs/{key}/report')
        assert 'Analytic singular change: -1' in report.text
        assert '"samples"' not in report.text
        evidence=client.get(f'/api/workspace/jobs/{key}/report?format=json')
        assert evidence.status_code==200 and len(evidence.json()['samples'])==21
        pdf=client.get(f'/api/workspace/jobs/{key}/report?format=pdf')
        assert pdf.status_code==200 and pdf.content.startswith(b'%PDF')
