import { useEffect, useMemo, useRef, useState } from 'react';
import { api, RequestError } from '../api';
import type { InverseResult, OperationSummary, SummaryPage } from '../contracts';
import './OperationHistory.css';

const PAGE_SIZE = 100;
function phaseFor(index: number, boundaries: InverseResult['boundaries']): string {
  const completed = boundaries.filter(boundary => boundary.index <= index).at(-1)?.phase;
  if (completed === 'rref') return 'Reduced row echelon work';
  if (completed === 'ref') return 'Echelon work';
  if (completed === 'verified') return 'Verification';
  if (completed === 'singular') return 'Singular result';
  return 'Row reduction';
}

export function OperationHistory({ result, cursor, onSeek }: { result: InverseResult; cursor: number; onSeek: (n: number) => void }) {
  const [start, setStart] = useState(0);
  const [page, setPage] = useState<SummaryPage | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const requestId = useRef(0);
  const alertRef = useRef<HTMLParagraphElement>(null);
  const maxStart = result.traceCount;
  const safeStart = Math.min(start, maxStart);

  useEffect(() => { setStart(0); setPage(null); setError(''); }, [result.jobId]);
  useEffect(()=>{setStart(cursor>0?Math.floor((Math.min(cursor,result.traceCount)-1)/PAGE_SIZE)*PAGE_SIZE:0);},[cursor,result.jobId,result.traceCount]);
  useEffect(() => {
    const controller = new AbortController();
    const id = ++requestId.current;
    setLoading(true); setError('');
    api.summaries(result.jobId, safeStart, controller.signal).then(data => {
      if (id === requestId.current) setPage(data);
    }).catch(cause => {
      if (controller.signal.aborted || id !== requestId.current) return;
      setError(cause instanceof RequestError ? cause.detail.message : 'Operation history could not be loaded.');
      requestAnimationFrame(() => alertRef.current?.focus());
    }).finally(() => { if (id === requestId.current) setLoading(false); });
    return () => { controller.abort(); };
  }, [result.jobId, safeStart, reloadKey]);

  const grouped = useMemo(() => {
    if (!page) return [] as [string, OperationSummary[]][];
    const groups = new Map<string, OperationSummary[]>();
    page.operations.forEach(operation => {
      const label = phaseFor(operation.index, result.boundaries);
      groups.set(label, [...(groups.get(label) ?? []), operation]);
    });
    return [...groups.entries()];
  }, [page, result.boundaries]);
  const previous = () => setStart(Math.max(0, safeStart - PAGE_SIZE));
  const next = () => setStart(Math.min(maxStart, safeStart + PAGE_SIZE));

  return <section className="operation-history" aria-labelledby="operation-history-heading">
    <div className="operation-history-heading-row"><div><h2 id="operation-history-heading">Operation history</h2><p>{result.traceCount} recorded row operations</p></div><div className="operation-history-pages"><button type="button" className="history-page-button" onClick={previous} disabled={loading || safeStart === 0}>Previous</button><span>Rows {result.traceCount ? safeStart + 1 : 0}–{Math.min(safeStart + PAGE_SIZE, result.traceCount)}</span><button type="button" className="history-page-button" onClick={next} disabled={loading || safeStart + PAGE_SIZE >= result.traceCount}>Next</button></div></div>
    {error && <p ref={alertRef} className="history-error" role="alert" tabIndex={-1}>{error} <button type="button" className="history-retry" onClick={() => setReloadKey(value => value + 1)}>Try again</button></p>}
    {result.boundaries.length > 0 && <div className="history-checkpoints" aria-label="Reduction checkpoints">{result.boundaries.filter(point => point.phase === 'ref' || point.phase === 'rref').map(point => <button key={`${point.phase}-${point.index}`} type="button" className={`history-checkpoint${cursor === point.index ? ' is-current' : ''}`} onClick={() => onSeek(point.index)}>{point.phase === 'ref' ? 'Jump to REF' : 'Jump to RREF'} <span>step {point.index}</span></button>)}</div>}
    {loading && <p className="history-loading" role="status">Loading operation summaries…</p>}
    {!loading && page && (page.operations.length ? <div className="history-groups">{grouped.map(([group, operations]) => <section key={group} className="history-phase"><h3>{group}</h3><ol start={operations[0]?.index}>{operations.map(operation => <li key={operation.id}><button type="button" className={`history-operation${cursor === operation.index ? ' is-current' : ''}`} aria-current={cursor === operation.index ? 'step' : undefined} onClick={() => onSeek(operation.index)}><span className="history-operation-number">{operation.index}</span><span>{operation.description}</span></button></li>)}</ol></section>)}</div> : <p className="history-empty">No row operations were needed for this result.</p>)}
  </section>;
}
