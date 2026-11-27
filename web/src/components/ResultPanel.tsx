import { useEffect, useRef } from 'react';
import type { ReactNode } from 'react';
import type { Classification, Display, InverseResult, Matrix } from '../contracts';
import './Results.css';
import { solutionFamily } from '../solutionFamily';
import { MathValue } from './MathText';
import { CopyInverse } from './InverseWorkspace';
import { SystemPreview } from './SystemPreview';
import { ProductInspection } from './ProductInspection';

interface Props { result: InverseResult; classification: Classification | null; onClassify: () => void; classifying: boolean; classificationError?: string | null; display?: Display; actions?: ReactNode; exactInverse?: Matrix; }

export function ReadOnlyMatrix({ matrix, title, rowLabels, emphasis = false }: { matrix: Matrix; title: string; rowLabels?: string[]; emphasis?: boolean }) {
  const columns = Math.max(0, ...matrix.map(row => row.length));
  return <figure className={`proof-matrix${emphasis ? ' proof-matrix-emphasis' : ''}`}>
    <figcaption>{title}</figcaption>
    <div className="matrix-scroll" role="region" tabIndex={0} aria-label={`${title}; scroll horizontally to read the full values and columns`}>
      <table className="matrix-table" dir="ltr"><caption className="visually-hidden">{title}, with row and column indices</caption>
        <thead><tr><th aria-hidden="true"></th>{Array.from({ length: columns }, (_, c) => <th scope="col" key={c}>C{c + 1}</th>)}</tr></thead>
        <tbody>{matrix.map((row,r) => <tr key={r}><th scope="row">{rowLabels?.[r] || `R${r + 1}`}</th>{row.map((v,c) => <td key={c}>{emphasis&&<span className="solution-equals" aria-hidden="true">=</span>}<MathValue value={v} /></td>)}</tr>)}</tbody>
      </table>
    </div>
  </figure>;
}

function vectorMatrix(vector: string[]) { return vector.map(value => [value]); }

function ExactProductLine({ label, left, right, relation, result }: { label: string; left: string[]; right: string[]; relation: string; result: string }) {
  return <li className="exact-product-line"><span className="substitution-label">{label}</span><span className="exact-product-expression">{left.map((value, index) => <span className="exact-product-term" key={index}>{index > 0 && <span aria-hidden="true"> + </span>}<span>(</span><MathValue value={value} /><span>)(</span><MathValue value={right[index] ?? ''} /><span>)</span></span>)}<span className="exact-product-relation">{relation}</span><MathValue value={result} /></span></li>;
}

export function ResultPanel({ result, classification, onClassify, classifying, classificationError, display = 'fraction', actions, exactInverse }: Props) {
  const classificationHeading=useRef<HTMLHeadingElement>(null);
  useEffect(()=>{if(classification)classificationHeading.current?.focus({preventScroll:true});},[classification]);
  const hasProduct = Boolean(result.product && result.product.length === result.size);
  const verified = result.status === 'invertible' && Boolean(result.solution && result.product && result.product.length === result.size && result.boundaries.some(boundary => boundary.phase === 'verified'));
  const approximate = display === 'decimal';
  const relation = approximate ? '≈' : '=';
  const relationSpoken = approximate ? 'approximately equals' : 'equals';
  const family = classification?.kind === 'infinite' ? solutionFamily(classification, result.labels) : null;

  if (result.status === 'singular') return <section className="result-panel singular-result" aria-labelledby="result-title">
    <h2 id="result-title" tabIndex={-1}>This matrix has no inverse</h2>
    <p>A is singular: row reduction cannot turn it into the identity matrix. The equations AX = B may still have infinitely many solutions, or they may have no solution.</p>
    {!classification ? <p>Check the original equations to find which outcome applies.</p> : null}
    {classificationError && <p className="error-message" role="alert">The solution check could not finish. {classificationError} Your entered equations are preserved. Try the check again.</p>}
    {(!classification || classification.kind === 'unique' || classificationError) && <button className="button button-primary" type="button" onClick={onClassify} disabled={classifying}>{classifying ? 'Checking whether AX = B has solutions…' : classificationError || classification?.kind === 'unique' ? 'Try the solution check again' : 'Find whether AX = B has solutions'}</button>}
    {classification && <div className={`classification classification-${classification.kind}`}>
      {classification.kind === 'unique' ? <><h3 ref={classificationHeading} tabIndex={-1}>The solution check returned a conflicting result</h3><p>A singular matrix cannot give a unique solution. Run the check again. If the conflict remains, return to Set up and recalculate your equations.</p></> : <>
        <h3 ref={classificationHeading} tabIndex={-1}>{classification.kind === 'infinite' ? 'Infinitely many solutions' : 'No solution'}</h3>
        {classification.kind === 'no_solution' ? <>
          <p>The equations contradict one another. No values of the unknowns can satisfy every equation.</p>
          {classification.contradiction && <p className="contradiction-equation">{classification.contradiction}</p>}
          <p>Row reduction leaves zero on the left and a nonzero value on the right. These cannot be equal. Return to Set up if you want to check the entered equations.</p>
        </> : family && <>
          <p>{family.parameters.length === 1 ? 'Choose any real number for the parameter below. Each choice gives a solution to every equation.' : 'Choose any real number for each parameter below, independently. Every combination gives a solution to every equation.'}</p>
          <ul className="family-equations" aria-label="Complete solution family">{family.equations.map((equation, i) => <li key={i}><bdi dir="auto">{equation.label}</bdi><span> = {equation.expression}</span></li>)}</ul>
          <p className="free-variable-note">{classification.freeColumns.map((column, i) => <span key={column}>{i > 0 ? '; ' : ''}<bdi dir="auto">{result.labels[column]}</bdi> is a free variable: {family.parameters[i]} is its chosen value</span>)}.</p>
          <p className="approximation-note">This solution family is shown as exact fractions.</p>
        </>}
        <details className="proof-details classification-evidence"><summary>{classification.kind === 'infinite' ? 'Why there are infinitely many solutions' : 'Why the equations have no solution'}</summary>
          <p>Rank counts the independent rows. rank(A) = {classification.coefficientRank}; rank([A | B]) = {classification.augmentedRank}.</p>
          <p>{classification.kind === 'infinite' ? 'The ranks agree, so the equations are consistent. There are fewer independent equations than unknowns, leaving free variables.' : 'Adding B increases the rank. That extra independent row is a contradiction, so the equations are inconsistent.'}</p>
          {classification.particular && <><p>The particular solution is one solution obtained by setting every free variable to zero.</p><ReadOnlyMatrix matrix={vectorMatrix(classification.particular)} title="Particular solution" rowLabels={result.labels} /></>}
          {classification.basis.map((vector, i) => <div key={i}><p>Adding any multiple of this direction preserves the equations. These directions form the null-space basis.</p><ReadOnlyMatrix matrix={vectorMatrix(vector)} title={`Direction for ${family?.parameters[i] ?? `parameter ${i + 1}`}`} rowLabels={result.labels} /></div>)}
        </details>
      </>}
    </div>}
    {actions && <div className="result-actions">{actions}</div>}
    <details className="proof-details singular-reason"><summary>Why A has no inverse</summary><p>{result.failureReason || 'Reduction cannot produce a pivot in every column, so A cannot become the identity matrix.'}</p>{result.failedPivotColumn !== null && result.failedPivotColumn !== undefined && <p>No nonzero pivot was available in column {result.failedPivotColumn + 1}. A pivot is the entry used to clear the other entries in its column.</p>}</details>
  </section>;

  return <section className={`result-panel${result.size<=4?' is-small-result':''}`} aria-labelledby="result-title">
    <h2 id="result-title" tabIndex={-1}>The solution is ready</h2>
    
    <div className="result-answer-row">
    {result.size <= 4 && <section className="solution-original">
      <h3>Original equations</h3>
      <SystemPreview problem={{ a: result.a, b: result.b, labels: result.labels }} kind="equations"/>
    </section>}
    {result.solution && <div className="solution-feature">
      <ReadOnlyMatrix matrix={vectorMatrix(result.solution)} title="Solution X" rowLabels={result.labels} emphasis />
    </div>}

    <div className="result-answer-support"><h3>Verification</h3><p className="verification-summary" role="status">{verified ? 'AX = B is verified exactly.' : 'Exact verification is unavailable for this result.'}</p>{actions && <div className="result-actions">{actions}</div>}</div>
    </div>
    <details className="result-working-disclosure"><summary>Show working</summary>
    {result.inverse&&<div className="inverse-answer"><ReadOnlyMatrix matrix={result.inverse} title="Inverse A⁻¹"/><CopyInverse key={result.jobId} matrix={result.inverse} exactJobId={result.jobId} exactMatrix={exactInverse}/></div>}
    {result.inverse && result.solution && <ProductInspection result={result} />}

    <div className="result-support-grid">
      {result.inverse && result.solution && <section className="result-region result-calculation" aria-labelledby="calculation-title">
        <h3 id="calculation-title">Inverse times B</h3>
        <div className="inverse-solution-product" aria-label={`Inverse matrix multiplied by right-hand side vector ${relationSpoken} solution vector X`}>
          <ReadOnlyMatrix matrix={result.inverse} title="A⁻¹" />
          <span className="product-symbol" aria-hidden="true">×</span>
          <ReadOnlyMatrix matrix={vectorMatrix(result.b)} title="Right-hand side B" rowLabels={result.a.map((_, r) => `Equation ${r + 1}`)} />
          <span className="product-symbol" aria-hidden="true">{relation}</span>
          <span className="product-symbol product-x" aria-label="solution vector X">X</span>
        </div>

      </section>}

      <section className="result-region result-verification" aria-labelledby="verification-title">
        <h3 id="verification-title">Exact verification</h3>
        {hasProduct && result.product && <ReadOnlyMatrix matrix={vectorMatrix(result.product)} title="Product AX" rowLabels={result.a.map((_, r) => `Equation ${r + 1}`)} />}

        {approximate && <p className="approximation-note">Decimal display may be rounded. Computation and verification remain exact.</p>}
      </section>
    </div>
    <details className="all-row-working"><summary>All row calculations</summary><div className="result-support-grid">
        {result.inverse && result.solution && <section className="inverse-working"><h4>Inverse row calculations</h4><ol>{result.inverse.map((row, r) => <ExactProductLine key={r} label={result.labels[r] || `x${r + 1}`} left={row} right={result.b} relation={relation} result={result.solution![r]} />)}</ol></section>}
        {result.solution && hasProduct && result.product && <section className="substitution-details"><h4>Original equation checks</h4><ol>{result.a.map((row, r) => <li key={r} className="exact-product-line"><span className="substitution-label">Equation {r + 1}</span><span className="exact-product-expression">{row.map((coefficient, c) => <span className="exact-product-term" key={c}>{c > 0 && <span aria-hidden="true"> + </span>}<span>(</span><MathValue value={coefficient} /><span>)(</span><MathValue value={result.solution![c]} /><span>)</span></span>)}<span className="exact-product-relation">{relation}</span><MathValue value={result.product![r]} /><span className="exact-product-relation">{relation}</span><MathValue value={result.b[r]} /></span></li>)}</ol></section>}
    </div></details>
    <details className="inverse-proofs"><summary>Inverse proofs</summary><div className="result-support-grid"><section><h4>Proof: A A⁻¹ = I</h4>{result.aInverse&&<ReadOnlyMatrix matrix={result.aInverse} title="A multiplied by A⁻¹"/>}</section><section><h4>Proof: A⁻¹ A = I</h4>{result.inverseA&&<ReadOnlyMatrix matrix={result.inverseA} title="A⁻¹ multiplied by A"/>}</section></div></details>
    </details>
  </section>;
}
