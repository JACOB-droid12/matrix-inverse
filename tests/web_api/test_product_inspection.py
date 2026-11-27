import time
from fastapi.testclient import TestClient
from web_api.app import app

def test_product_inspection_keeps_exact_fractions_and_checks_original_equations():
    with TestClient(app) as client:
        submitted=client.post('/api/inverse/jobs',json={'a':[['2','1'],['1','3']],'b':['5','7'],'labels':['x','y'],'generation':1})
        assert submitted.status_code==202
        job=submitted.json()['id']
        for _ in range(100):
            state=client.get(f'/api/jobs/{job}').json()['state']
            if state=='succeeded':break
            assert state!='failed'
            time.sleep(.03)
        solution=client.get(f'/api/inverse/jobs/{job}/inspect?kind=solution&index=0')
        assert solution.status_code==200
        data=solution.json()
        assert data['terms']==[{'left':'3/5','right':'5','product':'3'},{'left':'-1/5','right':'7','product':'-7/5'}]
        assert data['sum']==data['expected']=='8/5' and data['verified']
        equation=client.get(f'/api/inverse/jobs/{job}/inspect?kind=equation&index=1').json()
        assert equation['terms'][1]['product']=='27/5'
        assert equation['sum']==equation['expected']=='7' and equation['verified']
        assert client.get(f'/api/inverse/jobs/{job}/inspect?kind=solution&index=2').status_code==422
