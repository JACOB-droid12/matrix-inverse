import { useContext, useEffect, useLayoutEffect, useId, useMemo, useRef, useState } from 'react';
import {gsap} from 'gsap';
import type { Problem } from '../contracts';
import { SystemPreview } from './SystemPreview';
import './GeometryLab.css';
import {ToolVisibility} from './DeferredDetails';

export interface GeometryLabProps {
  problem: Problem;
  onApply: (problem: Problem) => void;
  disabled?: boolean;
  validInput?:boolean;
}

type Segment = { row: number; points: [number, number][] } | { row: number; degenerate: 'all' | 'empty' };
type Intersection =
  | { kind: 'point'; x: string; y: string; labels?: string[] }
  | { kind: 'line' | 'coincident' | 'plane' | 'none' };
interface GraphData {
  segments: Segment[];
  classification: { kind: 'unique' | 'infinite' | 'no_solution' };
  intersection: Intersection;
  offscreen: boolean;
}
interface WhatIfData { problem: Problem; controls: { a: string; b: string }; graph: GraphData; }

const axisMin = -10;
const axisMax = 10;
const xLeft = 34;
const xRight = 304;
const yTop = 22;
const yBottom = 216;
const ticks = [-10, -5, 0, 5, 10];
const graphColors = ['var(--brick)', 'var(--focus)'];

function xPixel(x: number): number { return xLeft + ((x - axisMin) / (axisMax - axisMin)) * (xRight - xLeft); }
function yPixel(y: number): number { return yBottom - ((y - axisMin) / (axisMax - axisMin)) * (yBottom - yTop); }

function GraphDrawing({ graph, labels, title }: { graph: GraphData; labels: string[]; title: string }) {
  const plot=useRef<SVGSVGElement>(null);const previous=useRef(new Map<string,string>());
  useLayoutEffect(()=>{const node=plot.current;if(!node)return;const lines=Array.from(node.querySelectorAll<SVGPolylineElement>('polyline'));const reduced=window.matchMedia('(prefers-reduced-motion: reduce)').matches||document.documentElement.dataset.reducedMotion==='true';const tweens:gsap.core.Tween[]=[];for(const line of lines){const key=line.dataset.row!;const after=line.getAttribute('points')!;const before=previous.current.get(key);previous.current.set(key,after);if(!reduced&&before&&before!==after)tweens.push(gsap.fromTo(line,{attr:{points:before}},{attr:{points:after},duration:.32,ease:'power2.out'}));}return()=>{tweens.forEach(t=>t.kill());lines.forEach(line=>line.setAttribute('points',previous.current.get(line.dataset.row!)??''));};},[graph]);
  const clipId = `plot-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`;
  return <figure className="geometry-figure">
    <figcaption>{title}</figcaption>
    <svg ref={plot} className="geometry-plot" viewBox="0 0 330 248" role="img" aria-label={`${title}. Horizontal axis ${labels[0] ?? 'x'}, vertical axis ${labels[1] ?? 'y'}. Exact classification: ${graph.classification.kind.replace('_', ' ')}.`}>
      <defs><clipPath id={clipId}><rect x={xLeft} y={yTop} width={xRight - xLeft} height={yBottom - yTop} /></clipPath></defs>
      {ticks.map(tick => <g key={`grid-${tick}`}>
        <line x1={xPixel(tick)} y1={yTop} x2={xPixel(tick)} y2={yBottom} className="geometry-grid-line" />
        <line x1={xLeft} y1={yPixel(tick)} x2={xRight} y2={yPixel(tick)} className="geometry-grid-line" />
        <text x={xPixel(tick)} y={yBottom + 16} className="geometry-tick" textAnchor="middle">{tick}</text>
        <text x={xLeft - 7} y={yPixel(tick) + 3} className="geometry-tick" textAnchor="end">{tick}</text>
      </g>)}
      <line x1={xLeft} y1={yPixel(0)} x2={xRight} y2={yPixel(0)} className="geometry-axis" />
      <line x1={xPixel(0)} y1={yTop} x2={xPixel(0)} y2={yBottom} className="geometry-axis" />
      <g clipPath={`url(#${clipId})`}>
        {graph.segments.map(segment => 'points' in segment && segment.points.length >= 2
          ? <polyline data-row={segment.row} key={segment.row} points={segment.points.map(([x, y]) => `${xPixel(x)},${yPixel(y)}`).join(' ')} fill="none" stroke={graphColors[segment.row] ?? graphColors[0]} strokeWidth="2.5" strokeLinecap="round" />
          : 'points' in segment && segment.points.length === 1
            ? <circle key={segment.row} cx={xPixel(segment.points[0][0])} cy={yPixel(segment.points[0][1])} r="4" fill={graphColors[segment.row] ?? graphColors[0]} />
            : null)}
      </g>
      <text x={xRight} y={yBottom + 31} className="geometry-axis-label" textAnchor="end">{labels[0] ?? 'x'}</text>
      <text x={xPixel(0) + 6} y={yTop + 8} className="geometry-axis-label">{labels[1] ?? 'y'}</text>
    </svg>
    <ul className="geometry-legend" aria-hidden="true">
      <li><span className="geometry-legend-swatch" style={{ '--legend-color': graphColors[0] } as React.CSSProperties} />Equation 1</li>
      <li><span className="geometry-legend-swatch is-second" style={{ '--legend-color': graphColors[1] } as React.CSSProperties} />Equation 2</li>
    </ul>
  </figure>;
}

function exactOutcome(graph: GraphData): string {
  if (graph.intersection.kind === 'point') {
    const { x, y } = graph.intersection;
    return `One exact intersection: (${x}, ${y}).${graph.offscreen ? ' It lies outside the displayed window.' : ''}`;
  }
  if (graph.intersection.kind === 'none') return 'The equations have no common solution.';
  if (graph.intersection.kind === 'coincident') return 'The equations describe the same line, so there are infinitely many common points.';
  if (graph.intersection.kind === 'plane') return 'Both equations are identities, so every point in the plane is a solution.';
  return 'The equations share a line, so there are infinitely many solutions.';
}

function GraphResult({ graph, labels, title, stale, error }: { graph: GraphData | null; labels: string[]; title: string; stale: boolean; error: string }) {
  return <div className="geometry-result">
    {stale && graph && <p className="geometry-status is-stale" role="status">Updating; this drawing represents the previous control values.</p>}
    {error && <p className="geometry-error" role="alert">{error}</p>}
    {!graph && !error && <p className="geometry-status" role="status">Preparing the exact graph…</p>}
    {graph && <>
      <GraphDrawing graph={graph} labels={labels} title={title} />
      <p className="geometry-exact-outcome"><strong>Exact classification:</strong> {graph.classification.kind.replace('_', ' ')}. {exactOutcome(graph)}</p>
      {graph.segments.some(segment => 'degenerate' in segment) && <p className="geometry-degenerate">{graph.segments.filter((segment): segment is Extract<Segment, { degenerate: string }> => 'degenerate' in segment).map(segment => `Equation ${segment.row + 1} is ${segment.degenerate === 'all' ? 'true for every point' : 'inconsistent (0 = nonzero)'}.`).join(' ')}</p>}
    </>}
  </div>;
}

async function postLearning<T>(path: string, body: unknown, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal });
  const payload = await response.json().catch(() => null) as { error?: { message?: string } } | null;
  if (!response.ok) throw new Error(payload?.error?.message ?? `The geometry service returned ${response.status}.`);
  return payload as T;
}

export function GeometryLab({ problem, onApply, disabled = false,validInput=true }: GeometryLabProps) {
  const visible=useContext(ToolVisibility);const active=visible&&validInput;
  const problemKey = useMemo(() => JSON.stringify(problem), [problem]);
  const graphController = useRef<AbortController | null>(null);
  const whatIfController = useRef<AbortController | null>(null);
  const [graph, setGraph] = useState<GraphData | null>(null);
  const [graphPending, setGraphPending] = useState(false);
  const [graphError, setGraphError] = useState('');
  const [a, setA] = useState('2');
  const [b, setB] = useState('3');
  const [whatIf, setWhatIf] = useState<WhatIfData | null>(null);
  const [whatIfPending, setWhatIfPending] = useState(false);
  const [whatIfError, setWhatIfError] = useState('');
  const [whatIfStale, setWhatIfStale] = useState(true);

  const isTwoByTwo = problem.a.length === 2 && problem.a.every(row => row.length === 2) && problem.b.length === 2 && problem.labels.length === 2;
  const safeA = a;
  const safeB = b;

  useEffect(() => {
    graphController.current?.abort();
    if (!active || !isTwoByTwo) {
      setGraph(null);
      setGraphPending(false);
      setGraphError('');
      return;
    }
    const controller = new AbortController();
    graphController.current = controller;
    let disposed = false;
    setGraphPending(true);
    setGraphError('');
    const timer = window.setTimeout(() => {
      void postLearning<GraphData>('/api/learning/graph', { problem: JSON.parse(problemKey) }, controller.signal)
        .then(result => { if (!disposed && !controller.signal.aborted) setGraph(result); })
        .catch(error => { if (!disposed && !controller.signal.aborted) setGraphError(error instanceof Error ? error.message : 'Could not draw this system.'); })
        .finally(() => { if (!disposed && !controller.signal.aborted) setGraphPending(false); });
    }, 220);
    return () => { disposed = true; window.clearTimeout(timer); controller.abort(); };
  }, [problemKey, isTwoByTwo, active]);

  useEffect(() => {
    whatIfController.current?.abort();
    if(!active)return;
    const controller = new AbortController();
    whatIfController.current = controller;
    let disposed = false;
    setWhatIfPending(true);
    setWhatIfStale(Boolean(whatIf));
    setWhatIfError('');
    const timer = window.setTimeout(() => {
      void postLearning<WhatIfData>('/api/learning/what-if', { a: safeA, b: safeB }, controller.signal)
        .then(result => { if (!disposed && !controller.signal.aborted) { setWhatIf(result); setWhatIfStale(false); } })
        .catch(error => { if (!disposed && !controller.signal.aborted) setWhatIfError(error instanceof Error ? error.message : 'Could not update the lesson preview.'); })
        .finally(() => { if (!disposed && !controller.signal.aborted) setWhatIfPending(false); });
    }, 220);
    return () => { disposed = true; window.clearTimeout(timer); controller.abort(); };
  }, [safeA, safeB, active]);

  useEffect(() => () => { graphController.current?.abort(); whatIfController.current?.abort(); }, []);

  if(!validInput)return <p role="status">Validate the current input to draw its graph.</p>;
  if (!isTwoByTwo) return <section className="geometry-lab" aria-label="Graph view">
    <h2>Graph view</h2>
    <p className="geometry-unsupported">Graphing supports exactly two equations and two variables. This system stays available for algebra and solving.</p>
  </section>;

  const choosePreset = (nextA: string, nextB: string) => { setA(nextA); setB(nextB); };
  const resetBaseline = () => choosePreset('2', '3');
  const applyWhatIf = () => { if (!whatIf || whatIfPending || whatIfError || disabled) return; onApply(whatIf.problem); };

  return <section className="geometry-lab" aria-labelledby="geometry-lab-title">
    <div className="geometry-lab-heading"><div><h2 id="geometry-lab-title">See the system</h2><p>Graph the original equations, <span className="geometry-exact-label">[A | B]</span>. Exact arithmetic determines the outcome.</p></div></div>
    <GraphResult graph={graph} labels={problem.labels} title="Original system" stale={graphPending || Boolean(graphError)} error={graphError} />
    <div className="what-if-lab" aria-labelledby="what-if-title">
        <div className="geometry-lab-heading"><div><h3 id="what-if-title">What if the line changes?</h3><p>Explore <span className="geometry-exact-label">x + y = 2</span> and <span className="geometry-exact-label">x + a·y = b</span>. The numeric controls a and b are settings; the system still has only x and y. Move either integer control from −3 to 3.</p></div></div>
      <div className="what-if-presets" aria-label="Named examples">
        <button type="button" disabled={disabled} aria-pressed={a === '2' && b === '3'} onClick={() => choosePreset('2', '3')}>Unique · a=2, b=3</button>
        <button type="button" disabled={disabled} aria-pressed={a === '1' && b === '3'} onClick={() => choosePreset('1', '3')}>Parallel · a=1, b=3</button>
        <button type="button" disabled={disabled} aria-pressed={a === '1' && b === '2'} onClick={() => choosePreset('1', '2')}>Coincident · a=1, b=2</button>
      </div>
      <div className="what-if-controls">
        <label htmlFor="what-if-a">a <output htmlFor="what-if-a">{a}</output>
          <input id="what-if-a" type="range" min="-3" max="3" step="1" value={a} disabled={disabled} onChange={event => setA(event.currentTarget.value)} />
          <span className="what-if-range-labels" aria-hidden="true"><span>−3</span><span>3</span></span>
        </label>
        <label htmlFor="what-if-b">b <output htmlFor="what-if-b">{b}</output>
          <input id="what-if-b" type="range" min="-3" max="3" step="1" value={b} disabled={disabled} onChange={event => setB(event.currentTarget.value)} />
          <span className="what-if-range-labels" aria-hidden="true"><span>−3</span><span>3</span></span>
        </label>
        <button type="button" className="geometry-reset" disabled={disabled || (a === '2' && b === '3')} onClick={resetBaseline}>Reset baseline</button>
      </div>
      <GraphResult graph={whatIf?.graph ?? null} labels={['x', 'y']} title="What-if system" stale={whatIfPending || whatIfStale} error={whatIfError} />
      {whatIf && <>
        <SystemPreview problem={whatIf.problem} kind="equations" stale={whatIfPending || whatIfStale || Boolean(whatIfError)} />
        <button type="button" className="button button-secondary what-if-apply" disabled={disabled || whatIfPending || Boolean(whatIfError)} onClick={applyWhatIf}>Apply this system to the workspace</button>
      </>}
      <p className="geometry-lab-note">A drawing is approximate and clipped to −10…10. The exact classification and intersection remain the authority.</p>
    </div>
  </section>;
}
