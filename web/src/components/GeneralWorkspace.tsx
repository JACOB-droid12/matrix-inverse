import {useContext,useEffect,useRef,useState} from 'react';
import type {GeneralResult,JobStatus,Matrix,Operation,Problem,TracePage} from '../contracts';
import {api,request,waitJob,finishCancellation,registerOptionalCalculation,cancelOptionalCalculations} from '../api';
import {ToolVisibility} from './DeferredDetails';
import {MatrixView} from './MatrixView';
import {MathValue} from './MathText';
import {parseMatrixBlock} from './MatrixEditor';
import './MatrixEditor.css';

export function useCalculation<T>(identity:string,endpoint='/api/workspace/jobs'){
  const [result,setResult]=useState<T|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[phase,setPhase]=useState('');
  const resultIdentity=useRef<string|null>(null);
  const current=useRef<{controller:AbortController;submission:Promise<JobStatus>}|null>(null);
  function cancel(){const run=current.current;current.current=null;run?.controller.abort();if(run)finishCancellation(run.submission);setBusy(false);}
  useEffect(()=>registerOptionalCalculation(cancel),[]);
  useEffect(()=>{cancel();setResult(null);setError('');return()=>{const run=current.current;current.current=null;run?.controller.abort();if(run)finishCancellation(run.submission);};},[identity]);
  async function calculate(data:unknown){cancelOptionalCalculations();cancel();setResult(null);setError('');setBusy(true);const controller=new AbortController();const submission=request<JobStatus>(endpoint,{method:'POST',body:JSON.stringify(data)});const run={controller,submission};current.current=run;
    try{const job=await submission;if(current.current!==run){await api.cancel(job.id);return;}const done=await waitJob(job.id,controller.signal,status=>setPhase(status.state==='queued'?'Waiting for a worker…':'Calculating exactly…'));if(done.state==='failed')throw new Error(done.error?.message??'Calculation failed.');if(done.state==='cancelled')return;const value=await request<T>(`/api/workspace/jobs/${job.id}/result`,{signal:controller.signal});if(current.current===run){resultIdentity.current=identity;setResult(value);}}catch(e){if(!controller.signal.aborted)setError(e instanceof Error?e.message:'Could not calculate.');}finally{if(current.current===run){setBusy(false);current.current=null;}}
  }
  return {result:resultIdentity.current===identity?result:null,busy,error,phase,calculate,cancel};
}

export function ExactTrace({result,reducedMotion,speed=1,initialCursor=0,onPosition}:{result:GeneralResult;reducedMotion:boolean;speed?:number;initialCursor?:number;onPosition?:(cursor:number)=>void}){
  const [cursor,setCursor]=useState(initialCursor),[operation,setOperation]=useState<Operation|null>(null),[playing,setPlaying]=useState(false),[loading,setLoading]=useState(false),[error,setError]=useState(''),[rate,setRate]=useState(speed);
  const visible = useContext(ToolVisibility);
  useEffect(() => { if (!visible) setPlaying(false); }, [visible]);
  useEffect(()=>{setCursor(Math.min(initialCursor,result.traceCount));setOperation(null);setPlaying(false);},[result.jobId]);
  useEffect(()=>{if(initialCursor!==cursor){setPlaying(false);setCursor(Math.min(initialCursor,result.traceCount));}},[initialCursor]);
  useEffect(()=>{onPosition?.(cursor);},[cursor]);
  useEffect(()=>{const controller=new AbortController();setOperation(null);setError('');if(!cursor){setLoading(false);return()=>controller.abort();}setLoading(true);request<TracePage>(`/api/workspace/jobs/${result.jobId}/trace?start=${cursor-1}`,{signal:controller.signal}).then(page=>{if(!controller.signal.aborted)setOperation(page.operations[0]);}).catch(e=>{if(!controller.signal.aborted){setError(e instanceof Error?e.message:'Step unavailable.');setPlaying(false);}}).finally(()=>{if(!controller.signal.aborted)setLoading(false);});return()=>controller.abort();},[result.jobId,cursor]);
  useEffect(()=>{if(!visible||!playing||loading||error)return;if(cursor>=result.traceCount){setPlaying(false);return;}const timer=setTimeout(()=>setCursor(c=>c+1),(reducedMotion?400:1000)/rate);return()=>clearTimeout(timer);},[playing,loading,error,cursor,result.traceCount,rate,reducedMotion,visible]);
  useEffect(()=>{const hidden=()=>{if(document.hidden)setPlaying(false);};document.addEventListener('visibilitychange',hidden);return()=>document.removeEventListener('visibilitychange',hidden);},[]);
  function seek(value:number){setPlaying(false);setCursor(Math.max(0,Math.min(result.traceCount,value)));}
  return <section className="exact-trace-inspector"><h3>Follow the row operations</h3><p>{result.task==='system'?'Apply each operation across [A | B].':'Apply each operation to A. No right-hand-side vector is attached.'} Select a changed entry to inspect its exact arithmetic.</p>
    <div className="trace-controls"><button className="button button-secondary" onClick={()=>seek(cursor-1)} disabled={!cursor}>Previous</button><button className="button button-secondary" disabled={!result.traceCount} onClick={()=>{if(cursor===result.traceCount)setCursor(0);setPlaying(v=>!v);}}>{playing?'Pause':'Play'}</button><button className="button button-secondary" onClick={()=>seek(cursor+1)} disabled={cursor>=result.traceCount}>Next</button><span role="status">Step {cursor} of {result.traceCount}</span><label>Speed <select aria-label="Row reduction playback speed" value={rate} onChange={e=>setRate(Number(e.target.value))}><option value={.5}>0.5×</option><option value={1}>1×</option><option value={2}>2×</option></select></label><input aria-label="Choose row reduction step" type="range" min={0} max={result.traceCount} value={cursor} onChange={e=>seek(Number(e.target.value))}/><button className="nav-action" onClick={()=>seek(result.traceCount)}>Jump to RREF</button></div>
    <div className="trace-pivots" aria-label="Jump to a pivot">{result.pivotSteps?.map(p=><button className="nav-action" key={p.column} onClick={()=>seek(p.step)}>Pivot {p.column<result.columns?`C${p.column+1}`:'B'}</button>)}</div>
    {loading&&<p role="status">Loading exact operation…</p>}{error&&<p role="alert">{error}</p>}{(!cursor||operation)&&<><MatrixView matrix={operation?.after??result.initial} label={cursor?'Recorded result':'Starting matrix'} operation={operation} animate={!reducedMotion} reducedMotion={reducedMotion} speed={rate} split={result.task==='system'?result.columns:undefined}/>{operation&&<details><summary>Before this operation</summary><MatrixView matrix={operation.before} label="Before" animate={false} split={result.task==='system'?result.columns:undefined}/></details>}</>}
  </section>;
}

export function GeneralAnswer({result,reducedMotion,speed,onEdit,initialCursor,onPosition}:{result:GeneralResult;reducedMotion:boolean;speed:number;onEdit:()=>void;initialCursor?:number;onPosition?:(cursor:number)=>void}){
  const system=result.task==='system';
  const split=system?result.columns:undefined;
  return <section className="general-result">
    <h2>{!system?'Your row reduction is ready':result.kind==='unique'?'A unique solution':result.kind==='infinite'?'Infinitely many solutions':'These equations have no solution'}</h2>
    {result.display==='decimal'&&<p>Result values may be rounded. The walkthrough, calculations and downloaded reports remain exact.</p>}
    <div className="reduction-comparison">
      <MatrixView matrix={result.final} label={system?'Reduced row echelon form [A | B]':'Reduced row echelon form of A'} split={split} animate={false}/>
      <aside className="reduction-evidence">
        <h3>Rank and pivots</h3>
        <p>{result.rows} × {result.columns} coefficient matrix</p>
        <p><strong>Rank(A): {result.rank}</strong>{system&&<> · Rank([A | B]): {result.augmentedRank}</>}</p>
        <p>Pivot columns: {result.pivotColumns.map(c=>c+1).join(', ')||'none'}. Free columns: {result.freeColumns.map(c=>c+1).join(', ')||'none'}.</p>
      </aside>
    </div>
    <details className="reduction-original">
      <summary>{system?'Show the original system':'Show the original matrix'}</summary>
      <MatrixView matrix={result.initial} label={system?'Original system [A | B]':'Original matrix A'} split={split} animate={false}/>
    </details>
    {result.particular&&<><h3>{result.freeColumns.length?'A particular solution':'Solution'}</h3><p>{result.particular.map((v,i)=><span key={i}>{result.labels[i]} = <MathValue value={v}/>{i<result.columns-1?'; ':''}</span>)}</p><p>Substitution into every original equation is verified exactly.</p></>}
    {result.contradiction&&<p role="status">The reduced system contains {result.contradiction}. A row with zero coefficients cannot equal a nonzero B, so no vector satisfies all equations.</p>}
    {result.basis.length>0&&<div className="exact-evidence"><h3>{result.task==='system'&&result.kind!=='no_solution'?'Describe every solution':'Directions that A sends to zero'}</h3>{result.task==='system'&&result.kind!=='no_solution'&&<p>X = p + Σ tᵢvᵢ for i = 1 through {result.basis.length}. Each tᵢ is any real number; p is the particular solution above.</p>}{result.basis.map((v,i)=><p key={i}>v{i+1} = ({v.map((value,c)=><span key={c}><MathValue value={value}/>{c<v.length-1?', ':''}</span>)}). A v{i+1} = 0 is verified exactly.</p>)}<p>These independent nullspace directions show which changes to an input cannot be recovered from its output.</p></div>}
    <div className="result-downloads"><a href={`/api/workspace/jobs/${result.jobId}/report`}>Download exact text</a><a href={`/api/workspace/jobs/${result.jobId}/report?format=pdf`}>Download PDF</a><button className="nav-action" onClick={onEdit}>Edit input</button></div><ExactTrace result={result} reducedMotion={reducedMotion} speed={speed} initialCursor={initialCursor} onPosition={onPosition}/>
  </section>;
}

export function SingularEvidence({problem,disabled=false,reducedMotion}:{problem:Problem;disabled?:boolean;reducedMotion:boolean}){
  const math=useCalculation<GeneralResult>(JSON.stringify(problem.a));
  return <details className="exact-evidence"><summary>Explain rank and lost directions</summary><p>Find exact rank and a nonzero vector that A sends to zero. A square matrix with such a vector cannot be uniquely undone.</p><button className="button button-secondary" disabled={disabled||math.busy} onClick={()=>void math.calculate({task:'reduction',a:problem.a,labels:problem.labels,generation:0})}>Calculate exact evidence</button>{math.busy&&<p role="status">{math.phase} <button onClick={math.cancel}>Cancel</button></p>}{math.error&&<p role="alert">{math.error}</p>}{math.result&&<><p>Rank(A) = {math.result.rank} of {math.result.columns} columns.</p>{math.result.basis.map((v,i)=><p key={i}>v{i+1} = ({v.join(', ')}); A v{i+1} = 0, verified exactly.</p>)}<ExactTrace result={math.result} reducedMotion={reducedMotion}/></>}</details>;
}

interface CandidateResult {jobId:string;correct:boolean;ac:Matrix;ca:Matrix;mismatches:{product:string;row:number;column:number;actual:string;expected:string;terms:[string,string][]}[];}
export function CandidateChecker({problem,disabled=false,reducedMotion,inputIdentity=''}:{problem:Problem;disabled?:boolean;reducedMotion:boolean;inputIdentity?:string}){
  const [text,setText]=useState(''),[inputError,setInputError]=useState('');const math=useCalculation<CandidateResult>(inputIdentity+JSON.stringify(problem.a)+text);const square=problem.a.every(row=>row.length===problem.a.length);
  useEffect(() => { if (disabled) math.cancel(); }, [disabled]);
  function check(){try{const candidate=parseMatrixBlock(text);setInputError('');void math.calculate({task:'candidate',a:problem.a,labels:problem.labels,candidate,generation:0});}catch(e){setInputError(e instanceof Error?e.message:'Check your candidate.');}}
  return <section className="candidate-tools" data-reduced-motion={reducedMotion}><h2>Find my mistake</h2><p>Enter your proposed inverse C. We check both AC and CA and show the exact arithmetic where they differ from I.</p>{!square?<p>Select a square A to check a proposed inverse.</p>:<><label htmlFor="candidate-inverse-input">Proposed inverse C</label><textarea id="candidate-inverse-input" value={text} maxLength={65536} placeholder={'1 0\n0 1'} onChange={e=>setText(e.target.value)}/><button className="button button-secondary" disabled={disabled||math.busy||!text.trim()} onClick={check}>Check my inverse</button>{math.busy&&<p role="status">{math.phase} <button onClick={math.cancel}>Cancel</button></p>}{(inputError||math.error)&&<p role="alert">{inputError||math.error}</p>}{!disabled&&math.result&&<><h3 aria-live="polite">{math.result.correct?'Both identity checks pass exactly':'This candidate does not pass the identity check'}</h3><div className="matrix-blocks"><MatrixView matrix={math.result.ac} label="AC" animate={false}/><MatrixView matrix={math.result.ca} label="CA" animate={false}/></div>{!math.result.correct&&<><p>Each mismatch below gives evidence. It does not identify how the original error happened.</p><ol className="candidate-mismatches">{math.result.mismatches.map((v,i)=><li key={i}><strong>{v.product}, R{v.row+1} C{v.column+1}:</strong> {v.terms.map(([a,b])=>`(${a}) × (${b})`).join(' + ')} = {v.actual}; expected {v.expected}.</li>)}</ol></>}<div className="result-downloads"><a href={`/api/workspace/jobs/${math.result.jobId}/report`}>Download verification</a></div></>}</>}
  </section>;
}
