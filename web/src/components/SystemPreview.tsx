import { useRef } from 'react';
import type { KeyboardEvent } from 'react';
import type { Problem } from '../contracts';
import { exactValueToTex, literalMathText, variableLabelToTex } from '../mathFormatting';
import { MathText, MathValue } from './MathText';
import './SystemPreview.css';

export interface SystemPreviewProps {
  problem: Problem;
  kind: 'equations' | 'matrix';
  stale?: boolean;
  onSelectCell?: (row: number, column: number) => void;
  selected?: { row: number; column: number } | null;
}

function labelTex(value: string): string { return variableLabelToTex(value); }

function selectableTerm(problem: Problem, row: number, column: number, selected: SystemPreviewProps['selected'], onSelectCell?: SystemPreviewProps['onSelectCell']) {
  const raw = problem.a[row]?.[column] ?? '';
  const parsed = exactValueToTex(raw);
  const label = problem.labels[column] ?? `x${column + 1}`;
  const zero = parsed === '0' || /^[-+−]?0+(?:\.0*)?$/.test(raw.trim());
  const magnitude = parsed?.replace(/^-/, '') ?? literalMathText(raw.trim() || '[blank]');
  const coefficient = magnitude === '1' && parsed !== null ? '' : magnitude;
  const tex = `${coefficient}${labelTex(label)}` || labelTex(label);
  const isSelected = selected?.row === row && selected.column === column;
  const className = `system-preview-term${isSelected ? ' is-selected' : ''}${zero ? ' is-zero' : ''}`;
  return onSelectCell
    ? <button
        type="button"
        className={className}
        aria-pressed={isSelected}
        onClick={() => onSelectCell(row, column)}
        key={column}
      ><MathText tex={tex} /><span className="visually-hidden">{`, row ${row + 1}, coefficient of ${label}, ${raw.trim() || 'blank'}`}</span></button>
    : <span className={className} key={column}><MathText tex={tex} /></span>;
}

function EquationSystem({ problem, selected, onSelectCell }: Pick<SystemPreviewProps, 'problem' | 'selected' | 'onSelectCell'>) {
  return <div className="system-equations" aria-label="Equation system preview">
    {problem.a.map((row, rowIndex) => <div className="system-equation-row" key={rowIndex}>
      <span className="system-equation-number" aria-hidden="true">{rowIndex + 1}</span>
      <span className="system-equation-expression">
        {row.map((value, column) => <span className="system-equation-piece" key={column}>
          {(() => {
            const parsed = exactValueToTex(value);
            const negative = parsed?.startsWith('-') ?? false;
            return column > 0 || negative
              ? <span className="system-equation-plus" aria-hidden={Boolean(onSelectCell)}>{negative ? '−' : '+'}</span>
              : null;
          })()}
          {selectableTerm(problem, rowIndex, column, selected, onSelectCell)}
        </span>)}
        <span className="system-equation-equals">=</span>
        <span className="system-equation-value"><MathValue value={problem.b[rowIndex] ?? ''} /></span>
      </span>
    </div>)}
  </div>;
}

function moveSelection(event: KeyboardEvent<HTMLElement>, container: HTMLElement | null, problem: Problem, selected: SystemPreviewProps['selected'], onSelectCell?: SystemPreviewProps['onSelectCell']) {
  if (!selected || !onSelectCell) return;
  const moves: Record<string, [number, number]> = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] };
  const move = moves[event.key];
  if (!move) return;
  event.preventDefault();
  const row = Math.max(0, Math.min(problem.a.length - 1, selected.row + move[0]));
  const column = Math.max(0, Math.min((problem.a[row]?.length ?? 1) - 1, selected.column + move[1]));
  onSelectCell(row, column);
  container?.querySelector<HTMLButtonElement>(`[data-preview-cell="${row}:${column}"]`)?.focus();
}

function MatrixSystem({ problem, selected, onSelectCell }: Pick<SystemPreviewProps, 'problem' | 'selected' | 'onSelectCell'>) {
  const columns = Math.max(problem.labels.length, ...problem.a.map(row => row.length), 0);
  return <div className="system-preview-scroll">
    <table className="system-preview-matrix" aria-label="Read-only coefficient grid with constants">
      <thead><tr><th scope="col">Row</th>
        {Array.from({ length: columns }, (_, column) => <th scope="col" key={column}><MathText tex={labelTex(problem.labels[column] ?? `x${column + 1}`)} /></th>)}
        <th className="system-preview-divider" scope="col">b</th>
      </tr></thead>
      <tbody>{problem.a.map((row, rowIndex) => <tr key={rowIndex}>
        <th scope="row">{rowIndex + 1}</th>
        {Array.from({ length: columns }, (_, column) => {
          const active = selected?.row === rowIndex && selected.column === column;
          const value = row[column] ?? '';
          const content = <MathValue value={value} />;
          return <td key={column}>{onSelectCell ? <button
            type="button"
            className={active ? 'is-selected' : ''}
            data-preview-cell={`${rowIndex}:${column}`}
            aria-pressed={active}
            onClick={() => onSelectCell(rowIndex, column)}
          >{content}<span className="visually-hidden">{`, row ${rowIndex + 1}, coefficient of ${problem.labels[column] ?? `x${column + 1}`}`}</span></button> : content}</td>;
        })}
        <td className="system-preview-divider"><MathValue value={problem.b[rowIndex] ?? ''} /></td>
      </tr>)}</tbody>
    </table>
  </div>;
}

export function SystemPreview({ problem, kind, stale = false, onSelectCell, selected }: SystemPreviewProps) {
  const container = useRef<HTMLElement>(null);
  const selectCell = stale ? undefined : onSelectCell;
  const hasRows = problem.a.length > 0;
  return <section ref={container} className={`system-preview${stale ? ' is-stale' : ''}`} aria-label={`${kind === 'equations' ? 'Equation' : 'Matrix'} preview`}>
    {stale && <p className="system-preview-stale" role="status">Preview is from the last valid input.</p>}
    {hasRows ? (kind === 'equations'
      ? <EquationSystem problem={problem} selected={selected} onSelectCell={selectCell} />
      : <div onKeyDown={event => moveSelection(event, container.current, problem, selected, selectCell)}><MatrixSystem problem={problem} selected={selected} onSelectCell={selectCell} /></div>)
      : <p className="system-preview-empty">Enter a system to see its preview.</p>}
  </section>;
}
