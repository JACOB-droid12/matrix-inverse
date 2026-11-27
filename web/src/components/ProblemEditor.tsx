import {EquationPreview} from './EquationPreview';
import {MatrixEditor} from './MatrixEditor';
import type { ApiError, Problem } from '../contracts';
import './ProblemEditor.css';

interface Props { problem: Problem; onChange: (problem: Problem, options?: { group?: string; label?: string }) => void; onCommit?: () => void; onSolve: () => void; busy: boolean; blockedByRecovery?:boolean; solveDisabled?:boolean; showExamples?:boolean; showUtilities?:boolean; onCancel: () => void; error: ApiError | null; validationError?:ApiError|null; }
const examples = [
  { name: 'A simple pair', problem: { a: [['2', '1'], ['1', '3']], b: ['5', '7'], labels: ['x', 'y'] } },
  { name: 'A row swap', problem: { a: [['0', '2'], ['1', '1']], b: ['4', '3'], labels: ['x', 'y'] } },
  { name: 'A fractional answer', problem: { a: [['2', '1'], ['1', '2']], b: ['1', '0'], labels: ['x', 'y'] } },
];

export function ProblemExamples({onChange,onCommit,disabled=false,onApplied}:{onChange:Props['onChange'];onCommit?:()=>void;disabled?:boolean;onApplied?:()=>void}) {
  return <div className="examples-row" aria-label="Load an example">{examples.map(item=><button type="button" key={item.name} disabled={disabled} className="text-button" onClick={()=>{const selected=item.problem;onChange({a:selected.a.map(row=>[...row]),b:[...selected.b],labels:[...selected.labels]},{label:`Load ${item.name}`});onCommit?.();onApplied?.();}}>{item.name}</button>)}</div>;
}

export function ProblemEditor({problem,onChange,onCommit,onSolve,busy,blockedByRecovery=false,solveDisabled=false,showExamples=true,onCancel,error,validationError=null}:Props){return <><MatrixEditor problem={problem} onChange={onChange} onCommit={onCommit??(()=>{})} onSolve={onSolve} busy={busy} locked={busy||blockedByRecovery} solveDisabled={solveDisabled} onCancel={onCancel} error={validationError??error} task="system"/><EquationPreview problem={problem}/>{showExamples&&<details><summary>Load example</summary><ProblemExamples onChange={onChange} onCommit={onCommit} disabled={busy||blockedByRecovery}/></details>}</>;}