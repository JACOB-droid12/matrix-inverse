import type { Problem } from '../contracts';
import { SystemPreview } from './SystemPreview';
import './EquationPreview.css';

const numericShape = /^[+−-]?(?:(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+−-]?\d+)?|\d+\s*\/\s*[+−-]?\d+)$/;
const zeroShape = /^[+−-]?(?:0+(?:\.0*)?|\.0+)(?:[eE][+−-]?\d+)?$/;

function scalar(raw: string, label?: string): { text: string; sign: -1 | 0 | 1 } {
  const value = raw.trim();
  if (!value) return { text: label ? `[blank]·${label}` : '[blank]', sign: 1 };
  if (!numericShape.test(value)) return { text: label ? `[invalid: ${raw}]·${label}` : `[invalid: ${raw}]`, sign: 1 };
  const negative = /^[−-]/.test(value);
  const unsigned = value.replace(/^[+−-]/, '').trim();
  if (zeroShape.test(unsigned)) return { text: label ? `0·${label}` : '0', sign: 0 };
  const unit = /^1(?:\.0+)?$/.test(unsigned);
  const magnitude = unit && label ? label : `${label && unsigned.includes('/') ? `(${unsigned})` : unsigned}${label ? `·${label}` : ''}`;
  return { text: negative ? `−${magnitude}` : magnitude, sign: negative ? -1 : 1 };
}

export function equationRows(problem: Problem): string[] {
  return problem.a.map((row, r) => {
    const terms = row.map((value, c) => scalar(value, problem.labels[c] ?? `x${c + 1}`));
    let lhs = '';
    terms.forEach((term, i) => {
      if (i === 0) lhs = term.text;
      else if (term.sign === -1) lhs += ` − ${term.text.replace(/^−/, '')}`;
      else if (term.sign === 0) lhs += ` + ${term.text}`;
      else lhs += ` + ${term.text}`;
    });
    return `${lhs} = ${scalar(problem.b[r] ?? '', undefined).text}`;
  });
}

export function EquationPreview({ problem }: { problem: Problem }) {
  if(problem.a.length>6)return <details className="equation-preview"><summary>Read equation preview ({problem.a.length} equations)</summary><SystemPreview problem={problem} kind="equations"/></details>;
  return <div className="equation-preview">
    <p className="equation-preview-title">Equation preview</p>
    <SystemPreview problem={problem} kind="equations" onSelectCell={(row,column)=>document.getElementById(`entry-a-${row}-${column}`)?.focus()}/>
  </div>;
}
