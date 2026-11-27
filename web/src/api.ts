import type { ApiError, Classification, Display, InverseResult, JobStatus, SolveRequest, TracePage, SummaryPage } from './contracts';
export class RequestError extends Error {
  constructor(public detail:ApiError) { super(detail.message); }
}
const optionalCancellations=new Set<()=>void>();
export function registerOptionalCalculation(cancel:()=>void){optionalCancellations.add(cancel);return()=>{optionalCancellations.delete(cancel);};}
export function cancelOptionalCalculations(){for(const cancel of optionalCancellations)cancel();}
let cancellationBarrier:Promise<unknown>=Promise.resolve();
export function finishCancellation(submission:Promise<JobStatus>){
  cancellationBarrier=Promise.allSettled([cancellationBarrier,submission.then(async job=>{
    await api.cancel(job.id);
    for(let i=0;i<150;i++){
      const status=await api.status(job.id);
      if(!['queued','running','cancelling'].includes(status.state))return;
      await delay(50);
    }
  })]);
}
export async function request<T>(path:string, options:RequestInit={}):Promise<T> {
  if(options.method==='POST'&&(path.endsWith('/jobs')||path.endsWith('/classify')))await cancellationBarrier;
  if(options.signal?.aborted)throw new DOMException('Aborted','AbortError');
  const response = await fetch(path, {...options, headers:{'Content-Type':'application/json', ...(options.method==='POST'&&path.includes('/jobs')?{'Idempotency-Key':crypto.randomUUID()}:{}), ...options.headers}});
  if (!response.ok) {
    const data = await response.json().catch(()=>null);
    throw new RequestError(data?.error ?? {code:'request_failed',message:`The service returned ${response.status}. Recalculate or restart the local workspace.`});
  }
  return response.json();
}
const presentation = (display:Display,precision:number)=>`display=${display}&precision=${precision}`;
export const api = {
  solve:(data:SolveRequest,signal:AbortSignal)=>request<JobStatus>('/api/inverse/jobs',{method:'POST',body:JSON.stringify(data),signal}),
  invert:(data:{a:string[][];labels:string[];generation:number},signal:AbortSignal)=>request<JobStatus>('/api/matrices/inverse/jobs',{method:'POST',body:JSON.stringify(data),signal}),
  cancel:(id:string)=>request<JobStatus>(`/api/jobs/${id}/cancel`,{method:'POST'}),
  status:(id:string,signal?:AbortSignal)=>request<JobStatus>(`/api/jobs/${id}`,{signal}),
  result:(id:string,display:Display,precision:number,signal:AbortSignal)=>request<InverseResult>(`/api/inverse/jobs/${id}/result?${presentation(display,precision)}`,{signal}),
  trace:(id:string,start:number,display:Display,precision:number,signal:AbortSignal)=>request<TracePage>(`/api/inverse/jobs/${id}/trace?start=${start}&count=1&${presentation(display,precision)}`,{signal}),
  classify:(id:string,signal:AbortSignal)=>request<JobStatus>(`/api/inverse/jobs/${id}/classify`,{method:'POST',signal}),
  classification:(id:string,signal:AbortSignal)=>request<Classification>(`/api/classification/jobs/${id}/result`,{signal}),
  summaries:(id:string,start:number,signal:AbortSignal)=>request<SummaryPage>(`/api/inverse/jobs/${id}/summaries?start=${start}&count=100`,{signal}),
  classificationTrace:(id:string,start:number,signal:AbortSignal)=>request<TracePage>(`/api/classification/jobs/${id}/trace?start=${start}&count=1`,{signal})
};
export function delay(ms:number,signal?:AbortSignal):Promise<void> {
  return new Promise((resolve,reject)=>{
    if(signal?.aborted) { reject(new DOMException('Aborted','AbortError')); return; }
    const stop=()=>{clearTimeout(timer);reject(new DOMException('Aborted','AbortError'));};
    const timer=setTimeout(()=>{signal?.removeEventListener('abort',stop);resolve();},ms);
    signal?.addEventListener('abort',stop,{once:true});
  });
}
export async function waitJob(id:string,signal:AbortSignal,onProgress:(status:JobStatus)=>void):Promise<JobStatus> {
  for(;;) {
    const status=await api.status(id,signal); onProgress(status);
    if(!['queued','running','cancelling'].includes(status.state)) return status;
    await delay(160,signal);
  }
}
