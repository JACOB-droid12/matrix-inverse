export function MathGlossary(){return <details className="math-glossary"><summary>Understand the mathematical terms</summary><dl>
  <dt>Identity matrix I</dt><dd>Ones on the diagonal and zeros elsewhere. Multiplying by I leaves a vector unchanged.</dd>
  <dt>Inverse A⁻¹</dt><dd>A matrix that reverses multiplication by A. Both AA⁻¹ and A⁻¹A must equal I.</dd>
  <dt>Pivot</dt><dd>The nonzero entry chosen to organize a reduction step. Make it 1, then clear the other entries in its column.</dd>
  <dt>Singular</dt><dd>A square matrix with no inverse. The original equations can still have infinitely many solutions, or no solution.</dd>
  <dt>Rank</dt><dd>The number of independent pivot rows. Comparing the ranks of A and [A | B] helps classify the original equations.</dd>
  <dt>Exact arithmetic</dt><dd>Fractions and finite decimals are calculated as rational numbers. A rounded display does not change the calculation.</dd>
  </dl></details>;}
