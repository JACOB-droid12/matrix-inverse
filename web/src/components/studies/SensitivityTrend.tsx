import {useState,useContext,useEffect} from 'react';
import type {Problem} from '../../contracts';
import {useCalculation} from '../GeneralWorkspace';
import {ToolVisibility} from '../DeferredDetails';
import {MathValue} from '../MathText';
interface Sample {delta:string;determinant:string;rank:number;absoluteSolutionChange:string|null;}
interface Trend {jobId:string;samples:Sample[];singularDelta:string|null;alwaysSingular:boolean;}
const num=(v:string)=>{const [n,d]=v.split('/');return Number(n)/(d?Number(d):1);};
export function SensitivityTrend({problem,row,column,rhs,disabled,identity,onInspect}:{problem:Problem;row:number;column:number;rhs:string;disabled:boolean;identity:string;onInspect:(v:string)=>void}){
  const [lower,setLower]=useState('-2'),[upper,setUpper]=useState('2'),[metric,setMetric]=useState<'determinant'|'absoluteSolutionChange'>('determinant');
  const math=useCalculation<Trend>(JSON.stringify([identity,row,column,rhs,lower,upper]),'/api/study/jobs');
  const visible=useContext(ToolVisibility);
  useEffect(()=>{if(!visible)math.cancel();},[visible]);
  const result=math.result,points=result?.samples.map(p=>({x:num(p.delta),y:p[metric]===null?null:num(p[metric]!)}))??[];
  const valid=points.filter((p):p is {x:number;y:number}=>p.y!==null&&Number.isFinite(p.x)&&Number.isFinite(p.y)&&Math.abs(p.x)<=1e6&&Math.abs(p.y)<=1e6);
  const lo=points.length?Math.min(...points.map(p=>p.x)):0,hi=points.length?Math.max(...points.map(p=>p.x)):1,ys=Math.max(1,...valid.map(p=>Math.abs(p.y)));
  const px=(x:number)=>40+(x-lo)*440/(hi-lo||1),py=(y:number)=>140-y*110/ys;
  const marker=result?.singularDelta!==null&&result?.singularDelta!==undefined?num(result.singularDelta):null;
  const safe=valid.length>0&&valid.length===points.filter(p=>p.y!==null).length&&Number.isFinite(lo)&&Number.isFinite(hi);
  return <details className="sensitivity-trend"><summary>Plot a coefficient trend</summary><p>21 exact samples in one calculation. Supported for square matrices up to 5×5. Gaps mark undefined solutions; the singular change is calculated analytically.</p>
    <div className="study-vector"><label>Lower change<input aria-label="Trend lower change" value={lower} maxLength={256} disabled={disabled} onChange={e=>setLower(e.target.value)}/></label><label>Upper change<input aria-label="Trend upper change" value={upper} maxLength={256} disabled={disabled} onChange={e=>setUpper(e.target.value)}/></label></div>
    <button className="button button-secondary" disabled={disabled||math.busy||problem.a.length>5} onClick={()=>void math.calculate({task:'trend',a:problem.a,row,column,rhs:rhs.trim().split(/[\s,]+/),lower,upper,generation:0})}>Plot 21 samples</button>{math.busy&&<p role="status">Calculating trend… <button onClick={math.cancel}>Cancel trend</button></p>}{math.error&&<p role="alert">{math.error}</p>}
    {result&&<><label>Plot metric<select aria-label="Trend metric" value={metric} onChange={e=>setMetric(e.target.value as typeof metric)}><option value="determinant">Determinant</option><option value="absoluteSolutionChange">Absolute solution change</option></select></label>
      {safe?<svg className="trend-plot" viewBox="0 0 520 300" role="img" aria-label={`${metric} versus coefficient change; exact samples are in the table below`}><line x1={40} x2={480} y1={140} y2={140}/>{points.slice(1).map((p,i)=>{const previous=points[i];const cross=metric==='absoluteSolutionChange'&&marker!==null&&previous.x<=marker&&p.x>=marker;return p.y===null||previous.y===null||cross?null:<line className="trend-curve" key={i} x1={px(previous.x)} y1={py(previous.y)} x2={px(p.x)} y2={py(p.y)}/>;})}{valid.map((p,i)=><circle key={i} cx={px(p.x)} cy={py(p.y)} r={3}/>)}{marker!==null&&marker>=lo&&marker<=hi&&<line className="trend-singular" x1={px(marker)} x2={px(marker)} y1={25} y2={255}/>}<text x={40} y={285}>{result.samples[0].delta}</text><text x={440} y={285}>{result.samples[20].delta}</text><text x={40} y={20}>Vertical scale: ±{ys.toPrecision(3)}</text></svg>:<p>These values exceed the plotting range, or all solution changes are undefined. Read the exact sample table.</p>}
      {result.singularDelta!==null?<p>Exact singular change: <MathValue value={result.singularDelta}/> <button className="nav-action" disabled={disabled} onClick={()=>onInspect(result.singularDelta!)}>Inspect singular change</button>. Then select Analyze coefficient change.</p>:<p>{result.alwaysSingular?'Every value of this coefficient leaves A singular.':'Changing this coefficient cannot make A singular.'}</p>}
      <details><summary>Exact samples</summary><table className="study-table"><thead><tr><th>Change</th><th>Determinant</th><th>Rank</th><th>Absolute solution change</th></tr></thead><tbody>{result.samples.map(p=><tr key={p.delta}><td><MathValue value={p.delta}/></td><td><MathValue value={p.determinant}/></td><td>{p.rank}</td><td>{p.absoluteSolutionChange===null?'Undefined':<MathValue value={p.absoluteSolutionChange}/>}</td></tr>)}</tbody></table></details>
      <a href={`/api/workspace/jobs/${result.jobId}/report`}>Download trend evidence</a>
    </>}
  </details>;
}
