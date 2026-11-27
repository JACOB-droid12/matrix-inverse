import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { LearningModes } from '../components/LearningModes';
import { SystemPreview } from '../components/SystemPreview';

describe('workspace navigation and mathematical reading', () => {
  it('provides one active tab with a shared mathematical panel', () => {
    const html = renderToStaticMarkup(<LearningModes mode="practice" onChange={() => undefined} />);
    expect(html.match(/aria-selected="true"/g)).toHaveLength(1);
    expect(html.match(/aria-controls="activity-workspace"/g)).toHaveLength(3);
    expect(html).toContain('id="mode-practice" aria-selected="true"');
    expect(html).toContain('Predict a row operation');
  });

  it('keeps subtraction and addition available in a read-only equation preview', () => {
    const html = renderToStaticMarkup(<SystemPreview kind="equations" problem={{ a: [['-2', '3']], b: ['4'], labels: ['x', 'y'] }} />);
    expect(html).toContain('class="system-equation-plus" aria-hidden="false">−</span>');
    expect(html).toContain('class="system-equation-plus" aria-hidden="false">+</span>');
  });
});
