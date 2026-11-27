import {Plane,CompositionJourney} from './studies/Geometry';
import {MethodTrace} from './studies/MethodTrace';
import {AnalysisView,Invertibility,Sensitivity,Tuple} from './studies/Evidence';
export {Invertibility,Sensitivity} from './studies/Evidence';
import {ensureEditable,validateRecipes,MAX_INVESTIGATIONS} from '../investigations';
import type {InvestigationRecipe} from '../investigations';
import {SensitivityTrend} from './studies/SensitivityTrend';
import {useEffect,useRef,useState,useContext} from 'react';
import type {Matrix,Problem} from '../contracts';
import {useCalculation} from './GeneralWorkspace';
import {MatrixView} from './MatrixView';
import {MathText,MathValue} from './MathText';
import {parseMatrixBlock} from './MatrixEditor';
import {ToolVisibility} from './DeferredDetails';
import './RoadmapLab.css';

import type {Study,Evidence} from './studies/types';
const tabLabels: Record<Study, string> = {
  comparison: 'Compare',
  composition: 'Compose',
  invertibility: 'Invertibility',
  method: 'Methods',
  sensitivity: 'Change one entry',
};
const number=(v:string)=>{const [n,d]=v.split('/');return Number(n)/(d?Number(d):1);};
const choices:{id:Study;label:string;action:string;description:string}[]=[
  {id:'comparison',label:'Compare matrices',action:'Compare matrices',description:'Compare dimensions, rank, determinant, inverses and the effect on the unit square.'},
  {id:'composition',label:'Compose transformations',action:'Show composition',description:'Apply A then B and compare B then A. See why the product and the undo order matter.'},
  {id:'invertibility',label:'Explore invertibility',action:'Explain invertibility',description:'Connect each invertibility statement to evidence from your current matrix.'},
  {id:'method',label:'Compare 2×2 methods',action:'Compare methods',description:'Compare the direct inverse formula with the recorded Gauss–Jordan operations.'},
  {id:'sensitivity',label:'Change one entry',action:'Analyze coefficient change',description:'Vary a coefficient and inspect rank, singularity, inverse and solution sensitivity with B held fixed.'},
];

export default function RoadmapLab({problem,disabled,reducedMotion,onApply,onRecord,inputIdentity='',inputStatus='Input ready',recipes=[],onRecipes}:{problem:Problem;disabled:boolean;reducedMotion:boolean;onApply:(problem:Problem,restoring?:boolean)=>void;onRecord?:(text:string)=>boolean;inputIdentity?:string;inputStatus?:string;recipes?:InvestigationRecipe[];onRecipes?:(recipes:InvestigationRecipe[])=>void}){
  const [task,setTask]=useState<Study>('comparison'),[other,setOther]=useState('0 -1\n1 0'),[vector,setVector]=useState(['1','1']),[row,setRow]=useState(0),[column,setColumn]=useState(0),[delta,setDelta]=useState('1/100'),[rhs,setRhs]=useState(problem.b.join('\n')),[inputError,setInputError]=useState(''),[recordNotice,setRecordNotice]=useState('');const visible=useContext(ToolVisibility);
  const [setupName,setSetupName]=useState('My investigation'),[pendingSetup,setPendingSetup]=useState<InvestigationRecipe|null>(null);
  const resultHeading=useRef<HTMLHeadingElement>(null);
  const rhsDirty=useRef(false),shape=problem.a.length+'x'+problem.a[0].length;
  const key=JSON.stringify(problem);useEffect(()=>{setRow(v=>Math.min(v,problem.a.length-1));setColumn(v=>Math.min(v,problem.a[0].length-1));},[shape]);
  useEffect(()=>{if(!rhsDirty.current)setRhs(problem.b.join('\n'));},[problem.b.join('|')]);
  useEffect(()=>{if(!pendingSetup)return;const r=pendingSetup;rhsDirty.current=true;setTask(r.task);setOther(r.other);setVector(r.vector);setRow(r.row);setColumn(r.column);setDelta(r.delta);setRhs(r.rhs);setSetupName(r.name);setPendingSetup(null);setRecordNotice('Setup restored. Recalculate to obtain verified evidence.');},[pendingSetup,key]);
  const math=useCalculation<Evidence>(JSON.stringify([inputIdentity,key,task,other,vector,row,column,delta,rhs]),'/api/study/jobs');
  useEffect(()=>{if(!visible||disabled)math.cancel();},[visible,disabled]);
  useEffect(()=>{if(math.result&&visible&&!disabled)resultHeading.current?.focus();},[math.result,visible,disabled]);
  const square=problem.a.length===problem.a[0].length,two=problem.a.length===2&&problem.a[0].length===2;
  const compatible=!(task==='method'||task==='composition')||two;const canStudy=compatible&&(task!=='sensitivity'||square);
  function duplicateSetup(r:InvestigationRecipe){try{onRecipes?.(validateRecipes([...recipes,{...structuredClone(r),id:crypto.randomUUID(),name:r.name.slice(0,70)+' — copy'}]));}catch(error){setInputError(error instanceof Error?error.message:'Could not duplicate this setup.');}}
  function saveSetup(){try{if(!onRecipes)return;const next={id:crypto.randomUUID(),name:setupName.trim(),task,problem:ensureEditable(problem),other,vector,row,column,delta,rhs};const list=validateRecipes([...recipes,next]);onRecipes(list);setRecordNotice('Investigation setup saved locally. Evidence is recalculated when reopened.');}catch(error){setInputError(error instanceof Error?error.message:'Could not save this setup.');}}
  function record(data:Evidence){
    try{
      const setup:InvestigationRecipe={id:crypto.randomUUID(),name:setupName.trim()||choice.label,task,problem:ensureEditable(problem),other,vector,row,column,delta,rhs};
      const saved=recipes.find(r=>r.task===task&&JSON.stringify(r.problem)===JSON.stringify(problem)&&r.other===other&&JSON.stringify(r.vector)===JSON.stringify(vector)&&r.row===row&&r.column===column&&r.delta===delta&&r.rhs===rhs);
      const reference=saved??setup;
      if(!saved&&onRecipes)onRecipes(validateRecipes([...recipes,setup]));
      const text=choice.label+'\nSetup: '+reference.name+' ('+reference.id+').\nA = '+data.a.map(r=>'['+r.join(', ')+']').join('; ')+'\nRank: '+data.left.rank+'; determinant: '+(data.left.determinant??'requires square A')+'.\n'+(task==='sensitivity'?'Fixed B: '+rhs.replace(/\n/g,', ')+'; coefficient R'+(row+1)+' C'+(column+1)+'; change '+delta+'.\n':'')+'Restore the saved setup and recalculate for complete verified evidence.';
      setRecordNotice(onRecord?.(text)?'Investigation recorded in the notebook, with its saved setup reference.':'The notebook has a 5,000-character limit. The setup is available in Saved investigations; download the report for all evidence.');
    }catch(error){setInputError(error instanceof Error?error.message:'Could not record the investigation. Download its report instead.');}
  }
  function analyze(){try{const data:Record<string,unknown>={task,a:problem.a,generation:0};if(task==='comparison'||task==='composition')data.other=parseMatrixBlock(other);if(task==='composition')data.vector=vector;if(task==='sensitivity'){data.row=row;data.column=column;data.delta=delta;data.rhs=rhs.trim().split(/[\s,]+/);}setInputError('');setRecordNotice('');void math.calculate(data);}catch(e){setInputError(e instanceof Error?e.message:'Check the study inputs.');}}
  function applyMatrix(a:Matrix,b?:string[]){try{onApply(ensureEditable({a,b:b??a.map((_,r)=>problem.b[r]??'0'),labels:a[0].map((_,c)=>problem.labels[c]??`x${c+1}`)}));}catch(error){setInputError(error instanceof Error?error.message:'Could not apply this matrix.');}}
  useEffect(()=>{setInputError('');setRecordNotice('');},[key,task]);
  const data=!disabled&&math.result?.task===task?math.result:null,choice=choices.find(c=>c.id===task)!;
  return <section className="roadmap-lab" aria-labelledby="roadmap-title"><h2 id="roadmap-title">Matrix investigations</h2><p>Use the current A as your starting point. Compare exact answers, inspect evidence, and choose a matrix to bring back into your workspace.</p>    <nav className="destination-tabs investigation-tabs" aria-label="Choose a matrix investigation">
      {choices.map(item=><button key={item.id} type="button" title={item.label} aria-current={task===item.id?'true':undefined}
        onClick={()=>setTask(item.id)}>{tabLabels[item.id]}</button>)}
    </nav><p role="status">{inputStatus}</p>
    {onRecipes&&<details><summary>Saved investigations ({recipes.length}/{MAX_INVESTIGATIONS})</summary><p>Setups are saved with this workspace. Reopen and recalculate; results remain temporary. These setups are excluded from public shares.</p><label>Setup name<input aria-label="Investigation setup name" value={setupName} maxLength={80} onChange={e=>setSetupName(e.target.value)}/></label><button className="button button-secondary" disabled={disabled||!setupName.trim()||recipes.length>=MAX_INVESTIGATIONS} onClick={saveSetup}>Save investigation setup</button><ul>{recipes.map(r=><li key={r.id}><strong>{r.name}</strong> · {r.task} <button className="nav-action" disabled={disabled} onClick={()=>{onApply(r.problem,true);setPendingSetup(r);}}>Restore investigation setup</button><button className="nav-action" disabled={disabled||recipes.length>=MAX_INVESTIGATIONS} onClick={()=>duplicateSetup(r)}>Duplicate setup</button><button className="nav-action" disabled={disabled} onClick={()=>onRecipes(recipes.filter(v=>v.id!==r.id))}>Remove setup</button></li>)}</ul></details>}
<p className="study-description">{choice.description}</p>
    {!canStudy&&<p role="status">{task==='sensitivity'?'Select a square A to explore inverse sensitivity.':'This demonstration requires 2×2 A. Your current matrix is preserved.'} <button className="nav-action" disabled={disabled} onClick={()=>applyMatrix([['2','1'],['1','3']])}>Use a 2×2 example</button></p>}
    <div className="investigation-input-layout">
      {!disabled && <MatrixView matrix={problem.a} label="Current matrix A" animate={false}/>}
    {(task==='comparison'||task==='composition')&&<label className="study-input">{task==='comparison'?'Comparison matrix C':'Second transformation B'}<textarea aria-label={task==='comparison'?'Comparison matrix C':'Second transformation B'} value={other} maxLength={65536} disabled={disabled} onChange={e=>setOther(e.target.value)}/></label>}
    </div>
    {task==='composition'&&<fieldset className="study-vector"><legend>Starting vector v</legend>{vector.map((v,i)=><label key={i}>{i===0?'Horizontal':'Vertical'}<input aria-label={`Composition vector ${i===0?'horizontal':'vertical'}`} value={v} maxLength={256} disabled={disabled} onChange={e=>setVector(old=>old.map((x,j)=>j===i?e.target.value:x))}/></label>)}</fieldset>}
    {task==='sensitivity'&&<div className="sensitivity-inputs"><div className="dimension-controls"><label>Entry row<select aria-label="Coefficient row" value={row} disabled={disabled} onChange={e=>setRow(Number(e.target.value))}>{problem.a.map((_,r)=><option value={r} key={r}>R{r+1}</option>)}</select></label><label>Entry column<select aria-label="Coefficient column" value={column} disabled={disabled} onChange={e=>setColumn(Number(e.target.value))}>{problem.a[0].map((_,c)=><option value={c} key={c}>C{c+1}</option>)}</select></label></div><label>Exact change Δ<input aria-label="Exact coefficient change" value={delta} maxLength={256} disabled={disabled} onChange={e=>setDelta(e.target.value)}/></label><label>Adjust the change (−2 to 2)<input aria-label="Adjust coefficient change" type="range" min={-2} max={2} step={.05} value={Math.max(-2,Math.min(2,Number.isFinite(number(delta))?number(delta):0))} disabled={disabled} onChange={e=>setDelta(e.target.value)}/></label><p>Original entry: <MathValue value={problem.a[row]?.[column]??'0'}/>. Adjust the change, then analyze. Dragging the slider does not submit repeated calculations.</p><label>Fixed B, one value per row<textarea aria-label="Fixed right-hand side B" value={rhs} maxLength={65536} disabled={disabled} onChange={e=>{rhsDirty.current=true;setRhs(e.target.value);}}/></label></div>}
    <div className="trace-controls"><button className="button button-primary" disabled={disabled||!canStudy||math.busy} onClick={analyze}>{math.busy?'Calculating…':choice.action}</button>{math.busy&&<button className="button button-secondary" onClick={math.cancel}>Cancel investigation</button>}</div>{math.busy&&<p role="status">{math.phase}</p>}{recordNotice&&<p role="status">{recordNotice}</p>}{(inputError||math.error)&&<p role="alert">{inputError||math.error}</p>}
    {data&&<div className="study-evidence"><h3 ref={resultHeading} className="study-result-title" tabIndex={-1}>Exact investigation result</h3>
      {data.task==='invertibility'&&<Invertibility value={data.left}/>}
      {data.task==='composition'&&<><h3>A then B gives BA; B then A gives AB</h3><p>{data.commute?'For these matrices, the products agree. This pair commutes.':'The products differ. Order changes the transformation.'}</p><div className="study-comparison"><MatrixView matrix={data.ba} label="BA: apply A, then B" animate={false}/><MatrixView matrix={data.ab} label="AB: apply B, then A" animate={false}/></div><div className="study-comparison">{[['v → Av → BAv',data.chainAB],['v → Bv → ABv',data.chainBA]].map(([label,chain])=><div key={String(label)}><h4>{String(label)}</h4><ol>{(chain as string[][]).map((v,i)=><li key={i}><Tuple value={v}/></li>)}</ol></div>)}</div>{data.undo?<><h3>Undo B first, then A</h3><MathText tex={'(BA)^{-1}=A^{-1}B^{-1}'}/><p>Reading right to left: apply B⁻¹, then A⁻¹.</p><ol>{data.undo.map((v,i)=><li key={i}><Tuple value={v}/></li>)}</ol>{data.inverseProduct&&<MatrixView matrix={data.inverseProduct} label="A⁻¹ B⁻¹, verified inverse of BA" animate={false}/>}</>:<p>At least one matrix is singular. This sequence cannot be uniquely undone.</p>}<CompositionJourney data={data} reducedMotion={reducedMotion}/><div className="trace-controls"><button className="button button-secondary" disabled={disabled} onClick={()=>applyMatrix(data.ba)}>Use BA in workspace</button><button className="button button-secondary" disabled={disabled} onClick={()=>applyMatrix(data.ab)}>Use AB in workspace</button></div></>}
      {data.task==='method'&&<><h3>Direct 2×2 formula</h3><p>This formula requires det(A) ≠ 0.</p><MathText tex={'A^{-1}=\\frac{1}{ad-bc}\\begin{bmatrix}d&-b\\\\-c&a\\end{bmatrix}'}/><p>ad = <MathValue value={data.ad}/>; bc = <MathValue value={data.bc}/>; ad − bc = <MathValue value={data.determinant}/>.</p><MatrixView matrix={data.adjugate} label="Swap a and d; negate b and c" animate={false}/>{data.direct?<><MatrixView matrix={data.direct} label="Divide every entry by the determinant" animate={false}/><p>Both methods produce the same exact inverse. Both identity products are verified.</p></>:<p>The determinant is zero. Division by zero is undefined, and elimination also finds that A has no inverse.</p>}<MethodTrace data={data} reducedMotion={reducedMotion}/></>}
      {data.task==='sensitivity'&&<><Sensitivity data={data}/><button className="button button-secondary" disabled={disabled} onClick={()=>applyMatrix(data.right.a,data.rhs)}>Apply A and B</button><SensitivityTrend problem={problem} row={row} column={column} rhs={rhs} disabled={disabled} identity={inputIdentity+key} onInspect={setDelta}/></>}
      {(data.task==='comparison'||data.task==='sensitivity')?<><div className="study-comparison"><AnalysisView value={data.left} label={task==='comparison'?'A':'Original A'}/><AnalysisView value={data.right} label={task==='comparison'?'C':'Changed A′'}/></div>{data.task==='comparison'&&<><div className="comparison-table-scroll" role="region" aria-label="Matrix comparison" tabIndex={0}>
        <table className="study-table"><thead><tr><th scope="col">Property</th><th scope="col">A</th><th scope="col">C</th></tr></thead>
        <tbody>
          <tr><th scope="row">Rank</th><td>{data.left.rank}</td><td>{data.right.rank}</td></tr>
          <tr><th scope="row">Determinant</th>{[data.left,data.right].map((value,index)=><td key={index}>{value.determinant===null?'Requires square matrix':<MathValue value={value.determinant}/>}</td>)}</tr>
          <tr><th scope="row">Inverse</th>{[data.left,data.right].map((value,index)=><td key={index}>{value.inverse?'Exists':value.square?'Does not exist':'Requires square matrix'}</td>)}</tr>
        </tbody></table>
        </div>{data.difference?<MatrixView matrix={data.difference} label="Entry-by-entry change C − A" animate={false}/>:<p>The dimensions differ, so entry-by-entry subtraction is not defined.</p>}<Plane left={data.left.a} right={data.right.a} labels={['A','C']} reducedMotion={reducedMotion}/></>}{data.task==='sensitivity'&&<Plane left={data.left.a} right={data.right.a} labels={['Original A','Changed A′']} reducedMotion={reducedMotion}/>}<button className="button button-secondary" disabled={disabled} onClick={()=>applyMatrix(data.right.a)}>Use {task==='comparison'?'C':'changed A'} in workspace</button></>:data.task==='invertibility'?<AnalysisView value={data.left} label="Current A"/>:null}
      {onRecord&&<><button className="button button-secondary" disabled={disabled} onClick={()=>record(data)}>Record investigation in notebook</button></>}
      <div className="result-downloads"><a href={`/api/workspace/jobs/${data.jobId}/report?format=json`}>Download evidence JSON</a><a href={`/api/workspace/jobs/${data.jobId}/report`}>Download investigation text</a><a href={`/api/workspace/jobs/${data.jobId}/report?format=pdf`}>Download investigation PDF</a></div><p className="study-storage-note">These investigation results are temporary. Save the setup to repeat the experiment, or download its evidence. If a report has expired, select the investigation action above to recalculate. Notes and saved workspaces stay in this browser.</p>
    </div>}
  </section>;
}
