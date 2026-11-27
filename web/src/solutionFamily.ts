import type { Classification } from './contracts';

// Classification values are exact fraction strings. Format symbols only; do not
// convert them to floating point or calculate a new solution in the browser.
export function solutionFamily(classification: Classification, labels: string[]) {
  const reserved = new Set(labels);
  const parameters = classification.freeColumns.map((_, i) => {
    let name = classification.freeColumns.length === 1 ? 't' : `t${i + 1}`;
    while (reserved.has(name)) name = `parameter_${name}`;
    reserved.add(name);
    return name;
  });
  const equations = (classification.particular ?? []).map((constant, row) => {
    let expression = constant === '0' ? '' : constant;
    classification.basis.forEach((vector, i) => {
      const value = vector[row];
      if (value === '0') return;
      const negative = value.startsWith('-');
      const magnitude = negative ? value.slice(1) : value;
      const term = magnitude === '1' ? parameters[i] : `(${magnitude})${parameters[i]}`;
      expression += expression ? `${negative ? ' − ' : ' + '}${term}` : `${negative ? '−' : ''}${term}`;
    });
    return { label: labels[row], expression: expression || '0' };
  });
  return { parameters, equations };
}
