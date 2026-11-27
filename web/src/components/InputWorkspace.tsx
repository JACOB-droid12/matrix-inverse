import {useEffect,useId,useRef,useState,useLayoutEffect} from 'react';
import type {ReactNode} from 'react';
import {SystemClipboard} from './SystemClipboard';
import {gsap} from 'gsap';
import {exactValueToTex,literalMathText,variableLabelToTex} from '../mathFormatting';
import {useWorkspace} from '../useWorkspace';
import {isInputDiagnostic} from '../inputValidation';
import {ProblemEditor,ProblemExamples} from './ProblemEditor';
import {EquationEditor} from './EquationEditor';
import {RandomSystemPanel} from './RandomSystemPanel';
import './InputWorkspace.css';

export function InputWorkspace({workspace:w,tools,methodGuide}:{workspace:ReturnType<typeof useWorkspace>;tools?:ReactNode;methodGuide?:ReactNode}){
  const {preview,failure:activeFailure,identity,state}=w.validation;
  const current=state==='ready',checked=current?identity:'';
  const tabId=useId(),panelId=`${tabId}-input-panel`;
  const focusMode=useRef<'grid'|'equations'|null>(null),submitting=useRef<symbol|null>(null);
  const root=useRef<HTMLDivElement>(null);const [copyText,setCopyText]=useState('');const [copyNotice,setCopyNotice]=useState('');
  const draft=w.inputDraft,locked=w.busy||Boolean(w.pendingRecovery||w.rawRecovery);
  const latestIdentity=useRef(identity);latestIdentity.current=identity;
  useEffect(()=>{submitting.current=null;setCopyText('');setCopyNotice('');},[identity]);
  useLayoutEffect(()=>{if(focusMode.current===draft.mode){root.current?.querySelector<HTMLElement>(`[data-input-mode="${draft.mode}"]`)?.focus();focusMode.current=null;}},[draft.mode]);
  useLayoutEffect(()=>{if(w.reducedMotion||!root.current)return;const node=root.current.querySelector(draft.mode==='equations'?'.equation-editor':'.problem-editor');if(!node)return;const tween=gsap.fromTo(node,{opacity:.8,y:8,clipPath:'inset(0 0 2% 0)'},{opacity:1,y:0,clipPath:'inset(0 0 0% 0)',duration:.28,ease:'power3.out',clearProps:'transform,opacity,clipPath'});return()=>{tween.kill();gsap.set(node,{clearProps:'transform,opacity,clipPath'});};},[draft.mode,w.reducedMotion]);
  const copy=async(latex:boolean)=>{if(!current||!preview||locked)return;const p=preview.problem;const value=latex?'\\left\\{\\begin{aligned}'+p.a.map((row,r)=>row.map((v,c)=>`(${exactValueToTex(v)??literalMathText(v)})${variableLabelToTex(p.labels[c])}`).join(' + ')+` &= ${exactValueToTex(p.b[r])}`).join(' \\\\ ')+'\\end{aligned}\\right.':draft.mode==='equations'?draft.source:p.a.map((row,r)=>row.map((v,c)=>`${v}*${draft.variables[c]??preview.variables[c]}`).join(' + ')+` = ${p.b[r]}`).join('\n');setCopyText(value);try{await navigator.clipboard.writeText(value);if(latestIdentity.current===identity)setCopyNotice(latex?'LaTeX copied.':'Equations copied.');}catch{if(latestIdentity.current===identity)setCopyNotice('Clipboard unavailable. Select the text below to copy it.');}};
  const solve=()=>{if(!current||!preview||locked||submitting.current)return;const token=Symbol();submitting.current=token;w.commitInput(preview.problem);void w.solve().finally(()=>{if(submitting.current===token)submitting.current=null;});};
  const cancel=()=>{submitting.current=null;w.cancel();};
  const changeMode=(mode:'grid'|'equations')=>{if(locked)return;focusMode.current=mode;if(!current||!preview||draft.gridBackup||draft.equationBackup){w.switchRetainedInput(mode);return;}if(mode===draft.mode){root.current?.querySelector<HTMLElement>(`[data-input-mode="${mode}"]`)?.focus();focusMode.current=null;return;}w.switchInput(mode,preview.problem);};
  const retry=()=>{if(!locked)w.validation.retry();};
  return <div className="input-connected-workspace" ref={root}>
    <div className="input-mode-tabs" role="tablist" aria-label="Input method">{(['grid','equations'] as const).map((mode,i)=><button key={mode} id={`${tabId}-${mode}`} data-input-mode={mode} role="tab" disabled={locked} aria-disabled={locked} aria-controls={panelId} aria-selected={draft.mode===mode} tabIndex={draft.mode===mode?0:-1} onClick={()=>changeMode(mode)} onKeyDown={event=>{let next:'grid'|'equations';if(event.key==='ArrowLeft'||event.key==='ArrowRight')next=i===0?'equations':'grid';else if(event.key==='Home')next='grid';else if(event.key==='End')next='equations';else return;event.preventDefault();changeMode(next);}}>{mode==='grid'?'Matrix grid':'Equations'}</button>)}</div>
    {w.editNotice?.startsWith('Retained')&&<p role="status">{w.editNotice}</p>}
    <div id={panelId} role="tabpanel" aria-labelledby={`${tabId}-${draft.mode}`}>
    {draft.mode==='grid'?<ProblemEditor problem={w.problem} onChange={w.changeProblem} onCommit={w.commitEdit} showExamples={false} showUtilities={false} onSolve={solve} busy={w.busy} blockedByRecovery={Boolean(w.pendingRecovery||w.rawRecovery)} solveDisabled={!current} onCancel={cancel} error={w.error} validationError={activeFailure}/>:<EquationEditor source={draft.source} variables={draft.variables} problem={preview?.problem??null} pending={checked!==identity} error={activeFailure?.message??''} calculationError={w.error?.message} errorDetail={activeFailure??undefined} busy={w.busy} onCancel={cancel} onSourceChange={source=>w.changeInput({source},'equation-typing')} onVariablesChange={variables=>w.changeInput({variables,labels:variables.map(token=>{const index=draft.variables.indexOf(token);return index>=0?(draft.labels?.[index]??token):token;})})} onSolve={solve} disabled={locked} terms={preview?.terms}/>}
    </div>
    {draft.mode==='grid'&&!activeFailure&&<p className={!current?'input-validation':'visually-hidden'} role="status">{!current?'Checking exact input…':'Input ready.'}</p>}
    {activeFailure&&<div className="input-error-actions">{!isInputDiagnostic(activeFailure)&&<button className="button button-secondary" disabled={locked} onClick={retry}>Retry validation</button>}{preview&&<button className="nav-action" disabled={locked} onClick={()=>{w.changeProblem(preview.problem,{label:'Reverted input'});w.switchInput('grid',preview.problem);}}>Revert to last valid system</button>}</div>}
    {w.checkpoint?.startsWith('Calculation cancelled.')&&<p className="input-validation" role="status">{w.checkpoint}</p>}
    <div className="input-utility-row"><details className="input-example-disclosure"><summary>Load example</summary><div className="input-example-content"><ProblemExamples onChange={w.changeProblem} onCommit={w.commitEdit} disabled={locked}/><RandomSystemPanel size={w.problem.a.length} disabled={locked} onApply={(problem,recipe)=>{w.applyGenerated(problem,recipe as unknown as Record<string,unknown>);}}/></div></details>
    {methodGuide}
    <details className="input-tools-disclosure" open={copyNotice.includes('unavailable')||undefined}><summary>Input tools</summary><div className="input-tools-body"><SystemClipboard problem={w.problem} disabled={locked} onApply={problem=>{w.changeProblem(problem,{label:'Paste system'});w.commitEdit();}}/>
    <div className="input-copy-actions"><button className="nav-action" disabled={!current||!preview||locked} onClick={()=>void copy(false)}>Copy equations</button><button className="nav-action" disabled={!current||!preview||locked} onClick={()=>void copy(true)}>Copy LaTeX</button></div>
    {copyNotice&&<p role="status">{copyNotice}</p>}{copyText&&<details open={copyNotice.includes('unavailable')||undefined}><summary>Selectable copied text</summary><textarea aria-label="Copied mathematical text" readOnly value={copyText} onFocus={e=>e.currentTarget.select()}/></details>}
    <details className="editor-format-guide"><summary>Accepted number formats</summary><p>Integers, fractions, finite decimals, and scientific notation such as <code>1.2e-3</code> stay exact.</p></details>{tools}
    </div></details></div>
    <p className="input-orientation">{w.problem.a.length===w.problem.a[0].length?'For square A, the inverse method applies each operation to both A and I.':'For rectangular A, row-reduce [A | B] to find pivots, free variables, and any contradiction.'}</p>
  </div>;
}
