import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { PresentationTools } from '../components/PresentationTools';

const noop = () => undefined;

describe('presentation tools disclosure', () => {
  it('makes spotlight, shortcuts, and the tools disclosure available while the reflection tools are collapsed', () => {
    const html = renderToStaticMarkup(<PresentationTools active onChange={noop} onPause={noop} />);
    const contentStart = html.indexOf('class="presentation-tools-content"');
    const controls = html.slice(0, contentStart);
    expect(controls).toContain('Show tools');
    expect(controls).toContain('aria-expanded="false"');
    expect(controls).toContain('Spotlight workspace');
    expect(controls).toContain('aria-keyshortcuts="S"');
    expect(controls).toContain('<kbd>S</kbd>');
    expect(controls).toContain('<kbd>Esc</kbd>');
    expect(html.slice(contentStart)).toMatch(/^class="presentation-tools-content" hidden=""/);
    const contentId = html.match(/aria-controls="([^"]+)"/)?.[1];
    expect(contentId).toBeTruthy();
    expect(html).toContain(`id="${contentId}" class="presentation-tools-content"`);
    expect(html).toContain('Temporary presenter notes');
    expect(html).toContain('Reveal and compare');
  });

  it('keeps the entry action available before presentation mode begins', () => {
    const html = renderToStaticMarkup(<PresentationTools active={false} onChange={noop} onPause={noop} />);
    expect(html).toContain('aria-pressed="false"');
    expect(html).toContain('>Present</button>');
    expect(html).not.toContain('presentation-tools-content');
  });
});
