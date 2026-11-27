import { useMemo, useState } from 'react';
import type { LearnerOperation, Problem } from '../contracts';
import { addBookmark, addStudyBranch, editBookmark, learnerWorkingText, removeBookmark, removeStudyBranch, type StudyRecord } from '../notebook';
import './LearnerNotebook.css';

export interface LearnerNotebookProps {
  study: StudyRecord;
  disabled?: boolean;
  onChange: (study: StudyRecord) => void;
  cursor: number;
  operations: LearnerOperation[];
  branchCursor?: number;
  onRestoreBranch?: (operations: LearnerOperation[]) => void;
  onForkGenerated?: () => void;
  problem: Problem;
  verified: boolean;
  onSeek?: (cursor: number) => void;
  onCheckpoint?: () => void;
}

export function LearnerNotebook({ study, onChange, cursor, operations, branchCursor = operations.length, onRestoreBranch, onForkGenerated, problem, verified, onSeek, onCheckpoint, disabled = false }: LearnerNotebookProps) {
  const [branchName, setBranchName] = useState('');
  const [includeNotes, setIncludeNotes] = useState(true);
  const [includeBookmarks, setIncludeBookmarks] = useState(true);
  const [showExportPreview, setShowExportPreview] = useState(false);
  const [error, setError] = useState('');
  const exportText = useMemo(() => learnerWorkingText(problem, study, operations, verified, { includeNotes, includeBookmarks }), [problem, study, operations, verified, includeNotes, includeBookmarks]);

  function addCurrentBookmark() {
    try {
      onChange(addBookmark(study, cursor)); setError('');
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'The bookmark could not be saved.'); }
  }

  function saveBranch() {
    try {
      // Store a frozen copy of the accepted prefix at this cursor. Restoring always goes through the root verifier.
      const prefix = operations.slice(0, Math.min(branchCursor, operations.length));
      onChange(addStudyBranch(study, branchName, prefix, branchCursor));
      setBranchName(''); setError('');
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'The branch could not be saved.'); }
  }

  function downloadExport() {
    const blob = new Blob([exportText], { type: 'text/plain;charset=utf-8' });
    const href = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = href;
    anchor.download = `${(study.name.trim() || 'learner-working').replace(/[^\w.-]+/g, '-').slice(0, 64)}.txt`;
    document.body.append(anchor); anchor.click(); anchor.remove(); URL.revokeObjectURL(href);
  }

  return <section className="learner-notebook" aria-labelledby="learner-notebook-title">
    <div className="learner-notebook-heading"><div><h2 id="learner-notebook-title">Learner notebook</h2><p>Name this study, keep notes, and return to a saved step.</p></div>{onCheckpoint && <button type="button" className="button button-secondary" onClick={onCheckpoint}>Save checkpoint</button>}</div>
    <div className="notebook-layout"><fieldset className="notebook-writing" disabled={disabled}><legend className="visually-hidden">Notes for this workspace</legend>
    <label className="notebook-name">Study name<input maxLength={100} value={study.name} onChange={event => onChange({ ...study, name: event.target.value.slice(0, 100) })}/></label>
    <label className="notebook-notes">Notes for this workspace<textarea aria-label="Study notes" maxLength={5000} rows={9} value={study.notes} placeholder="Keep a short note about what you noticed…" onChange={event => onChange({ ...study, notes: event.target.value })}/><span>{study.notes.length}/5000</span></label>
    </fieldset><fieldset className="notebook-reference" disabled={disabled}><legend className="visually-hidden">Bookmarks and branches</legend>
    <div className="notebook-section">
      <div className="notebook-section-heading"><h3>Bookmarks</h3><button type="button" className="button button-secondary" disabled={!onSeek} onClick={addCurrentBookmark}>Bookmark step {cursor}</button></div>
      {study.bookmarks.length === 0 ? <p className="notebook-empty">No bookmarks yet.</p> : <ul className="notebook-bookmarks">{study.bookmarks.map(bookmark => <li key={bookmark.id}>
        <button type="button" className="notebook-step" disabled={!onSeek} onClick={() => onSeek?.(bookmark.cursor)}>Step {bookmark.cursor}</button>
        <input aria-label={`Note for bookmark at step ${bookmark.cursor}`} maxLength={1000} placeholder="Add a note" value={bookmark.note} onChange={event => onChange(editBookmark(study, bookmark.id, { note: event.target.value }))}/>
        <button type="button" className="notebook-remove" aria-label={`Remove bookmark at step ${bookmark.cursor}`} onClick={() => onChange(removeBookmark(study, bookmark.id))}>Remove</button>
      </li>)}</ul>}
    </div>

    <div className="notebook-section">
      <div className="notebook-section-heading"><h3>Try another path</h3><span>{verified ? 'Accepted steps only' : 'Verify the learner path before saving'}</span></div>
      <p className="notebook-help">A branch keeps a copy of the accepted operations up to this cursor. Its parent path stays unchanged.</p>
      {onForkGenerated && <button type="button" className="button button-secondary" onClick={onForkGenerated} disabled={cursor > 128}>Explore from displayed step</button>}
      <div className="notebook-branch-create"><label>Branch name<input maxLength={80} value={branchName} onChange={event => setBranchName(event.target.value)} placeholder="For example, use a different pivot"/></label><button type="button" className="button button-secondary" onClick={saveBranch} disabled={!verified || !branchName.trim() || branchCursor > 128}>Save branch from accepted step {branchCursor}</button></div>
      {study.branches.length === 0 ? <p className="notebook-empty">No saved branches yet.</p> : <ul className="notebook-branches">{study.branches.map(branch => <li key={branch.id}><div><strong>{branch.name}</strong><span>From step {branch.origin} · {branch.operations.length} saved {branch.operations.length === 1 ? 'operation' : 'operations'}</span></div><div className="notebook-branch-actions"><button type="button" className="button button-secondary" disabled={!onRestoreBranch} onClick={() => onRestoreBranch?.(branch.operations.map(operation => ({ ...operation })))}>Restore for verification</button><button type="button" className="notebook-remove" onClick={() => onChange(removeStudyBranch(study, branch.id))}>Remove</button></div></li>)}</ul>}
    </div>

    </fieldset></div>
    <div className="notebook-section notebook-export">
      <h3>Export learner working</h3>
      <p className="notebook-help">The export includes the saved input and clearly labels unfinished branches. Operations are included only after exact verification.</p>
      <div className="notebook-export-options"><label><input type="checkbox" checked={includeNotes} onChange={event => setIncludeNotes(event.target.checked)}/> Include study notes</label><label><input type="checkbox" checked={includeBookmarks} onChange={event => setIncludeBookmarks(event.target.checked)}/> Include bookmarks and notes</label></div>
      <div className="notebook-export-actions"><button type="button" className="button button-secondary" onClick={() => setShowExportPreview(true)}>Preview export</button><button type="button" className="button button-primary" onClick={downloadExport}>Download text</button></div>
      {showExportPreview && <div className="notebook-export-preview"><div><strong>Inclusion preview</strong><button type="button" className="notebook-remove" onClick={() => setShowExportPreview(false)}>Close preview</button></div><pre>{exportText}</pre></div>}
    </div>
    {error && <p className="notebook-error" role="alert">{error}</p>}
  </section>;
}
