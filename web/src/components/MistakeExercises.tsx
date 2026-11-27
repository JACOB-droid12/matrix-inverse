import { useEffect, useRef, useState } from 'react';
import { RequestError, request } from '../api';
import type { Matrix } from '../contracts';
import './MistakeExercises.css';

interface MistakeExercise {
  id: string; title: string; prompt: string; before: Matrix; operation: string;
  faulty_after: Matrix; trust_label: 'intentionally incorrect work' | string;
}
interface Catalog { exercises: MistakeExercise[]; }
interface CheckResult { verdict: 'wrong_cell' | 'try_again' | 'correct' | 'hint'; revealed_row?: string[]; row?: number; }
export interface MistakeDraft { row: number | null; column: number | null; value: string; }
export type MistakeDrafts = Record<string, MistakeDraft>;
export interface MistakeExercisesProps {
  initialDrafts?: MistakeDrafts;
  onDraftsChange?: (drafts: MistakeDrafts) => void;
}
const EMPTY_DRAFTS: MistakeDrafts = {};
const emptyDraft = (): MistakeDraft => ({ row: null, column: null, value: '' });

function messageFor(error: unknown) {
  return error instanceof RequestError ? error.detail.message : error instanceof Error ? error.message : 'The exercise service could not be reached.';
}

export function MistakeExercises({ initialDrafts = EMPTY_DRAFTS, onDraftsChange }: MistakeExercisesProps) {
  const [catalog, setCatalog] = useState<MistakeExercise[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [drafts, setDrafts] = useState<MistakeDrafts>(() => structuredClone(initialDrafts));
  const [result, setResult] = useState<CheckResult | null>(null);
  const [pending, setPending] = useState<'load' | 'check' | 'hint' | null>('load');
  const [error, setError] = useState('');
  const abortRef = useRef<AbortController | null>(null);
  const selected = catalog.find(exercise => exercise.id === selectedId) ?? null;
  const draft = drafts[selectedId] ?? emptyDraft();

  useEffect(() => {
    const abort = new AbortController(); abortRef.current = abort;
    request<Catalog>('/api/learning/mistakes', { signal: abort.signal }).then(data => {
      if (abort.signal.aborted) return;
      setCatalog(data.exercises); setSelectedId(data.exercises[0]?.id ?? ''); setPending(null);
    }).catch(cause => {
      if (abort.signal.aborted) return;
      setError(messageFor(cause)); setPending(null);
    });
    return () => { abort.abort(); abortRef.current?.abort(); };
  }, []);

  useEffect(() => {
    // The host may open another saved study while this panel remains mounted.
    // Synchronize its raw drafts without echoing a write back through onDraftsChange.
    setDrafts(structuredClone(initialDrafts));setResult(null);
  }, [initialDrafts]);

  function updateDraft(patch: Partial<MistakeDraft>) {
    const next = { ...drafts, [selectedId]: { ...(drafts[selectedId] ?? emptyDraft()), ...patch } };
    setDrafts(next);
    onDraftsChange?.(structuredClone(next));
    setResult(null); setError('');
  }

  async function submit(hint: boolean) {
    if (!selected || draft.row === null || draft.column === null || (!hint && !draft.value.trim())) {
      setError('Select a cell in the faulty work and enter your replacement value.'); return;
    }
    abortRef.current?.abort();
    const abort = new AbortController(); abortRef.current = abort;
    setPending(hint ? 'hint' : 'check'); setError(''); setResult(null);
    try {
      const data = await request<CheckResult>(`/api/learning/mistakes/check`, {
        method: 'POST', body: JSON.stringify({ id: selected.id, row: draft.row, column: draft.column, value: hint ? (draft.value.trim() || '0') : draft.value.trim(), hint }), signal: abort.signal,
      });
      if (abort.signal.aborted) return;
      setResult(data);
    } catch (cause) {
      if (abort.signal.aborted) return;
      setError(messageFor(cause));
    } finally {
      if (!abort.signal.aborted) setPending(null);
    }
  }

  function chooseExercise(id: string) {
    abortRef.current?.abort(); abortRef.current = null;
    setSelectedId(id); setResult(null); setError(''); setPending(null);
  }

  const labels = selected ? Array.from({ length: selected.faulty_after[0]?.length ?? 0 }, (_, column) => column < selected.before.length ? `A${column + 1}` : `I${column - selected.before.length + 1}`) : [];

  return <section className="mistake-exercises" aria-labelledby="mistake-exercises-title">
    <div className="mistake-heading"><div><h2 id="mistake-exercises-title">Find the first mistake</h2><p>These examples contain intentionally incorrect work. Repairs stay in this exercise and never enter your solver history.</p></div></div>
    {pending === 'load' && <p role="status">Loading exercises…</p>}
    {error && <p className="mistake-error" role="alert">{error}</p>}
    {catalog.length > 0 && <label className="mistake-select">Exercise<select value={selectedId} onChange={event => chooseExercise(event.target.value)} disabled={pending !== null}>{catalog.map(exercise => <option value={exercise.id} key={exercise.id}>{exercise.title}</option>)}</select></label>}
    {selected && <>
      <p className="mistake-prompt">{selected.prompt}</p>
      <p className="mistake-trust-label">{selected.trust_label}</p>
      <div className="mistake-systems">
        <figure><figcaption>Before the stated operation</figcaption><MatrixTable matrix={selected.before} labels={labels} label="Original augmented matrix"/></figure>
        <figure><figcaption>Faulty work · {selected.operation}</figcaption><MatrixTable matrix={selected.faulty_after} labels={labels} label="Intentionally incorrect result" onChoose={(row, column) => updateDraft({ row, column })} selected={draft.row === null ? null : [draft.row, draft.column ?? -1]}/></figure>
      </div>
      <div className="mistake-repair">
        <p>{draft.row === null ? 'Choose the first incorrect cell in the faulty result.' : `Selected R${draft.row + 1}, column ${draft.column! + 1}. Enter the value that belongs there.`}</p>
        <label>Exact replacement value<input aria-label="Exact replacement value" inputMode="text" autoComplete="off" maxLength={256} value={draft.value} onChange={event => updateDraft({ value: event.target.value })}/></label>
        <div className="mistake-actions"><button className="button button-primary" type="button" onClick={() => void submit(false)} disabled={pending !== null || draft.row === null || draft.column === null || !draft.value.trim()}>{pending === 'check' ? 'Checking…' : 'Check repair'}</button><button className="button button-secondary" type="button" onClick={() => void submit(true)} disabled={pending !== null || draft.row === null || draft.column === null}>{pending === 'hint' ? 'Opening hint…' : 'Reveal a hint'}</button></div>
      </div>
      {result && <div className={`mistake-result mistake-result-${result.verdict}`} role="status">
        {result.verdict === 'wrong_cell' && <p>That cell is not the first error. Inspect the operation and scan the faulty rows from left to right.</p>}
        {result.verdict === 'try_again' && <p>You found the first incorrect cell. Check the exact arithmetic and try another value.</p>}
        {result.verdict === 'correct' && <p>Correct. This is the first incorrect cell in the displayed work.</p>}
        {result.verdict === 'hint' && <p>Hint revealed for R{(result.row ?? 0) + 1}. The faulty example remains separate from your accepted learner work.</p>}
        {(result.verdict === 'hint' || result.verdict === 'correct') && result.revealed_row && <div className="mistake-reveal"><strong>Correct row for R{(result.row ?? 0) + 1}</strong><ol>{result.revealed_row.map((value, index) => <li key={index}><span>{labels[index] ?? `Column ${index + 1}`}</span>{value}</li>)}</ol></div>}
      </div>}
    </>}
    {!catalog.length && pending !== 'load' && !error && <p>No mistake exercises are available.</p>}
  </section>;
}

function MatrixTable({ matrix, labels, label, onChoose, selected }: { matrix: Matrix; labels: string[]; label: string; onChoose?: (row: number, column: number) => void; selected?: [number, number] | null }) {
  return <div className="mistake-table-wrap"><table className="mistake-matrix"><caption className="visually-hidden">{label}</caption><thead><tr><th scope="col">Row</th>{labels.map((name, index) => <th scope="col" key={`${name}-${index}`}>{name}</th>)}</tr></thead><tbody>{matrix.map((row, rowIndex) => <tr key={rowIndex}><th scope="row">R{rowIndex + 1}</th>{row.map((value, column) => <td key={column}>{onChoose ? <button type="button" aria-pressed={selected?.[0] === rowIndex && selected[1] === column} onClick={() => onChoose(rowIndex, column)}>{value}</button> : value}</td>)}</tr>)}</tbody></table></div>;
}


