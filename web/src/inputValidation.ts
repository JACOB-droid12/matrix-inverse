import { InputApiError } from './inputApi';
import type { InputApiErrorDetail } from './inputApi';

export function inputFailure(error: unknown): InputApiErrorDetail {
  return error instanceof InputApiError ? error.detail : {
    code: 'input_unavailable', message: 'Input could not be checked. Your draft is preserved. Retry validation.',
  };
}

export function isInputDiagnostic(error: InputApiErrorDetail | null): boolean {
  return error?.code === 'invalid_input' || error?.code === 'invalid_equation';
}

// The Python parser counts Unicode code points; textarea selections use UTF-16.
export function equationErrorSelection(source: string, detail: InputApiErrorDetail): [number, number] {
  const points = Array.from(source);
  if (Number.isInteger(detail.start) && Number.isInteger(detail.end) && detail.start! >= 0 && detail.end! > detail.start!) {
    const start = Math.min(detail.start!, points.length), end = Math.min(detail.end!, points.length);
    return [points.slice(0, start).join('').length, points.slice(0, end).join('').length];
  }
  const requested = Math.max(1, detail.line ?? 1);
  const lines = [...source.matchAll(/[^\r\n]*(?:\r\n|\r|\n|$)/g)].filter(match => match[0].length > 0);
  const line = lines[Math.min(requested - 1, Math.max(0, lines.length - 1))];
  const start = line?.index ?? 0;
  return [start, start + (line?.[0].replace(/[\r\n]+$/, '').length ?? 0)];
}
