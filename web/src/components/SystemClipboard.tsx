import { useEffect, useId, useRef, useState } from 'react';
import type { Problem } from '../contracts';
import './SystemClipboard.css';

interface ParsedSystem { problem: Problem; rows: number; columns: number; }
interface Props { problem: Problem; disabled?: boolean; onApply: (problem: Problem) => void; }
const fingerprint = (problem: Problem) => JSON.stringify(problem);

function responseMessage(data: unknown, fallback: string): string {
  if (data && typeof data === 'object') {
    const record = data as { error?: { message?: unknown } | string; message?: unknown };
    if (typeof record.error === 'string') return record.error;
    if (record.error && typeof record.error === 'object' && typeof record.error.message === 'string') return record.error.message;
    if (typeof record.message === 'string') return record.message;
  }
  return fallback;
}

export function SystemClipboard({ problem, disabled = false, onApply }: Props) {
  const panelId = useId();
  const textId = `${panelId}-text`;
  const current = fingerprint(problem);
  const currentProblemRef = useRef(current);
  currentProblemRef.current = current;
  const [open, setOpen] = useState(false);
  const [text, setText] = useState('');
  const [preview, setPreview] = useState<ParsedSystem | null>(null);
  const [previewSource, setPreviewSource] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [fallback, setFallback] = useState(false);
  const requestRef = useRef<AbortController | null>(null);
  const requestId = useRef(0);
  const sourceAtRequest = useRef('');
  const textArea = useRef<HTMLTextAreaElement>(null);
  const alertRef = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    requestRef.current?.abort();
    setBusy(false);
    setPreview(null);
    setPreviewSource('');
    setError(''); setNotice('');
  }, [current]);
  useEffect(() => () => requestRef.current?.abort(), []);

  const showFailure = (message: string) => {
    setError(message);
    requestAnimationFrame(() => alertRef.current?.focus());
  };
  const requestPreview = async () => {
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    const id = ++requestId.current;
    sourceAtRequest.current = current;
    setBusy(true); setError(''); setPreview(null); setPreviewSource('');
    try {
      const response = await fetch('/api/clipboard/parse', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, labels: problem.labels }), signal: controller.signal,
      });
      const data: unknown = await response.json().catch(() => null);
      if (!response.ok) throw new Error(responseMessage(data, `Could not parse the pasted system (service returned ${response.status}).`));
      const result = data as ParsedSystem;
      if (!result || !result.problem || !Array.isArray(result.problem.a) || !Array.isArray(result.problem.b) || !Array.isArray(result.problem.labels) || typeof result.rows !== 'number' || typeof result.columns !== 'number') {
        throw new Error('The parser returned an incomplete preview. You can edit the text and try again.');
      }
      if (id !== requestId.current || sourceAtRequest.current !== currentProblemRef.current) return;
      setPreview(result); setPreviewSource(current);
    } catch (cause) {
      if (controller.signal.aborted || id !== requestId.current) return;
      showFailure(cause instanceof Error ? cause.message : 'Could not parse the pasted system. You can edit the text and try again.');
    } finally {
      if (id === requestId.current) setBusy(false);
    }
  };
  const apply = () => {
    if (!preview || previewSource !== fingerprint(problem) || previewSource !== current) {
      setPreview(null); setPreviewSource('');
      showFailure('The system changed while this preview was open. Preview the pasted text again before applying.');
      return;
    }
    onApply(preview.problem);
    setOpen(false); setText(''); setPreview(null); setPreviewSource(''); setError('');
  };
  const copySystem = async () => {
    const tsv = problem.a.map((row, r) => [...row, problem.b[r] ?? ''].join('\t')).join('\n');
    setFallback(false); setError(''); setNotice('');
    try {
      if (!navigator.clipboard?.writeText) throw new Error('Clipboard access is unavailable.');
      await navigator.clipboard.writeText(tsv);
      setNotice('Copied the complete A and B system as tab-separated text.');
    } catch {
      setText(tsv); setFallback(true);
      setNotice('');
      setOpen(true);
      requestAnimationFrame(() => { textArea.current?.focus(); textArea.current?.select(); });
    }
  };
  const close = () => { requestRef.current?.abort(); requestId.current++; setBusy(false); setOpen(false); setPreview(null); setPreviewSource(''); setError(''); setNotice(''); };

  return <section className="system-clipboard" aria-labelledby={`${panelId}-heading`}>
    <div className="system-clipboard-actions">
      <h3 id={`${panelId}-heading`}>Whole system</h3>
      <button type="button" className="clipboard-tool-button" disabled={disabled} aria-expanded={open} aria-controls={panelId} onClick={() => { if (open) close(); else { setOpen(true); setError(''); setNotice(''); setFallback(false); } }}>Paste system</button>
      <button type="button" className="clipboard-tool-button" disabled={disabled} onClick={() => void copySystem()}>Copy A + B</button>
    </div>
    {open && <div className="system-clipboard-panel" id={panelId}>
      <label htmlFor={textId}>Paste a complete system</label>
      <p>Use tabs or spaces between coefficients and put the right-hand side in the last column.</p>
      <textarea ref={textArea} id={textId} rows={Math.min(8, Math.max(3, problem.a.length))} value={text} disabled={disabled || busy} onChange={e => { setText(e.target.value); setPreview(null); setPreviewSource(''); setError(''); setFallback(false); }} />
      {fallback && <p className="clipboard-notice">Clipboard access failed. The system is selected below so you can copy it manually.</p>}
      {notice && <p className="clipboard-notice" role="status">{notice}</p>}
      {error && <p ref={alertRef} tabIndex={-1} className="clipboard-error" role="alert">{error}</p>}
      {preview && previewSource === current && <div className="clipboard-preview" aria-live="polite">
        <p><strong>Preview:</strong> {preview.rows} rows × {preview.columns} columns. This will replace the current A and B values.</p>
        <div className="clipboard-preview-scroll"><table><tbody>{preview.problem.a.map((row, r) => <tr key={r}>{row.map((value, c) => <td key={c}>{value}</td>)}<td className="clipboard-rhs">{preview.problem.b[r]}</td></tr>)}</tbody></table></div>
      </div>}
      <div className="clipboard-panel-actions">
        <button type="button" className="button button-secondary" disabled={disabled || busy || !text.trim()} onClick={() => void requestPreview()}>{busy ? 'Previewing…' : 'Preview'}</button>
        <button type="button" className="button button-primary" disabled={disabled || !preview || previewSource !== current || busy} onClick={apply}>Apply system</button>
        <button type="button" className="button button-quiet" disabled={busy} onClick={close}>Cancel</button>
      </div>
    </div>}
  </section>;
}
