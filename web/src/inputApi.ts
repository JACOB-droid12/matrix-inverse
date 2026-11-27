import type { Problem } from './contracts';

export interface InputTerm { row: number; column: number; start: number; end: number; line: number; }
export interface InputPreview {
  problem: Problem;
  revision: number;
  variables: string[];
  terms: InputTerm[];
  discovered_variables?: string[];
}
export interface InputApiErrorDetail {
  code: string;
  message: string;
  line?: number;
  start?: number;
  end?: number;
  reason?: string;
  discovered_variables?: string[];
  row?: number;
  column?: number;
  field?: 'a' | 'b' | 'labels';
}
export class InputApiError extends Error {
  constructor(public detail: InputApiErrorDetail) { super(detail.message); this.name = 'InputApiError'; }
}

export type SystemType = 'unique' | 'infinite' | 'no_solution' | 'surprise';
export type NumberStyle = 'integer' | 'fraction' | 'decimal';
export type Difficulty = 'beginner' | 'intermediate' | 'challenge';
export interface GenerationOptions {
  size: number;
  type: SystemType;
  number_style: NumberStyle;
  difficulty: Difficulty;
  seed: string | number;
}
export interface GenerationRecipe {
  version: number;
  algorithm: string;
  seed: string | number;
  options: GenerationOptions;
}
export interface GeneratedSystem {
  problem: Problem;
  recipe: GenerationRecipe;
  classification: { kind: 'unique' | 'infinite' | 'no_solution' };
}

async function postJson<T>(path: string, body: unknown, signal: AbortSignal): Promise<T> {
  const controller = new AbortController();
  let timedOut = false;
  const abort = () => controller.abort();
  if (signal.aborted) controller.abort();
  else signal.addEventListener('abort', abort, { once: true });
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, 10_000);
  try {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal: controller.signal,
  });
  const data = await response.json().catch(() => null) as { error?: Partial<InputApiErrorDetail> } | null;
  if (!response.ok) {
    const error = data?.error;
    throw new InputApiError({
      code: error?.code ?? 'input_request_failed',
      message: error?.message ?? `The input service returned ${response.status}. Your input is preserved. Retry validation.`,
      line: error?.line,
      start: error?.start,
      end: error?.end,
      reason: error?.reason,
      discovered_variables: error?.discovered_variables,
      row: error?.row,
      column: error?.column,
      field: error?.field,
    });
  }
  if (!data || typeof data !== 'object') throw new InputApiError({ code: 'invalid_response', message: 'The input service returned an unreadable response. Your input is preserved. Retry validation.' });
  return data as T;
  } catch (error) {
    if (signal.aborted) throw new DOMException('Aborted', 'AbortError');
    if (error instanceof InputApiError) throw error;
    throw new InputApiError({ code: timedOut ? 'input_timeout' : 'input_unavailable', message: timedOut
      ? 'Input validation timed out. Your input is preserved. Retry validation.'
      : 'The local input service could not be reached. Keep the web launcher running, then retry validation. Your input is preserved.' });
  } finally { clearTimeout(timer); signal.removeEventListener('abort', abort); }
}

function checkedPreview(data: InputPreview, revision: number): InputPreview {
  const p = data?.problem;
  const columns=Array.isArray(p?.a?.[0])?p.a[0].length:0;
  if (columns<1||columns>20||!p || !Array.isArray(p.a) || p.a.length < 1 || p.a.length > 20 ||
      !Array.isArray(p.b) || p.b.length !== p.a.length || !p.b.every(v => typeof v === 'string') ||
      !Array.isArray(p.labels) || p.labels.length !== columns || !p.labels.every(v => typeof v === 'string') ||
      !p.a.every(row => Array.isArray(row) && row.length === columns && row.every(v => typeof v === 'string')) ||
      data.revision !== revision || !Array.isArray(data.terms) || !Array.isArray(data.variables) ||
      data.variables.length !== columns || !data.variables.every(v => typeof v === 'string') ||
      !data.terms.every(t => t && Number.isInteger(t.row) && t.row >= 0 && t.row < p.a.length &&
        Number.isInteger(t.column) && t.column >= 0 && t.column <= columns &&
        Number.isSafeInteger(t.start) && t.start >= 0 && Number.isSafeInteger(t.end) && t.end >= t.start &&
        Number.isInteger(t.line) && t.line >= 1)) {
    throw new InputApiError({ code: 'invalid_response', message: 'The input service returned an incomplete preview. Your input is preserved. Retry validation.' });
  }
  return data;
}

export function parseEquations(source: string, variables: string[], revision: number, signal: AbortSignal, labels=variables): Promise<InputPreview> {
  return postJson<InputPreview>('/api/input/parse-equations', { source, variables, labels, revision }, signal).then(data => checkedPreview(data, revision));
}

export async function discoverEquationVariables(source: string, variables: string[], signal: AbortSignal): Promise<string[]> {
  try {
    const preview = await parseEquations(source, variables, 0, signal);
    if (preview.discovered_variables) return preview.discovered_variables;
  } catch (error) {
    if (error instanceof InputApiError && error.detail.discovered_variables) return error.detail.discovered_variables;
    throw error;
  }
  throw new Error('Variable review is unavailable. Enter the column order manually or try again.');
}

export function previewGrid(problem: Problem, revision: number, signal: AbortSignal): Promise<InputPreview> {
  return postJson<InputPreview>('/api/input/preview-grid', { problem, revision }, signal).then(data => checkedPreview(data, revision));
}

export function generate(options: GenerationOptions, signal: AbortSignal): Promise<GeneratedSystem> {
  return postJson('/api/input/generate', options, signal);
}
