import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import type { Problem } from '../contracts';
import { variableLabelToTex } from '../mathFormatting';
import { MathText, MathValue } from '../components/MathText';
import { SystemPreview } from '../components/SystemPreview';
import { EquationEditor } from '../components/EquationEditor';

describe('mathematical display components', () => {
  it('emits KaTeX HTML and MathML for trusted TeX input', () => {
    const html = renderToStaticMarkup(<MathText tex="\\frac{1}{2}x_1" />);
    expect(html).toContain('katex-mathml');
    expect(html).toContain('<math');
    expect(html).toContain('katex-html');
  });

  it('keeps malformed TeX visible through the inert fallback', () => {
    const html = renderToStaticMarkup(<MathText tex="\\sqrt{" />);
    expect(html).toContain('math-text-fallback');
    expect(html).toContain('\\sqrt{');
  });

  it('renders exact fractions and literal custom labels in the paired previews', () => {
    const problem: Problem = { a: [['-1/3', '2'], ['0', '1/2']], b: ['5/7', '<img>'], labels: ['x_1', 'λ'] };
    const equations = renderToStaticMarkup(<SystemPreview problem={problem} kind="equations" />);
    expect(equations).not.toContain('<button');
    expect(equations).toContain('katex-mathml');
    expect(equations).toContain('\\_');

    const matrix = renderToStaticMarkup(<SystemPreview problem={problem} kind="matrix" />);
    expect(matrix).toContain('<table');
    expect(matrix).toContain('scope="col"');
    expect(matrix).toContain('aria-label="Read-only coefficient grid with constants"');
    expect(matrix).toContain('<th scope="row">2</th>');
    expect(matrix).toContain('<annotation encoding="application/x-tex">0</annotation>');
    expect(matrix).not.toContain('<img>');
  });

  it('keeps selectable previews interactive, but removes controls for read-only or stale previews', () => {
    const problem: Problem = { a: [['1']], b: ['2'], labels: ['u'] };
    const select = () => undefined;
    expect(renderToStaticMarkup(<SystemPreview problem={problem} kind="equations" onSelectCell={select} />)).toContain('<button');
    expect(renderToStaticMarkup(<SystemPreview problem={problem} kind="equations" onSelectCell={select} stale />)).not.toContain('<button');
    expect(renderToStaticMarkup(<SystemPreview problem={problem} kind="matrix" />)).not.toContain('<button');
    expect(renderToStaticMarkup(<SystemPreview problem={problem} kind="matrix" onSelectCell={select} />)).toContain('data-preview-cell="0:0"');
  });

  it('explains token-to-custom-label mappings in the equation editor', () => {
    const problem: Problem = { a: [['1', '2']], b: ['3'], labels: ['x₁', 'velocity'] };
    const html = renderToStaticMarkup(<EquationEditor
      source="x1 + y = 3"
      variables={['x1', 'y']}
      problem={problem}
      pending={false}
      error=""
      onSourceChange={() => undefined}
      onVariablesChange={() => undefined}
      onSolve={() => undefined}
    />);
    expect(html).toContain('Column label mapping:');
    expect(html).toContain('x_{1}');
    expect(html).toContain('\\text{velocity}');
  });

  it('renders decimal values without claiming exact fractions', () => {
    const html = renderToStaticMarkup(<MathValue value="0.125" />);
    expect(html).toContain('0.125');
    expect(html).not.toContain('\\frac');
  });

  it('typesets only canonical or Unicode-subscript variable labels as mathematical subscripts', () => {
    expect(variableLabelToTex('x12')).toBe('x_{12}');
    expect(variableLabelToTex('x₁₂')).toBe('x_{12}');
    expect(variableLabelToTex('y')).toBe('y');
    expect(variableLabelToTex('speed_rate')).toBe('\\text{speed\\_rate}');
    expect(variableLabelToTex('\\frac{1}{2}')).toBe('\\text{\\textbackslash{}frac\\{1\\}\\{2\\}}');
  });
});
