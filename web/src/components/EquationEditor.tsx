import { useEffect, useId, useMemo, useRef, useState } from 'react';
import type { ChangeEvent } from 'react';
import type { Problem } from '../contracts';
import type { InputApiErrorDetail, InputTerm } from '../inputApi';
import { equationErrorSelection,isInputDiagnostic } from '../inputValidation';
import { discoverEquationVariables } from '../inputApi';
import { variableLabelToTex } from '../mathFormatting';
import { MathText } from './MathText';
import { SystemPreview } from './SystemPreview';
import './EquationEditor.css';

export interface EquationEditorProps {
  source: string;
  variables: string[];
  problem: Problem | null;
  pending: boolean;
  error: string;
  errorDetail?: InputApiErrorDetail;
  calculationError?: string;
  busy?: boolean;
  onCancel?: () => void;
  onSourceChange: (source: string) => void;
  onVariablesChange: (tokens: string[]) => void;
  onSolve: () => void;
  disabled?: boolean;
  terms?: InputTerm[];
}

const MAX_SOURCE_LENGTH = 65_536;
const emptyProblem: Problem = { a: [], b: [], labels: [] };

export function EquationEditor({ source, variables, problem, pending, error, errorDetail,calculationError,busy=false,onCancel, onSourceChange, onVariablesChange, onSolve, disabled = false, terms = [] }: EquationEditorProps) {
  const sourceId = useId();
  const guideId = `${sourceId}-guide`;
  const errorId = `${sourceId}-error`;
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const variableRef = useRef<HTMLInputElement>(null);
  const variableDetailsRef = useRef<HTMLDetailsElement>(null);
  const variableMismatch = /variable.*(?:declared|column order)|(?:declared|column order).*variable/i.test(error);
  const [variableOrderOpen, setVariableOrderOpen] = useState(variableMismatch);
  const [lineScroll, setLineScroll] = useState(0);
  const [sourceLineHeight,setSourceLineHeight] = useState(24.8);
  const [variableDraft, setVariableDraft] = useState(variables.join(', '));
  const [variableError, setVariableError] = useState('');
  const [variableNotice, setVariableNotice] = useState('');
  const [reviewingVariables, setReviewingVariables] = useState(false);
  const discoveryRequest = useRef<AbortController | null>(null);
  const [selectedCell, setSelectedCell] = useState<{ row: number; column: number } | null>(null);
  const lines = useMemo(() => Math.max(1, source.split('\n').length), [source]);
  const stale = Boolean(problem && (pending || error));
  const labelMappings = problem
    ? variables.flatMap((token, index) => {
        const label = problem.labels[index] ?? token;
        return label === token ? [] : [{ token, label }];
      })
    : [];
  const firstVisibleLine=Math.min(lines-1,Math.max(0,Math.floor(lineScroll/sourceLineHeight)-3));
  const lineNumbers = useMemo(() => Array.from({ length: Math.min(120,lines-firstVisibleLine) }, (_, index) => firstVisibleLine + index + 1), [lines,firstVisibleLine]);

  useEffect(()=>{const textarea=textareaRef.current;if(textarea){setSourceLineHeight(Number.parseFloat(getComputedStyle(textarea).lineHeight)||24.8);}},[source]);

  useEffect(() => { setVariableDraft(variables.join(', ')); }, [variables]);
  useEffect(() => { setSelectedCell(null); }, [problem]);
  useEffect(() => { if (variableMismatch) setVariableOrderOpen(true); }, [variableMismatch, error]);
  useEffect(() => {
    discoveryRequest.current?.abort();
    setReviewingVariables(false);
    setVariableNotice('');
    return () => discoveryRequest.current?.abort();
  }, [source, variables]);

  const applyVariables = () => {
    const tokens = variableDraft.split(/[\s,]+/).map(token => token.trim()).filter(Boolean);
    if (tokens.length < 1 || tokens.length > 20) {
      setVariableError('Enter 1 to 20 variables in the order you want their matrix columns.');
      return;
    }
    if (tokens.some(token => !/^(?:x|y|z|x(?:[1-9]|1\d|20))$/.test(token)) || new Set(tokens).size !== tokens.length) {
      setVariableError('Use each variable once: x, y, z, or x1 through x20. Separate variables with commas or spaces.');
      return;
    }
    setVariableError('');
    setVariableNotice('');
    onVariablesChange(tokens);
  };

  const updateFromEquations = async () => {
    discoveryRequest.current?.abort();
    const request = new AbortController();
    discoveryRequest.current = request;
    setReviewingVariables(true);
    setVariableError('');
    setVariableNotice('');
    try {
      const proposed = await discoverEquationVariables(source, variables, request.signal);
      if (request.signal.aborted) return;
      if (!proposed.length) {
        setVariableError('No supported variables were found. Enter x, y, z, or x1 through x20 first.');
        variableRef.current?.focus();
        return;
      }
      setVariableDraft(proposed.join(', '));
      setVariableNotice(`Suggested column order: ${proposed.join(', ')}. Check the order, then choose Apply variable order. Your equation text stays unchanged.`);
      variableRef.current?.focus();
    } catch (failure) {
      if (!request.signal.aborted) setVariableError(failure instanceof Error ? failure.message : 'Could not review variables. Enter the column order manually or try again.');
    } finally {
      if (!request.signal.aborted) setReviewingVariables(false);
    }
  };

  const selectCell = (row: number, column: number) => {
    setSelectedCell({ row, column });
    const term = terms.find(item => item.row === row && item.column === column);
    if (!term || !textareaRef.current) return;
    const textarea = textareaRef.current;
    textarea.focus();
    textarea.setSelectionRange(Math.min(term.start, source.length), Math.min(term.end, source.length));
    const lineStart = source.lastIndexOf('\n', Math.max(0, term.start - 1)) + 1;
    const precedingLines = source.slice(0, lineStart).split('\n').length - 1;
    const lineHeight = Number.parseFloat(getComputedStyle(textarea).lineHeight) || 25;
    textarea.scrollTop = precedingLines * lineHeight;
    setLineScroll(textarea.scrollTop);
  };

  const onSourceInput = (event: ChangeEvent<HTMLTextAreaElement>) => {
    if (event.currentTarget.value.length > MAX_SOURCE_LENGTH) return;
    setSelectedCell(null);
    onSourceChange(event.currentTarget.value);
  };

  return <section className="equation-editor" aria-label="Equation input">
    <div className="equation-editor-entry">
      <div className="equation-editor-heading">
        <h2>Enter equations</h2>
        {source.length >= MAX_SOURCE_LENGTH * .9 && <span className="equation-editor-count">{(MAX_SOURCE_LENGTH - source.length).toLocaleString()} characters remaining</span>}
      </div>
      <label className="equation-editor-source-label" htmlFor={sourceId}>One linear equation per line</label>
      <p className="equation-current-columns">Variable columns: <strong>{variables.join(', ')}</strong></p>
      <div className="equation-editor-source">
        <div className="equation-editor-gutter" aria-hidden="true">
          <div style={{ transform: `translateY(${firstVisibleLine*sourceLineHeight-lineScroll}px)` }}>{lineNumbers.map(line => <span key={line}>{line}</span>)}</div>
        </div>
        <textarea
          id={sourceId}
          ref={textareaRef}
          value={source}
          disabled={disabled}
          maxLength={MAX_SOURCE_LENGTH}
          aria-describedby={`${guideId}${error ? ` ${errorId}` : ''}`}
          aria-invalid={(Boolean(error)&&(!errorDetail||isInputDiagnostic(errorDetail))) || undefined}
          autoCapitalize="off"
          autoComplete="off"
          autoCorrect="off"
          spellCheck={false}
          wrap="off"
          onChange={onSourceInput}
          onScroll={event => {setSourceLineHeight(Number.parseFloat(getComputedStyle(event.currentTarget).lineHeight)||24.8);setLineScroll(event.currentTarget.scrollTop);}}
          onKeyDown={event => {
            if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && !disabled && !pending && !error) {
              event.preventDefault();
              onSolve();
            }
          }}
        />
      </div>
      <p id={guideId} className="equation-editor-guide">Examples: <code>2{variables[0] ?? 'x1'} + {variables[1] ?? variables[0] ?? 'x2'} = 5</code> and <code>{variables[0] ?? 'x1'} + 3{variables[1] ?? variables[0] ?? 'x2'} = 7</code>. Fractions and decimals stay exact.</p>
      <p className="equation-editor-shortcut">Ctrl / ⌘ + Enter solves the system when your equations are ready.</p>
      {error && <p id={errorId} className="equation-editor-error" role="alert">{errorDetail?.line&&isInputDiagnostic(errorDetail)?`Line ${errorDetail.line}: `:''}{error}</p>}
      {calculationError&&<p className="equation-editor-error" role="alert">{calculationError} Your equation text is unchanged. Correct any reported input issue, then choose Solve the system to try again.</p>}
      {errorDetail&&isInputDiagnostic(errorDetail)&&<button type="button" className="equation-editor-link" disabled={disabled} onClick={()=>{const textarea=textareaRef.current;if(!textarea)return;const [start,end]=equationErrorSelection(source,errorDetail);textarea.focus();textarea.setSelectionRange(start,end);const lineHeight=Number.parseFloat(getComputedStyle(textarea).lineHeight)||25;textarea.scrollTop=(Math.max(1,errorDetail.line??1)-1)*lineHeight;setLineScroll(textarea.scrollTop);}}>Go to error{errorDetail.line?` on line ${errorDetail.line}`:''}</button>}
      {variableMismatch&&<button type="button" className="equation-editor-link" disabled={disabled} onClick={()=>{setVariableOrderOpen(true);if(variableDetailsRef.current)variableDetailsRef.current.open=true;variableRef.current?.focus();}}>Review variable order</button>}

      <details className="equation-variable-order" ref={variableDetailsRef} open={variableOrderOpen} onToggle={event=>setVariableOrderOpen(event.currentTarget.open)}>
        <summary>Variable order</summary>
        <div className="equation-editor-heading">
          <label htmlFor={`${sourceId}-variables`}>Variables in column order</label>
          <button type="button" className="equation-editor-link" disabled={disabled || reviewingVariables} onClick={updateFromEquations}>{reviewingVariables ? 'Reading variables…' : 'Review variables from equations'}</button>
        </div>
        <div className="equation-variable-controls">
          <input
            id={`${sourceId}-variables`}
            ref={variableRef}
            type="text"
            value={variableDraft}
            disabled={disabled}
            aria-describedby={variableError ? `${sourceId}-variable-error` : variableNotice ? `${sourceId}-variable-notice` : undefined}
            aria-invalid={Boolean(variableError) || undefined}
            onChange={event => { discoveryRequest.current?.abort(); setReviewingVariables(false); setVariableDraft(event.currentTarget.value); setVariableError(''); setVariableNotice(''); }}
            onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); applyVariables(); } }}
          />
          <button type="button" className="button button-secondary" disabled={disabled} onClick={applyVariables}>Apply variable order</button>
        </div>
        {variableError && <p className="equation-editor-variable-note" id={`${sourceId}-variable-error`} role="status">{variableError}</p>}
        {variableNotice && <p className="equation-editor-variable-review" id={`${sourceId}-variable-notice`} role="status">{variableNotice}</p>}
        <p className="equation-editor-help">Columns currently use {variables.join(', ')}. If an equation names another variable, review variables from equations and apply the proposed order. Declared variables absent from your equations stay as zero columns.</p>
      </details>

      <details className="equation-syntax-help">
        <summary>Equation syntax</summary>
        <p>Use one equality per line. Supported terms include <code>2x</code>, <code>2*x</code>, <code>1/2 y</code>, finite decimals, and scientific notation. Parentheses may surround a numeric coefficient, as in <code>(1/2)x</code>.</p>
        <p>Variable products, powers, functions, inequalities, and general parenthesized algebra are not supported.</p>
      </details>
    </div>

    <div className="equation-editor-preview">
      <div className="equation-editor-heading">
        <h3>Coefficient preview</h3>
        {problem && <span>{problem.a.length} equations · {problem.labels.length} variables</span>}
      </div>
      <SystemPreview
        problem={problem ?? emptyProblem}
        kind="matrix"
        stale={stale}
        selected={selectedCell}
        onSelectCell={selectCell}
      />
        {!stale && labelMappings.length > 0 && <p className="equation-editor-label-mapping" role="note">Column label mapping: {labelMappings.map(({ token, label }, index) => <span className="equation-editor-label-pair" key={`${token}-${index}`}><code>{token}</code> → <MathText tex={variableLabelToTex(label)} /></span>)}</p>}
      {busy&&onCancel?<button type="button" className="button button-secondary equation-editor-solve" onClick={onCancel}>Cancel calculation</button>:<button type="button" className="button button-primary equation-editor-solve" disabled={disabled || pending || Boolean(error) || !problem} onClick={onSolve}>
        {pending ? 'Checking equations…' : 'Solve the system'} <span aria-hidden="true">→</span>
      </button>}
    </div>
  </section>;
}
