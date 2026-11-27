import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { discoverEquationVariables } from '../inputApi';
import { EquationEditor } from '../components/EquationEditor';

afterEach(() => vi.unstubAllGlobals());

describe('equation variable recovery', () => {
  it('reads authoritative first-appearance order from an invalid draft without changing the request source', async () => {
    const source = '2x+y=5\nx+3y=7';
    const fetchMock = vi.fn(async (_path: string, _options: RequestInit) => new Response(JSON.stringify({ error: {
      code: 'invalid_equation', message: 'Variable x is not in the declared column order.',
      discovered_variables: ['x', 'y'],
    } }), { status: 422 }));
    vi.stubGlobal('fetch', fetchMock);
    expect(await discoverEquationVariables(source, ['x1', 'x2'], new AbortController().signal)).toEqual(['x', 'y']);
    expect(JSON.parse(fetchMock.mock.calls[0][1].body as string)).toMatchObject({ source, variables: ['x1', 'x2'] });
  });

  it('does not turn service failures into empty or fabricated variable proposals', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ error: {
      code: 'unavailable', message: 'Service unavailable',
    } }), { status: 503 })));
    await expect(discoverEquationVariables('2x+y=', ['x1', 'x2'], new AbortController().signal)).rejects.toThrow('Service unavailable');
  });

  it('uses discovery order from a valid preview without changing declared column order', async () => {
    const declared = ['y', 'x'];
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
      variables: declared, discovered_variables: ['x', 'y'], revision: 0,terms: [],
      problem: {a:[['1','2'],['3','1']],b:['5','7'],labels:declared},
    }), { status: 200 })));
    expect(await discoverEquationVariables('2x+y=5\nx+3y=7', declared, new AbortController().signal)).toEqual(['x', 'y']);
    expect(declared).toEqual(['y', 'x']);
  });

  it('uses declared variables in examples and keeps an invalid raw draft visible', () => {
    const html = renderToStaticMarkup(<EquationEditor source="2x+y=" variables={['x1', 'x2']} problem={null}
      pending={false} error="Variable x is not in the declared column order."
      onSourceChange={() => undefined} onVariablesChange={() => undefined} onSolve={() => undefined} />);
    expect(html).toContain('2x1 + x2 = 5');
    expect(html).toContain('2x+y=');
    expect(html).toContain('Review variables from equations');
    expect(html).toContain('Ctrl / ⌘ + Enter');
    expect(html).not.toContain('characters remaining');
  });

  it('shows remaining capacity when a draft approaches the bounded source limit', () => {
    const html = renderToStaticMarkup(<EquationEditor source={'x'.repeat(65530)} variables={['x']} problem={null}
      pending={false} error="" onSourceChange={() => undefined} onVariablesChange={() => undefined} onSolve={() => undefined} />);
    expect(html).toContain('6 characters remaining');
  });
});
