import {useEffect,useState} from 'react';
import type {InverseResult} from '../contracts';
import {api} from '../api';
import {dotEvidence} from '../inverseTeaching';
import {MathValue} from './MathText';

export function InverseVerification({result}:{result:InverseResult}){
  const [open,setOpen]=useState(false);
  const [exact,setExact]=useState<InverseResult|null>(null);
  const [error,setError]=useState('');
  const [retry,setRetry]=useState(0);
  const [order,setOrder]=useState<'forward'|'reverse'>('forward');
  const [cell,setCell]=useState<[number,number]>([0,0]);
  useEffect(()=>{
    if(!open)return;
    const controller=new AbortController();setExact(null);setError('');
    api.result(result.jobId,'fraction',6,controller.signal).then(value=>{if(!controller.signal.aborted)setExact(value);}).catch(e=>{if(!controller.signal.aborted)setError(e instanceof Error?e.message:'Exact evidence could not be loaded.');});
    return()=>controller.abort();
  },[result.jobId,open,retry]);
  const current=exact?.jobId===result.jobId?exact:null;
  const left=current&&(order==='forward'?current.a:current.inverse),right=current&&(order==='forward'?current.inverse:current.a);
  const product=current&&(order==='forward'?current.aInverse:current.inverseA);
  let evidence:ReturnType<typeof dotEvidence>|null=null,arithmeticError='';
  if(left&&right){try{evidence=dotEvidence(left,right,...cell);}catch(e){arithmeticError=e instanceof Error?e.message:'The arithmetic could not be expanded.';}}
  return <details className="inverse-verification" onToggle={e=>setOpen(e.currentTarget.open)}><summary>Inspect the proof: AA⁻¹ = I and A⁻¹A = I</summary>
    <p>Select a product cell to see its exact row-by-column calculation.</p>
    <label>Multiplication order<select value={order} onChange={e=>setOrder(e.target.value as typeof order)}><option value="forward">A × A⁻¹</option><option value="reverse">A⁻¹ × A</option></select></label>
    {error?<p role="alert">{error} Recalculate the matrix if the result has expired. <button className="nav-action" onClick={()=>setRetry(v=>v+1)}>Retry exact evidence</button></p>:!current?<p role="status">Loading exact verification…</p>:<>
    {product&&<div className="matrix-scroll" tabIndex={0} role="region" aria-label="Selectable exact identity product"><table className="matrix-table"><caption>{order==='forward'?'A × A⁻¹':'A⁻¹ × A'}: exact product</caption><tbody>{product.map((row,r)=><tr key={r}>{row.map((value,c)=><td key={c}><button className="proof-cell" aria-label={'Inspect product row '+(r+1)+', column '+(c+1)} aria-pressed={cell[0]===r&&cell[1]===c} onClick={()=>setCell([r,c])}><MathValue value={value}/></button></td>)}</tr>)}</tbody></table></div>}
    {result.size>1&&<button className="nav-action" onClick={()=>setCell(cell[0]===0&&cell[1]===0?[0,1]:[0,0])}>Inspect {cell[0]===0&&cell[1]===0?'an off-diagonal zero':'a diagonal one'}</button>}
    {evidence&&<div className="proof-expansion" role="status"><h3>Row {cell[0]+1} × column {cell[1]+1}</h3><p>The selected {cell[0]===cell[1]?'diagonal':'off-diagonal'} entry must equal {evidence.expected}.</p><ol>{evidence.terms.map((term,i)=><li key={i}>(<MathValue value={term.left}/>) × (<MathValue value={term.right}/>) = <MathValue value={term.product}/></li>)}</ol><p>Sum: {evidence.terms.map((term,i)=><span key={i}>{i>0?' + ':''}(<MathValue value={term.product}/>)</span>)} = <MathValue value={evidence.total}/></p><p>{evidence.matches?'Matches the identity entry exactly.':'This entry does not match the identity. Recalculate to obtain fresh evidence.'}</p></div>}
    {arithmeticError&&<p role="status">{arithmeticError}</p>}
    </>}
  </details>;
}

