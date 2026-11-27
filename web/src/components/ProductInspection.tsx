import { useEffect, useId, useRef, useState } from 'react';
import type { InverseResult } from '../contracts';
import { MathValue } from './MathText';
import './ProductInspection.css';

type InspectionKind = 'solution' | 'equation';
interface InspectionRequest { kind: InspectionKind; index: number; }
interface InspectionTerm { left: string; right: string; product: string; }
interface InspectionResult {
  kind: InspectionKind;
  index: number;
  terms: InspectionTerm[];
  sum: string;
  expected: string;
  verified: boolean;
  label: string;
}

async function inspect(jobId: string, request: InspectionRequest, signal: AbortSignal): Promise<InspectionResult> {
  const query = new URLSearchParams({ kind: request.kind, index: String(request.index) });
  const response = await fetch('/api/inverse/jobs/' + encodeURIComponent(jobId) + '/inspect?' + query, { signal, cache: 'no-store' });
  const payload = await response.json().catch(() => null) as { error?: { message?: string } } | InspectionResult | null;
  if (!response.ok) throw new Error((payload as { error?: { message?: string } } | null)?.error?.message ?? 'Inspection could not load (' + response.status + ').');
  return payload as InspectionResult;
}

export function ProductInspection({ result }: { result: InverseResult }) {
  const id = useId();
  const requestRef = useRef(0);
  const [selected, setSelected] = useState<InspectionRequest | null>(null);
  const [inspection, setInspection] = useState<InspectionResult | null>(null);
  const [inspectionJobId, setInspectionJobId] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!selected) {
      setPending(false);
      setInspection(null);
      setError('');
      return;
    }
    const controller = new AbortController();
    const requestId = ++requestRef.current;
    setPending(true);
    setError('');
    void inspect(result.jobId, selected, controller.signal)
      .then(data => { if (!controller.signal.aborted && requestId === requestRef.current) { setInspection(data); setInspectionJobId(result.jobId); } })
      .catch(cause => { if (!controller.signal.aborted && requestId === requestRef.current) setError(cause instanceof Error ? cause.message : 'Inspection could not load.'); })
      .finally(() => { if (!controller.signal.aborted && requestId === requestRef.current) setPending(false); });
    return () => { controller.abort(); requestRef.current++; };
  }, [result.jobId, selected?.kind, selected?.index]);

  const matching = Boolean(selected && inspection && inspectionJobId === result.jobId && inspection.kind === selected.kind && inspection.index === selected.index);
  const stale = Boolean(inspection && !matching);
  const choose = (kind: InspectionKind, index: number) => setSelected(current => current?.kind === kind && current.index === index ? null : { kind, index });

  return <section className="product-inspection" aria-labelledby={id + '-heading'}>
    <div className="product-inspection-heading"><h3 id={id + '-heading'}>Inspect exact products</h3><p>Open one row to see each factor, product, and exact sum.</p></div>
    <div className="product-inspection-groups">
      {result.solution && <div className="product-inspection-group" role="group" aria-label="Inspect inverse times B by solution row">
        <span>For X = A⁻¹B</span>
        {result.solution.map((_, index) => <button type="button" key={index} aria-pressed={selected?.kind === 'solution' && selected.index === index} onClick={() => choose('solution', index)}>{result.labels[index] || 'x' + (index + 1)}</button>)}
      </div>}
      <div className="product-inspection-group" role="group" aria-label="Inspect the original equation check by equation row">
        <span>Check AX = B</span>
        {result.a.map((_, index) => <button type="button" key={index} aria-pressed={selected?.kind === 'equation' && selected.index === index} onClick={() => choose('equation', index)}>Equation {index + 1}</button>)}
      </div>
    </div>
    {selected && <div className={'product-inspection-detail' + (stale ? ' is-stale' : '')} aria-live="polite">
      <div className="product-inspection-detail-heading"><h4>{matching ? inspection!.label : selected.kind === 'solution' ? 'Solution row ' + (selected.index + 1) : 'Equation ' + (selected.index + 1)}</h4><button type="button" onClick={() => setSelected(null)}>Close</button></div>
      {pending && <p className="product-inspection-status" role="status">Loading exact products…</p>}
      {stale && <p className="product-inspection-status is-stale" role="status">The displayed row belongs to the previous selection. Updating it now.</p>}
      {error && <p className="product-inspection-error" role="alert">{error}</p>}
      {matching && inspection && <>
        <div className="product-inspection-scroll">
          <table><thead><tr><th scope="col">Left factor</th><th scope="col" aria-label="multiplied by">×</th><th scope="col">Right factor</th><th scope="col">Product</th></tr></thead>
            <tbody>{inspection.terms.map((term, index) => <tr key={index}><td><MathValue value={term.left} /></td><td aria-hidden="true">×</td><td><MathValue value={term.right} /></td><td><MathValue value={term.product} /></td></tr>)}</tbody>
          </table>
        </div>
        <p className="product-inspection-sum"><span>Exact sum</span><MathValue value={inspection.sum} /><span aria-hidden="true">=</span><span className="product-inspection-expected"><span>Expected</span><MathValue value={inspection.expected} /></span></p>
        <p className={'product-inspection-verdict ' + (inspection.verified ? 'is-verified' : 'is-mismatch')} role="status">{inspection.verified ? 'The exact products match.' : 'The exact products do not match.'}</p>
      </>}
    </div>}
  </section>;
}
