import {it,expect,vi} from 'vitest';
import {cancelOptionalCalculations,registerOptionalCalculation,finishCancellation,request} from '../api';

it('waits for a cancelled optional worker to settle before submitting a replacement job',async()=>{
  let release!:(value:Response)=>void;
  const status=new Promise<Response>(resolve=>{release=resolve;});
  const job={id:'optional',generation:0,state:'running' as const,phase:'starting',error:null};
  const response=(value:unknown)=>new Response(JSON.stringify(value),{status:200,headers:{'Content-Type':'application/json'}});
  const fetcher=vi.fn((path:string)=>path.endsWith('/cancel')?Promise.resolve(response({...job,state:'cancelling'})):path==='/api/jobs/optional'?status:Promise.resolve(response({id:'replacement'})));
  vi.stubGlobal('fetch',fetcher);
  const unregister=registerOptionalCalculation(()=>finishCancellation(Promise.resolve(job)));
  try{
    cancelOptionalCalculations();
    const replacement=request('/api/study/jobs',{method:'POST',body:'{}'});
    await vi.waitFor(()=>expect(fetcher).toHaveBeenCalledWith('/api/jobs/optional',expect.anything()));
    expect(fetcher.mock.calls.some(([path])=>path==='/api/study/jobs')).toBe(false);
    release(response({...job,state:'cancelled'}));
    expect(await replacement).toEqual({id:'replacement'});
  }finally{release(response({...job,state:'cancelled'}));unregister();vi.unstubAllGlobals();}
});
