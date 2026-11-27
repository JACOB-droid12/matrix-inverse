import { useEffect, useRef, useState } from 'react';
import { api, RequestError } from '../api';
import type { Classification, Matrix, Operation, SubstitutionDerivation } from '../contracts';
import './ClassificationWorking.css';

function AugmentedMatrix({ matrix, label, labels=[] }: { matrix: Matrix | undefined; label: string; labels?:string[] }) {
  if (!matrix) return null;
  const split = matrix.length ? Math.max(0, matrix[0].length - 1) : 0;
  return <figure className="classification-augmented">
    <figcaption>{label} — augmented coefficient matrix [A | B]</figcaption>
    <div className="matrix-scroll" role="region" tabIndex={0} aria-label={`${label}, augmented coefficient matrix A and right-hand side B; scroll horizontally to read all values`}>
      <table className="matrix-table" dir="ltr"><caption className="visually-hidden">Exact recorded augmented matrix [A | B]</caption><thead><tr><th aria-hidden="true"></th>{Array.from({length:split+1},(_,column)=><th scope="col" key={column}>{column===split?'B':labels[column]||`C${column+1}`}</th>)}</tr></thead><tbody>{matrix.map((row, r) => <tr key={r}><th scope="row">R{r + 1}</th>{row.map((value, c) => <td key={c} className={c === split ? 'matrix-divider' : undefined}>{value}</td>)}</tr>)}</tbody></table>
    </div>
  </figure>;
}

export function ClassificationWorking({ classification }: { classification: Classification }) {
  const jobId = classification.jobId;
  const traceCount = Math.max(0, classification.traceCount ?? 0);
  const labels = (classification as Classification & { labels?: string[] }).labels ?? [];
  const [cursor, setCursor] = useState(0);
  const [operation, setOperation] = useState<Operation | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  const requestId = useRef(0);
  const alertRef = useRef<HTMLParagraphElement>(null);
  const currentCursor = Math.min(cursor, traceCount);
  const currentCursorRef = useRef(currentCursor);
  currentCursorRef.current = currentCursor;

  useEffect(() => { setCursor(0); setOperation(null); setError(''); }, [jobId, traceCount]);
  useEffect(() => {
    if (!jobId || currentCursor === 0 || currentCursor > traceCount) { setOperation(null); setLoading(false); return; }
    const controller = new AbortController();
    const id = ++requestId.current;
    const wanted = currentCursor;
    setLoading(true); setError(''); setOperation(null);
    api.classificationTrace(jobId, wanted - 1, controller.signal).then(page => {
      if (id === requestId.current && wanted === currentCursorRef.current && page.operations[0]) setOperation(page.operations[0]);
    }).catch(cause => {
      if (controller.signal.aborted || id !== requestId.current) return;
      setError(cause instanceof RequestError ? cause.detail.message : 'The classification step could not be loaded.');
      requestAnimationFrame(() => alertRef.current?.focus());
    }).finally(() => { if (id === requestId.current) setLoading(false); });
    return () => controller.abort();
  }, [jobId, currentCursor, traceCount, reload]);

  const matrix = currentCursor === 0 && traceCount > 0 ? classification.initial : currentCursor === traceCount ? classification.final : operation?.after;
  const stepTitle = currentCursor === 0 && traceCount > 0 ? 'Starting system' : currentCursor === traceCount ? 'Terminal row echelon system' : operation?.description ?? `Classification step ${currentCursor}`;
  const jump = (next: number) => { setCursor(Math.max(0, Math.min(traceCount, next))); setOperation(null); };
  const labelFor = (column: number) => labels[column] || `x${column + 1}`;

  return <section className="classification-working" aria-labelledby="classification-working-heading">
    <h3 id="classification-working-heading">How the original system reduces</h3>
    <p className="classification-working-intro">This is the recorded Gaussian derivation of the original augmented system <strong>[A | B]</strong>. It is separate from the inverse calculation.</p>
    <div className="classification-kind-note">{classification.kind === 'infinite' ? 'Matching ranks leave free variables.' : classification.kind === 'no_solution' ? 'The terminal augmented system contains a contradiction.' : 'The classification reports a unique solution.'} Rank(A) = {classification.coefficientRank}; rank([A | B]) = {classification.augmentedRank}.</div>
    {classification.contradiction && <p className="classification-contradiction"><strong>Contradiction:</strong> <code>{classification.contradiction}</code></p>}
    <div className="classification-working-controls">
      <div className="classification-step-buttons"><button type="button" className="classification-step-button" onClick={() => jump(currentCursor - 1)} disabled={!jobId || currentCursor <= 0 || loading}>Previous step</button><span>Step {currentCursor} of {traceCount}</span><button type="button" className="classification-step-button" onClick={() => jump(currentCursor + 1)} disabled={!jobId || currentCursor >= traceCount || loading}>Next step</button></div>
      <input type="range" aria-label="Choose classification derivation step" min="0" max={traceCount} value={currentCursor} disabled={!jobId || traceCount === 0 || loading} onChange={event => jump(Number(event.target.value))} />
      {loading && <p role="status" className="classification-trace-loading">Loading recorded step…</p>}
      {error && <p ref={alertRef} tabIndex={-1} className="classification-trace-error" role="alert">{error} <button type="button" className="classification-retry" onClick={() => setReload(value => value + 1)}>Try again</button></p>}
    </div>
    <AugmentedMatrix matrix={matrix} label={stepTitle} labels={labels}/>
    {operation && <div className="classification-operation-caption"><strong>Step {operation.index}:</strong> {operation.description}<p>{operation.explanation}</p></div>}
    {(currentCursor === traceCount || !jobId) && <div className="classification-terminal-evidence">
      <h4>Terminal pivot and variable evidence</h4>
      <p>Recorded coefficient pivot columns: {classification.pivotColumns?.length ? classification.pivotColumns.map(column => `C${column + 1} (${labelFor(column)})`).join(', ') : 'none'}.</p>
      <p>Free variables: {classification.freeColumns.length ? classification.freeColumns.map(labelFor).join(', ') : 'none'}.</p>
      {classification.kind === 'infinite' && classification.particular && <p>Setting every free variable to zero gives one particular solution. The {classification.basis.length} direction vector{classification.basis.length === 1 ? '' : 's'} describe how the unknowns change when a free variable changes.</p>}
      {classification.derivation?.particular&&<SubstitutionWorking trace={classification.derivation.particular} title="Derive the particular solution" labelFor={labelFor}/>}
      {classification.derivation?.basis.map((trace,i)=><SubstitutionWorking key={i} trace={trace} title={`Derive direction ${i+1}`} labelFor={labelFor}/>)}
    </div>}
    {!jobId && <p className="classification-trace-note">The trace is unavailable for this saved classification. The exact terminal evidence remains visible above.</p>}
  </section>;
}

function SubstitutionWorking({trace,title,labelFor}:{trace:SubstitutionDerivation;title:string;labelFor:(column:number)=>string}) {
  return <details className="classification-substitution"><summary>{title}</summary><p>Set the free variables: {trace.freeAssignments.map(a=>`${labelFor(a.column)} = ${a.value}`).join('; ')||'none'}.</p><ol>{trace.steps.map((step,i)=><li key={i}><strong>{labelFor(step.variableIndex)}</strong><p>Known products: {step.knownTerms.map(term=>`(${term.coefficient})(${term.value}) = ${term.product}`).join('; ')||'none'}. Subtract these products from {step.constant} to get {step.remainingNumerator}.</p><code>({step.remainingNumerator}) / ({step.pivot}) = {step.answer}</code></li>)}</ol><p>The exact recorded substitutions determine this vector; combining the particular solution with the direction vectors gives the complete family above.</p></details>;
}
