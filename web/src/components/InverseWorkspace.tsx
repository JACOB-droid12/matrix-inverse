import {useEffect,useId,useRef,useState} from 'react';
import type {InverseResult,Matrix} from '../contracts';
import {api} from '../api';
import {identityProgress} from '../inverseTeaching';
import {exactValueToTex} from '../mathFormatting';
import {MatrixView} from './MatrixView';
import {MathValue} from './MathText';
import './InverseWorkspace.css';
import {MatrixEditor} from './MatrixEditor';
import {InverseExtraction} from './InverseExtraction';
import {InverseVerification} from './InverseVerification';

export function CopyInverse({matrix,primary=false,exactJobId,exactMatrix}:{matrix:Matrix;primary?:boolean;exactJobId?:string;exactMatrix?:Matrix}){
  const [text,setText]=useState('');
  const [notice,setNotice]=useState('');
  const [busy,setBusy]=useState(false);
  const pending=useRef<AbortController|null>(null);
  const copyIdentity=exactJobId??JSON.stringify(matrix);
  useEffect(()=>{
    setText('');
    setNotice('');
    setBusy(false);
    return ()=>pending.current?.abort();
  },[copyIdentity]);

  async function copy(latex:boolean){
    pending.current?.abort();
    const controller=new AbortController();
    pending.current=controller;
    setBusy(true);
    setNotice('');
    try{
      const values=exactMatrix??(exactJobId?(await api.result(exactJobId,'fraction',6,controller.signal)).inverse:matrix);
      if(controller.signal.aborted)return;
      if(!values)throw new Error('Exact inverse unavailable.');
      const value=latex
        ? '\\begin{bmatrix}'+values.map(row=>row.map(v=>exactValueToTex(v)??v).join(' & ')).join(' \\\\ ')+'\\end{bmatrix}'
        : values.map(row=>row.join('\t')).join('\n');
      setText(value);
      try{
        await navigator.clipboard.writeText(value);
        if(!controller.signal.aborted)setNotice('Inverse copied.');
      }catch{
        if(!controller.signal.aborted)setNotice('Select the text below to copy the inverse.');
      }
    }catch{
      if(!controller.signal.aborted)setNotice('The exact inverse could not be copied. Try again or recalculate if the result has expired.');
    }finally{
      if(!controller.signal.aborted)setBusy(false);
    }
  }
  return <div className="inverse-copy">
    <button className={primary?'button button-primary':'button button-secondary'} disabled={busy} onClick={()=>void copy(false)}>Copy inverse</button>
    <button className="nav-action" disabled={busy} onClick={()=>void copy(true)}>Copy LaTeX</button>
    {notice&&<p role="status">{notice}</p>}
    {text&&<details open={notice.startsWith('Select')||undefined}>
      <summary>Selectable inverse</summary>
      <textarea aria-label="Inverse text" value={text} readOnly onFocus={event=>event.currentTarget.select()}/>
    </details>}
  </div>;
}

export function InverseEditor(props:Parameters<typeof MatrixEditor>[0]){return <MatrixEditor {...props}/>;}

function IdentityProduct({matrix,label}:{matrix:Matrix|null;label:string}){
  return <div className="matrix-scroll" role="region" aria-label={label+' product'} tabIndex={0}>
    {matrix ? <table className="matrix-table">
      <caption>{label}</caption>
      <tbody>{matrix.map((row,r)=><tr key={r}>
        <th scope="row" className="visually-hidden">Row {r+1}</th>
        {row.map((value,c)=><td key={c}><MathValue value={value}/></td>)}
      </tr>)}</tbody>
    </table> : <p>{label} evidence is unavailable.</p>}
  </div>;
}

export function InverseChecks({result}:{result:InverseResult}){
  const heading=useId();
  const verified=[result.aInverse,result.inverseA].every(product=>product&&identityProgress(product,result.size).columns.every(Boolean));
  return <aside className="inverse-answer-check" aria-labelledby={heading}>
    <h3 id={heading}>Exact verification</h3>
    <p role="status">{verified?'Both products equal the identity exactly.':'The identity checks could not be confirmed.'}</p>
    <div className="identity-products">
      <IdentityProduct matrix={result.aInverse} label="AA⁻¹"/>
      <IdentityProduct matrix={result.inverseA} label="A⁻¹A"/>
    </div>
  </aside>;
}

export function InverseAnswer({result,onSystem,onReview,reducedMotion=false,exactInverse}:{result:InverseResult;onSystem:()=>void;onReview?:()=>void;reducedMotion?:boolean;exactInverse?:Matrix}){
  const [showExtraction,setShowExtraction]=useState(false);
  return <section className="result-panel inverse-result" aria-labelledby="inverse-result-title">
    <h2 id="inverse-result-title" tabIndex={-1}>{result.inverse?'Your inverse is ready':'This matrix has no inverse'}</h2>
    {result.inverse?<><div className="inverse-answer-workbench">
      <div className="inverse-answer-main">
        <MatrixView matrix={result.inverse} label="Inverse A⁻¹" animate={false}/>
        <CopyInverse key={result.jobId} matrix={result.inverse} primary exactJobId={result.jobId} exactMatrix={exactInverse}/>
      </div>
      <InverseChecks result={result}/>
    </div>
    {onReview&&<button className="button button-secondary" onClick={onReview}>Watch how this inverse was found</button>}
    <InverseVerification key={result.jobId} result={result}/>
    <details className="inverse-extraction-details" onToggle={event=>setShowExtraction(event.currentTarget.open)}>
      <summary>See how the inverse was extracted</summary>
      {showExtraction&&<InverseExtraction result={result} reducedMotion={reducedMotion}/>}
    </details></>:<>
      <p>{result.failureReason}</p>
      {result.failedPivotColumn!==null&&<p>No nonzero pivot was available in coefficient column {result.failedPivotColumn+1}. Review the recorded steps to see why the left block cannot become I.</p>}
      <p>Without a pivot in every column, A cannot become the identity. Different inputs can map to the same output, so a unique inverse cannot recover them.</p>
    </>}
    <div id="result-actions"/>
    <button className="nav-action" onClick={onSystem}>Use this A to solve a system</button>
  </section>;
}
