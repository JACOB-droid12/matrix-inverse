import type { Operation } from '../contracts';
import { MathValue } from './MathText';
import './RowWorking.css';

function Row({ title, values, emphasis = '' }: { title: string; values: string[] | undefined; emphasis?: string }) {
  if (!values) return null;
  return <div className={`row-working-line ${emphasis}`}><strong>{title}</strong><span className="row-working-values" dir="ltr"><span aria-hidden="true">[</span>{values.map((value, index) => <span className="row-working-value" key={index}><MathValue value={value} /></span>)}<span aria-hidden="true">]</span></span></div>;
}

export function RowWorking({ operation }: { operation: Operation | null }) {
  if (!operation) return null;
  const target = operation.target;
  const source = operation.source;
  const action = operation.kind === 'swap' && source !== null
    ? <>Exchange rows {target + 1} and {source + 1}.</>
    : operation.kind === 'scale'
      ? <>Scale row {target + 1} by the exact factor <MathValue value={operation.factor ?? '—'} />.</>
      : <>Replace row {target + 1} with row {target + 1} plus <MathValue value={operation.factor ?? '—'} /> times row {source === null ? '—' : source + 1}.</>;
  return <section className="row-working" aria-labelledby="row-working-heading">
    <h3 id="row-working-heading">Recorded row working</h3>
    <p>{action} Values are the exact rows recorded by the solver.</p>
    <div className="row-working-steps">
      <Row title={`Before R${target + 1}`} values={operation.before[target]} emphasis="is-before" />
      {source !== null && source !== undefined && <Row title={`Source R${source + 1}`} values={operation.before[source]} emphasis="is-source" />}
      <span className="row-working-arrow" aria-hidden="true">↓</span>
      <Row title={`After R${target + 1}`} values={operation.after[target]} emphasis="is-after" />
      {operation.kind === 'swap' && source !== null && <Row title={`After R${source + 1}`} values={operation.after[source]} emphasis="is-after" />}
    </div>
  </section>;
}
