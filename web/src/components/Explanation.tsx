import type { InverseResult, Operation } from '../contracts';
import './Reduction.css';

interface Props { operation: Operation | null; cursor: number; result: InverseResult; }

export function Explanation({ operation, cursor, result }: Props) {
  const singular = result.status === 'singular';
  const target = operation ? `R${operation.target + 1}` : '';
  const heading = operation
    ? operation.kind === 'swap' ? 'Swap rows' : operation.kind === 'scale' ? 'Scale a row' : 'Replace a row'
    : cursor === 0 ? 'Start with A beside the identity' : 'Starting matrix';

  let detail = singular ? 'Attach the identity matrix to A and apply the same operations to both blocks. A has no inverse, so the left block cannot become the identity. Inspect the recorded steps to see where a pivot is missing.' : 'Attach the identity matrix to A. Apply each row operation to both blocks: the left side becomes I and the right side becomes A⁻¹.';
  if (operation?.kind === 'swap' && operation.source !== null) {
    detail = `Rows ${operation.target + 1} and ${operation.source + 1} exchange places. This keeps the system equivalent while moving a useful pivot into position.`;
  } else if (operation?.kind === 'scale') {
    detail = `Multiply every entry in ${target} by the exact factor ${operation.factor}. This makes the pivot 1 without changing the solution.`;
  } else if (operation?.kind === 'replace' && operation.source !== null) {
    detail = `Add ${operation.factor} times R${operation.source + 1} to ${target} to clear an entry in the pivot column while preserving the solutions.`;
  }

  return <aside className="explanation-panel reduction-explanation" aria-live="polite" aria-atomic="true" aria-label="Current row operation">
    <h2>{heading}</h2>
    {operation ? <>
      <p className="operation-summary">{operation.description}</p>
      <p className="operation-detail">{operation.explanation || detail}</p>
    </> : <>
      <p className="operation-summary">{singular ? '[ A | I ]: inspect the reduction' : '[ A | I ] → [ I | A⁻¹ ]'}</p>
      <p className="operation-detail">{detail}</p>
    </>}
  </aside>;
}
