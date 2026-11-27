import {useState} from 'react';
import type {Matrix,Operation,Problem} from '../contracts';
import {identityProgress,inverseExamples} from '../inverseTeaching';
import {MathText,MathValue} from './MathText';
import './InverseTeaching.css';

export function InverseMilestones({stage,singular}:{stage:1|2|3;singular:boolean}){
  const current=stage===1?0:stage===2?2:singular?3:4;
  return <div className="inverse-milestones"><ol aria-label="Inverse demonstration milestones">{['Inspect A','Attach I','Reduce both blocks',singular?'Explain the failed pivot':'Read A⁻¹',singular?'No inverse exists':'Verify'].map((title,i)=><li key={title} aria-current={i===current?'step':undefined}>{title}</li>)}</ol><p>{singular?'Reduction cannot reach the identity: inspect the failed pivot.':stage===1?'Start with a square A and attach an identity of the same order.':stage===2?'Every row operation acts on the full augmented matrix.': 'The right block is A⁻¹ because the left block has become I. Verify both multiplication orders below.'}</p></div>;
}
export function InverseExamplePicker({disabled,onExample}:{disabled:boolean;onExample:(p:Problem)=>void}){
  const [choice,setChoice]=useState('starter');
  const example=inverseExamples.find(item=>item.id===choice)!;
  return <details className="inverse-example-picker">
    <summary>Choose an inverse example</summary>
    <label>Example<select value={choice} disabled={disabled} onChange={event=>setChoice(event.target.value)}>
      {inverseExamples.map(item=><option key={item.id} value={item.id}>{item.title}</option>)}
    </select></label>
    <p>{example.purpose}</p>
    <p className="example-preview">{example.a.map(row=>'[ '+row.join(', ')+' ]').join('  ')}</p>
    <button className="button button-secondary" disabled={disabled} onClick={()=>onExample({
      a:example.a.map(row=>[...row]),b:example.a.map(()=> '0'),labels:example.a.map((_,i)=>'x'+(i+1))
    })}>Load example matrix</button>
    <p className="example-note">Loading replaces the current matrix. Undo edit restores it.</p>
  </details>;
}

export function InverseSetup({problem}:{problem:Problem}){
  const n=problem.a.length,square=n===problem.a[0].length;
  return <aside className="inverse-setup">
    <h2>What happens next?</h2>
    <div className="inverse-guide-equation"><MathText tex={'[A\\mid I] \\longrightarrow [I\\mid A^{-1}]'} display/></div>
    <p>The same row operations change both blocks.</p>
    <details><summary>Why attach the identity?</summary><p>A has {n} rows and {problem.a[0].length} columns. {square?'Attach I of order '+n+': it has 1s on its diagonal and 0s everywhere else.':'A standard inverse requires equal rows and columns.'}</p>{square&&<div className="identity-construction" aria-label={'Identity of order '+n}><table className="matrix-table"><caption>I of order {n}</caption><tbody>{Array.from({length:n},(_,r)=><tr key={r}>{Array.from({length:n},(_,c)=><td key={c}>{r===c?'1':'0'}</td>)}</tr>)}</tbody></table></div>}<p>The identity records the operations that undo A. If their combined transformation is E, then EA = I and EI = E, so E = A⁻¹.</p><p>Scaling requires a nonzero factor. Swapping moves whole rows. Replacement changes only the target row. Apply each operation across both blocks.</p></details>
  </aside>;
}
export function IdentityChecklist({matrix,size}:{matrix:Matrix;size:number}){
  const progress=identityProgress(matrix,size);
  return <details className="identity-checklist"><summary>Identity progress: {progress.columns.filter(Boolean).length} of {size} columns complete</summary><ul><li>{progress.diagonal?'Complete':'In progress'}: diagonal entries equal 1.</li><li>{progress.offDiagonal?'Complete':'In progress'}: off-diagonal entries equal 0.</li></ul><p>{progress.columns.map((done,c)=>'C'+(c+1)+(done?' complete':' in progress')).join(' · ')}</p><p>This checks the current exact left block. Explore may take another valid route and change a completed column.</p></details>;
}
export function OperationTeaching({operation}:{operation:Operation|null}){
  if(!operation)return <p className="operation-teaching">Starting at [A | I]. Choose Next step to see the first recorded operation.</p>;
  return <div className="operation-teaching"><p>{operation.kind==='swap'?'Exchange the complete rows in both blocks.':operation.kind==='scale'?<>Multiply every entry of R{operation.target+1} by <MathValue value={operation.factor??'1'}/>. The factor must be nonzero.</>:<>Add <MathValue value={operation.factor??'0'}/> times R{(operation.source??0)+1} to R{operation.target+1}. The source row stays unchanged.</>}</p><p>{operation.explanation}</p></div>;
}

