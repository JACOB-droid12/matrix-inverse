import { useEffect, useId, useRef, useState } from 'react';
import { RequestError, request } from '../api';
import { explorationApi } from '../explorationApi';
import type { ExplorationOperation, ExplorationOperationKind, ExplorationPreview, ExplorationState, PracticePreview, PracticeDiagnostic } from '../explorationApi';
import { MatrixView } from './MatrixView';
import './ExplorationPanel.css';

interface Props {
  jobId: string;
  initialOperations?: ExplorationOperation[];
  onChange: (operations: ExplorationOperation[]) => void;
  onValidationChange?: (valid: boolean) => void;
  disabled?: boolean;
  activity?: 'explore' | 'practice';
  active?: boolean;
  onActivityChange?: (activity: 'explore' | 'practice') => void;
  savedPractice?: { operation: ExplorationOperation; answers: string[][] } | null;
  onPracticeDraft?: (draft: { operation: ExplorationOperation; answers: string[][] } | null) => void;
}

interface NextGoal {
  status: 'working' | 'identity_reached' | 'singular';
  text: string;
  suggestion: ExplorationOperation | null;
}

const invalidReplayCodes = new Set(['invalid_replay', 'invalid_operation', 'invalid_factor', 'invalid_input', 'resource_limit']);
const rowName = (index: number) => `R${index + 1}`;
const operationDraftRows = (operation: ExplorationOperation, width: number) =>
  Array.from({ length: operation.kind === 'swap' ? 2 : 1 }, () => Array.from({ length: width }, () => ''));

function describe(operation: ExplorationOperation): string {
  if (operation.kind === 'swap') return `Swap ${rowName(operation.target)} with ${rowName(operation.source ?? 0)}.`;
  if (operation.kind === 'scale') return `Multiply ${rowName(operation.target)} by ${operation.factor}.`;
  return `Add ${operation.factor} times ${rowName(operation.source ?? 0)} to ${rowName(operation.target)}.`;
}

function errorMessage(cause: unknown): string {
  if (cause instanceof RequestError) return cause.detail.message;
  return cause instanceof Error ? cause.message : 'The exact operation could not be completed.';
}

export function ExplorationPanel({ jobId, initialOperations = [], onChange, onValidationChange, disabled = false, savedPractice = null, onPracticeDraft, activity: controlledActivity, active = true, onActivityChange }: Props) {
  const root = useRef<HTMLElement>(null);
  const answerFocus = useRef(false);
  const diagnosticId = useId();
  const [localActivity, setLocalActivity] = useState<'explore' | 'practice'>('explore');
  const activity = controlledActivity ?? localActivity;
  function setActivity(next: 'explore' | 'practice') {
    if (controlledActivity === undefined) setLocalActivity(next);
    onActivityChange?.(next);
  }
  const [state, setState] = useState<ExplorationState | null>(null);
  const [preview, setPreview] = useState<ExplorationPreview | null>(null);
  const [practice, setPractice] = useState<PracticePreview | null>(null);
  const [answers, setAnswers] = useState<string[][]>([]);
  const [parkedPractice, setParkedPractice] = useState<{ revision: number; operation: ExplorationOperation; answers: string[][] } | null>(null);
  const [hintLevel, setHintLevel] = useState(0);
  const [hintText, setHintText] = useState('');
  const [arithmeticHint, setArithmeticHint] = useState<{ row: number; cells: string[] }[] | null>(null);
  const [diagnostics, setDiagnostics] = useState<PracticeDiagnostic[]>([]);
  const [selectedRow, setSelectedRow] = useState<number | null>(null);
  const [nextGoal, setNextGoal] = useState<NextGoal | null>(null);
  const [goalError, setGoalError] = useState('');
  const [goalAttempt, setGoalAttempt] = useState(0);
  const formTouched=useRef(false),suggestionInitialized=useRef(false);
  const [kind, setKind] = useState<ExplorationOperationKind>('scale');
  const [target, setTarget] = useState(0);
  const [source, setSource] = useState(1);
  const [factor, setFactor] = useState('');
  const [pending, setPending] = useState<'load' | 'preview' | 'apply' | 'undo' | 'refresh' | null>('load');
  const [error, setError] = useState('');
  const [replayRejected, setReplayRejected] = useState(false);
  const [ambiguous, setAmbiguous] = useState(false);
  const [notice, setNotice] = useState('');
  const [retryCount, setRetryCount] = useState(0);
  const requestSequence = useRef(0);
  const activeJob = useRef(jobId);
  const controller = useRef<AbortController | null>(null);
  const stateRef = useRef<ExplorationState | null>(state);
  const replaySnapshot = useRef({ jobId, operations: initialOperations.map(operation => ({ ...operation })) });
  if (replaySnapshot.current.jobId !== jobId) {
    replaySnapshot.current = { jobId, operations: initialOperations.map(operation => ({ ...operation })) };
  }
  stateRef.current = state;
  activeJob.current = jobId;

  const previousActivity = useRef({ activity, active });
  useEffect(() => {
    const previous = previousActivity.current;
    previousActivity.current = { activity, active };
    if (previous.active && (previous.activity !== activity || !active)) {
      leavePractice();
      setPreview(null);
    }
    // Switching the main workspace parks answers without restarting its branch.
  }, [activity, active]);

  useEffect(() => {
    if (!state) { setNextGoal(null); setGoalError(''); return; }
    const branchId = state.id;
    const revision = state.revision;
    const abort = new AbortController();
    setNextGoal(null); setGoalError('');
    request<NextGoal>(`/api/explorations/${encodeURIComponent(branchId)}/goal?revision=${revision}`, { signal: abort.signal }).then(goal => {
      if (abort.signal.aborted || stateRef.current?.id !== branchId || stateRef.current.revision !== revision) return;
      setNextGoal(goal);
    }).catch(cause => {
      if (abort.signal.aborted || stateRef.current?.id !== branchId || stateRef.current.revision !== revision) return;
      setGoalError(errorMessage(cause));
    });
    return () => abort.abort();
  }, [state?.id, state?.revision, goalAttempt]);

  useEffect(()=>{if(activity!=='practice'||!active||!nextGoal?.suggestion||formTouched.current||suggestionInitialized.current)return;const op=nextGoal.suggestion;setKind(op.kind);setTarget(op.target);if(op.source!==null)setSource(op.source);if(op.factor!==null)setFactor(op.factor);suggestionInitialized.current=true;},[nextGoal,activity,active]);

  useEffect(() => {
    if (!active || !practice || pending || !answerFocus.current) return;
    answerFocus.current = false;
    const fields = root.current;
    (fields?.querySelector<HTMLInputElement>('.practice-answer-grid input[aria-invalid="true"]')
      ?? fields?.querySelector<HTMLInputElement>('.practice-answer-grid input'))?.focus();
  }, [active, practice, pending, diagnostics]);

  function setBranch(next: ExplorationState | null) {
    stateRef.current = next;
    setState(next);
  }

  function beginCancelableRequest() {
    controller.current?.abort();
    const abort = new AbortController();
    controller.current = abort;
    return { abort, sequence: ++requestSequence.current };
  }

  useEffect(() => {
    const thisJob = jobId;formTouched.current=false;suggestionInitialized.current=false;
    const savedOperations = replaySnapshot.current.operations;
    const abort = new AbortController();
    controller.current?.abort();
    controller.current = abort;
    answerFocus.current = false;
    setBranch(null);
    setPreview(null);
    setPractice(null); setAnswers([]); setParkedPractice(null); setDiagnostics([]); setHintLevel(0); setHintText(''); setArithmeticHint(null); setSelectedRow(null);
    setError('');
    setNotice('');
    setReplayRejected(false);
    setAmbiguous(false);
    setPending('load');
    onValidationChange?.(false);

    explorationApi.create(thisJob, savedOperations, abort.signal).then(data => {
      if (abort.signal.aborted || activeJob.current !== thisJob) return;
      setBranch(data);
      setTarget(0);
      setSource(data.matrix.length > 1 ? 1 : 0);
      if (data.matrix.length === 1) setKind('scale');
      setPending(null);
      setNotice(savedOperations.length ? 'Your saved operations are restored.' : '');
      onChange(data.operations);
      onValidationChange?.(true);
    }).catch(cause => {
      if (abort.signal.aborted || activeJob.current !== thisJob) return;
      setPending(null);
      setError(errorMessage(cause));
      const code = cause instanceof RequestError ? cause.detail.code : '';
      if (savedOperations.length > 0 && invalidReplayCodes.has(code)) setReplayRejected(true);
      onValidationChange?.(false);
    });
    return () => { abort.abort(); controller.current?.abort(); };
    // Initial operations are a replay snapshot. Changes emitted by onChange must not restart the branch.
  }, [jobId, retryCount]);

  const rows = state?.matrix.length ?? 0;
  const busy = !active || disabled || pending !== null || !state || ambiguous;

  function buildOperation(): ExplorationOperation | null {
    const operation: ExplorationOperation = {
      kind,
      target,
      source: kind === 'scale' ? null : source,
      factor: kind === 'swap' ? null : factor.trim(),
    };
    if ((kind === 'replace' || kind === 'swap') && operation.source === operation.target) {
      setError('Choose different source and target rows.');
      return null;
    }
    if (kind !== 'swap' && !operation.factor) {
      setError('Enter an exact factor, such as −2, 3/4, or 0.5.');
      return null;
    }
    return operation;
  }

  async function requestPreview(dragOperation?: ExplorationOperation) {
    const current = stateRef.current;
    if (!current || busy) return;
    const operation = dragOperation ?? buildOperation();
    if (!operation) return;
    const thisJob = jobId;formTouched.current=false;suggestionInitialized.current=false;
    const request = beginCancelableRequest();
    setPending('preview'); setError(''); setNotice(''); setPreview(null);
    try {
      const data = await explorationApi.preview(current.id, current.revision, operation, request.abort.signal);
      if (request.abort.signal.aborted || request.sequence !== requestSequence.current || activeJob.current !== thisJob) return;
      setPreview(data);
    } catch (cause) {
      if (request.abort.signal.aborted || request.sequence !== requestSequence.current || activeJob.current !== thisJob) return;
      setError(errorMessage(cause));
      if (cause instanceof RequestError && cause.detail.code === 'exploration_missing') {
        setAmbiguous(true);
        onValidationChange?.(false);
      }
    } finally {
      if (request.sequence === requestSequence.current && activeJob.current === thisJob) setPending(null);
    }
  }

  async function startPractice(dragOperation?: ExplorationOperation, draftAnswers?: string[][]) {
    const current = stateRef.current;
    if (!current || busy) return;
    const operation = dragOperation ?? buildOperation();
    if (!operation) return;
    const thisJob = jobId;formTouched.current=false;suggestionInitialized.current=false;
    const request = beginCancelableRequest();
    const parkedAnswers = parkedPractice && parkedPractice.revision === current.revision
      && JSON.stringify(parkedPractice.operation) === JSON.stringify(operation) ? parkedPractice.answers : null;
    const restoredAnswers = draftAnswers ?? parkedAnswers;
    const initialAnswers = restoredAnswers ?? operationDraftRows(operation, current.matrix[0].length);
    setParkedPractice({ revision: current.revision, operation: { ...operation }, answers: initialAnswers.map(row => [...row]) });
    onPracticeDraft?.({ operation: { ...operation }, answers: initialAnswers.map(row => [...row]) });
    setPending('preview'); setError(''); setNotice(''); setPractice(null); setDiagnostics([]); setHintLevel(0); setHintText(''); setArithmeticHint(null);
    try {
      const data = await explorationApi.practicePreview(current.id, current.revision, operation, request.abort.signal);
      if (request.abort.signal.aborted || request.sequence !== requestSequence.current || activeJob.current !== thisJob) return;
      const candidateAnswers = restoredAnswers;
      if (candidateAnswers && (candidateAnswers.length !== data.affectedRows.length || candidateAnswers.some(row => row.length !== data.columnCount))) {
        setError('The saved practice draft does not match this goal. Its raw answers remain saved so you can recover or edit them.');
        return;
      }
      answerFocus.current = true;
      setPractice(data);
      const nextAnswers = candidateAnswers ?? data.affectedRows.map(() => Array.from({ length: data.columnCount }, () => ''));
      setAnswers(nextAnswers);
      onPracticeDraft?.({ operation: { ...data.operation }, answers: nextAnswers.map(row => [...row]) });
      setParkedPractice(null);
    } catch (cause) {
      if (request.abort.signal.aborted || request.sequence !== requestSequence.current || activeJob.current !== thisJob) return;
      setError(errorMessage(cause));
    } finally {
      if (request.sequence === requestSequence.current && activeJob.current === thisJob) setPending(null);
    }
  }

  async function submitPractice() {
    const current = stateRef.current;
    if (!current || !practice || busy) return;
    const thisJob = jobId;formTouched.current=false;suggestionInitialized.current=false;
    setPending('apply'); setError(''); setDiagnostics([]); setNotice('');
    try {
      const result = await explorationApi.practiceSubmit(current.id, practice.revision, practice.token, answers, controller.current?.signal);
      if (activeJob.current !== thisJob) return;
      setDiagnostics(result.diagnostics);
      if (result.correct && result.state) {
        setBranch(result.state); onChange(result.state.operations);
        setPractice(null); setAnswers([]); setParkedPractice(null); setArithmeticHint(null); setHintText('');
        onPracticeDraft?.(null);
        setNotice(result.noProgress
          ? 'Correct, but this operation left every entry unchanged, so it made no progress toward the inverse.'
          : result.state.complete ? 'Correct. The exact service verified the inverse.' : 'Correct. Your exact row operation was accepted across every column.');
      } else {
        answerFocus.current = true;
        setNotice('Some entries need another look. Your answers are still here, and the accepted matrix has not changed.');
      }
    } catch (cause) {
      if (activeJob.current !== thisJob) return;
      setError(errorMessage(cause));
      // A lost submission response may hide an accepted operation. Keep the
      // raw draft, but require the server's current state before another change.
      setAmbiguous(true);
      onValidationChange?.(false);
    } finally {
      if (activeJob.current === thisJob) setPending(null);
    }
  }

  async function requestHint(level: 1 | 2 | 3) {
    const current = stateRef.current;
    if (!current || !practice || busy || level > hintLevel + 1) return;
    const thisJob = jobId;formTouched.current=false;suggestionInitialized.current=false;
    const request = beginCancelableRequest();
    setPending('preview'); setError('');
    try {
      const result = await explorationApi.practiceHint(current.id, practice.revision, practice.token, level, request.abort.signal);
      if (request.abort.signal.aborted || request.sequence !== requestSequence.current || activeJob.current !== thisJob) return;
      setHintLevel(level); setHintText(result.text);
      if (level === 3) setArithmeticHint(result.arithmetic ?? null);
    } catch (cause) {
      if (request.abort.signal.aborted || request.sequence !== requestSequence.current || activeJob.current !== thisJob) return;
      setError(errorMessage(cause));
    } finally {
      if (request.sequence === requestSequence.current && activeJob.current === thisJob) setPending(null);
    }
  }

  function cancelPractice() {
    answerFocus.current = false;
    controller.current?.abort();
    controller.current = new AbortController();
    requestSequence.current += 1;
    setPending(null);
    setPractice(null); setAnswers([]); setParkedPractice(null); setDiagnostics([]); setHintLevel(0); setHintText(''); setArithmeticHint(null);
    onPracticeDraft?.(null);
    setNotice('Practice cancelled. The accepted learner matrix is unchanged.');
  }

  function leavePractice() {
    answerFocus.current = false;
    // Mutations must finish before their exact state is adopted or refreshed.
    // Only speculative previews and hints can be safely cancelled here.
    if (pending === 'preview' || pending === null) {
      controller.current?.abort();
      controller.current = new AbortController();
      requestSequence.current += 1;
      setPending(null);
    }
    if (practice) setParkedPractice({ revision: practice.revision, operation: { ...practice.operation }, answers: answers.map(row => [...row]) });
    setPractice(null); setDiagnostics([]); setHintLevel(0); setHintText(''); setArithmeticHint(null);
  }

  function updatePracticeAnswer(answerRow: number, column: number, value: string) {
    const nextAnswers = answers.map((values, index) => index === answerRow ? values.map((cellValue, cell) => cell === column ? value : cellValue) : [...values]);
    setAnswers(nextAnswers);
    if (practice) onPracticeDraft?.({ operation: { ...practice.operation }, answers: nextAnswers.map(row => [...row]) });
    setDiagnostics(current => current.filter(item => !(item.row === practice?.affectedRows[answerRow] && item.column === column)));
  }

  function restoreSavedPractice() {
    const draft = parkedPractice ?? savedPractice;
    if (!draft || !state || practice || busy) return;
    if (parkedPractice && parkedPractice.revision !== state.revision) {
      setError('The matrix changed while this draft was saved. Your raw entries are preserved; choose a new operation before checking them.');
      return;
    }
    setKind(draft.operation.kind); setTarget(draft.operation.target);
    if (draft.operation.source !== null) setSource(draft.operation.source);
    if (draft.operation.factor !== null) setFactor(draft.operation.factor);
    setActivity('practice');
    void startPractice(draft.operation, draft.answers);
  }

  function useSuggestedOperation() {
    if (!nextGoal?.suggestion || busy) return;
    if (practice) leavePractice();
    const operation = nextGoal.suggestion;
    setKind(operation.kind); setTarget(operation.target);
    if (operation.source !== null) setSource(operation.source);
    if (operation.factor !== null) setFactor(operation.factor);
    setSelectedRow(null); setPreview(null); setError('');
    setNotice('Suggested operation selected. Preview or start practice when you are ready.');
  }

  function chooseRow(row: number) {
    setSelectedRow(row);
    if (kind === 'scale') setTarget(row);
    else if (selectedRow === null) setSource(row);
    else if (selectedRow !== row) { setSource(selectedRow); setTarget(row); }
    else setTarget(row);
    setPreview(null); setError('');
  }

  function onRowDrop(targetRow: number) {
    if (selectedRow === null || selectedRow === targetRow) return;
    const dragged = selectedRow;
    setSource(dragged); setTarget(targetRow); setPreview(null);
    const operation: ExplorationOperation = { kind, target: targetRow, source: kind === 'scale' ? null : dragged, factor: kind === 'swap' ? null : factor.trim() };
    if (kind !== 'swap' && !operation.factor) { setError('Enter an exact factor before dropping a row.'); return; }
    if (activity === 'practice') void startPractice(operation); else void requestPreview(operation);
  }

  async function applyPreview() {
    const current = stateRef.current;
    if (!current || !preview || busy) return;
    const thisJob = jobId;formTouched.current=false;suggestionInitialized.current=false;
    setPending('apply'); setError(''); setNotice('');
    try {
      const data = await explorationApi.apply(current.id, current.revision, preview.token, controller.current?.signal);
      if (activeJob.current !== thisJob) return;
      setBranch(data); setPreview(null); setPending(null);
      onChange(data.operations);
      setNotice(preview.noProgress
        ? 'Operation accepted, but every entry stayed the same. The learner path made no progress toward the inverse.'
        : data.complete
        ? 'The learner path reached the identity and the inverse was verified in both multiplication orders.'
        : 'Operation applied to every column of the augmented matrix.');
    } catch (cause) {
      if (activeJob.current !== thisJob) return;
      setError(errorMessage(cause));
      setAmbiguous(true);
      onValidationChange?.(false);
    } finally {
      if (activeJob.current === thisJob) setPending(null);
    }
  }

  async function undoLast() {
    const current = stateRef.current;
    if (!current || current.operations.length === 0 || busy) return;
    const thisJob = jobId;formTouched.current=false;suggestionInitialized.current=false;
    setPending('undo'); setError(''); setNotice(''); setPreview(null);
    try {
      const data = await explorationApi.undo(current.id, current.revision, controller.current?.signal);
      if (activeJob.current !== thisJob) return;
      setBranch(data); onChange(data.operations);
      setNotice('Last learner operation undone.');
    } catch (cause) {
      if (activeJob.current !== thisJob) return;
      setError(errorMessage(cause));
      setAmbiguous(true);
      onValidationChange?.(false);
    } finally {
      if (activeJob.current === thisJob) setPending(null);
    }
  }

  async function discardInvalidHistory() {
    if (!replayRejected || pending || disabled) return;
    const thisJob = jobId;formTouched.current=false;suggestionInitialized.current=false;
    setPending('load'); setError(''); setNotice(''); setReplayRejected(false);
    try {
      const data = await explorationApi.create(thisJob, [], controller.current?.signal);
      if (activeJob.current !== thisJob) return;
      setBranch(data); setPreview(null); setPending(null); setAmbiguous(false);
      onChange([]); onValidationChange?.(true);
      setNotice('Saved learner history was discarded. A fresh learner path is ready.');
    } catch (cause) {
      if (activeJob.current !== thisJob) return;
      setError(errorMessage(cause)); setPending(null); setReplayRejected(true); onValidationChange?.(false);
    }
  }

  async function refreshPath() {
    const current = stateRef.current;
    if (!current || !ambiguous || pending || disabled) return;
    const thisJob = jobId;formTouched.current=false;suggestionInitialized.current=false;
    setPending('refresh'); setError(''); setNotice('');
    try {
      let data: ExplorationState;
      let recreated = false;
      try {
        data = await explorationApi.state(current.id, controller.current?.signal);
      } catch (cause) {
        if (!(cause instanceof RequestError) || cause.detail.code !== 'exploration_missing') throw cause;
        // The process-local branch expired. Rebuild from the last confirmed operation list.
        data = await explorationApi.create(thisJob, current.operations, controller.current?.signal);
        recreated = true;
      }
      if (activeJob.current !== thisJob) return;
      setBranch(data); setPreview(null); setAmbiguous(false); setReplayRejected(false);
      onChange(data.operations); onValidationChange?.(true);
      setNotice(recreated
        ? 'The learner branch had expired and was rebuilt by replaying the last confirmed operations.'
        : 'Learner path refreshed from the exact service state.');
    } catch (cause) {
      if (activeJob.current !== thisJob) return;
      setError(errorMessage(cause));
      onValidationChange?.(false);
    } finally {
      if (activeJob.current === thisJob) setPending(null);
    }
  }

  const rowOptions = Array.from({ length: rows }, (_, index) => <option key={index} value={index}>{rowName(index)}</option>);

  return <section ref={root} className={`exploration-panel activity-${activity}`} hidden={!active} aria-labelledby="exploration-heading">
    <div className="exploration-heading-row">
      <div><h2 id="exploration-heading">{activity === 'practice' ? 'Predict a row operation' : 'Try a row operation'}</h2><p className="exploration-intro">{activity === 'practice' ? 'Choose an operation, then predict the changed entries in both blocks.' : 'Choose an operation and preview its effect before applying it.'}</p></div>
    </div>

    {pending === 'load' && <p className="exploration-status" role="status">Replaying and verifying learner operations…</p>}
    {error && <p className="exploration-error" role="alert">{error}</p>}
    {!state && error && !replayRejected && <div className="exploration-replay-actions"><p>Saved operations are preserved. Retry will replay and verify them again.</p><button type="button" className="button button-secondary" onClick={() => { setError(''); setRetryCount(value => value + 1); }} disabled={disabled || pending !== null}>Retry saved learner history</button></div>}
    {replayRejected && <div className="exploration-replay-actions"><p>The saved learner history could not be verified, so it has not been adopted. You can retry it or explicitly discard it.</p><div className="exploration-actions"><button type="button" className="button button-secondary" onClick={() => { setError(''); setReplayRejected(false); setRetryCount(value => value + 1); }} disabled={disabled || pending !== null}>Retry saved history</button><button type="button" className="button button-secondary" onClick={() => void discardInvalidHistory()} disabled={disabled || pending !== null}>Discard learner history and start fresh</button></div></div>}
    {ambiguous && <div className="exploration-replay-actions" role="group" aria-label="Resolve learner path state"><p>The server may have completed that change. Saved history is paused until its current state is refreshed.</p><button type="button" className="button button-secondary" onClick={() => void refreshPath()} disabled={disabled || pending !== null}>{pending === 'refresh' ? 'Refreshing…' : 'Refresh learner path'}</button></div>}
    {notice && !(practice && diagnostics.length > 0 && notice === 'Some entries need another look. Your answers are still here, and the accepted matrix has not changed.') && <p className="exploration-status" role="status">{notice}</p>}

    {state && <>
      {controlledActivity === undefined && <div className="exploration-activities" role="group" aria-label="Choose how to work">
        <button type="button" aria-pressed={activity === 'explore'} className={activity === 'explore' ? 'is-active' : ''} onClick={() => { if (activity === 'practice') leavePractice(); setActivity('explore'); }} disabled={pending === 'apply' || disabled}>Explore <span>Preview, apply, and undo</span></button>
        <button type="button" aria-pressed={activity === 'practice'} className={activity === 'practice' ? 'is-active' : ''} onClick={() => { if (activity !== 'practice') { leavePractice(); setPreview(null); setActivity('practice'); } }} disabled={pending === 'apply' || disabled}>Practice <span>Predict every affected entry</span></button>
      </div>}
      <div className={`exploration-math-workspace${rows > 4 ? ' is-wide-matrix' : ''}`}>
      <div className="exploration-current">
        <div className="exploration-current-heading"><div><h3>Current [A | I]</h3><p className={state.operations.length===0?'visually-hidden':undefined}>{state.operations.length} {state.operations.length === 1 ? 'operation' : 'operations'} applied</p></div>{state.complete && <span className="exploration-complete">Verified inverse</span>}</div>
        <MatrixView matrix={state.matrix} label="Learner matrix [A | I]" split={state.matrix.length} animate={false}/>
        {!practice && <details className="exploration-row-tools"><summary>Select rows on the matrix</summary><div className="exploration-row-picks" role="group" aria-label="Select or drag a row">
          <span>Rows</span>{Array.from({ length: rows }, (_, index) => <button type="button" key={index} draggable={!busy && !practice} aria-pressed={selectedRow === index} onClick={() => chooseRow(index)} onDragStart={() => setSelectedRow(index)} onDragOver={event => event.preventDefault()} onDrop={event => { event.preventDefault(); onRowDrop(index); }} disabled={busy || Boolean(practice)} title="Click to select; drag onto a target row to preview">{rowName(index)}{target === index ? ' · target' : source === index && kind !== 'scale' ? ' · source' : ''}</button>)}
          <span className="exploration-field-note">Select source, then target. You can also drag a row onto another.</span>
        </div></details>}
      </div>

      <div className="exploration-working">
      <div className="exploration-next-goal" aria-live="polite">
        <div><h3>{state.complete ? 'Inverse verified' : nextGoal?.status === 'identity_reached' ? 'Goal reached' : nextGoal?.status === 'singular' ? 'Inverse goal unavailable' : 'Next goal'}</h3>
          {state.complete ? <p>A is now I. Both inverse products have been verified exactly. Choose Solve to see X = A⁻¹B.</p> : nextGoal ? <><p>{nextGoal.text}</p>{nextGoal.status === 'singular' && <p className="exploration-goal-note">This input has no inverse. You can continue exploring legal row operations or classify the original system from the main workspace.</p>}</> : goalError ? <p className="exploration-goal-error">The next goal couldn’t be loaded. You can still choose an operation yourself.</p> : <p>Checking the accepted matrix for its next objective…</p>}
        </div>
        {goalError && !state.complete && <button type="button" className="button button-secondary" disabled={busy} onClick={()=>setGoalAttempt(value=>value+1)}>Retry next goal</button>}
        {!practice && nextGoal?.suggestion && <button type="button" className="button button-secondary" onClick={useSuggestedOperation} disabled={busy}>Use suggested operation</button>}
      </div>

      {!practice && <fieldset className="exploration-controls" disabled={busy}>
        <legend>Row operation</legend>
        <div className="exploration-fields">
          <label>Operation<select aria-label="Operation" value={kind} onChange={event => { formTouched.current=true;setKind(event.target.value as ExplorationOperationKind); setError(''); setPreview(null); }}>
            <option value="swap">Swap rows</option><option value="scale">Scale a row</option><option value="replace">Add a row multiple</option>
          </select></label>
          <label>Target row<select aria-label="Target row" value={target} onChange={event => { formTouched.current=true;setTarget(Number(event.target.value)); setError(''); setPreview(null); }}>{rowOptions}</select></label>
          {kind !== 'scale' && <label>Source row<select aria-label="Source row" value={source} onChange={event => { formTouched.current=true;setSource(Number(event.target.value)); setError(''); setPreview(null); }}>{rowOptions}</select></label>}
          {kind !== 'swap' && <label>Exact factor<input aria-label="Exact factor" inputMode="text" autoComplete="off" spellCheck={false} maxLength={256} value={factor} placeholder="e.g. −2 or 3/4" aria-describedby="exploration-factor-note" onChange={event => { formTouched.current=true;setFactor(event.target.value); setError(''); setPreview(null); }}/><span id="exploration-factor-note" className="exploration-field-note">Use a fraction or decimal. The factor cannot be zero.</span></label>}
        </div>
        <div className="exploration-actions">
          <button type="button" className="button button-primary" onClick={() => activity === 'practice' ? void startPractice() : void requestPreview()} disabled={busy || rows === 0}>{pending === 'preview' ? 'Checking…' : activity === 'practice' ? 'Start this operation' : 'Preview change'}</button>
          <button type="button" className="button button-secondary" onClick={() => void undoLast()} disabled={busy || Boolean(practice) || state.operations.length === 0}>Undo last</button>
        </div>
      </fieldset>}

      {activity === 'practice' && (parkedPractice || savedPractice) && !practice && <div className="exploration-saved-practice"><p>Your unfinished entries are saved. Restore them to continue this operation.</p><button type="button" className="button button-secondary" onClick={restoreSavedPractice} disabled={busy}>Restore unfinished practice</button></div>}

      {activity === 'practice' && practice && <div className="exploration-practice" aria-labelledby="practice-heading">
        <div className="exploration-preview-heading"><div><h3 id="practice-heading" className="visually-hidden">Your result</h3><p>{practice.description} Fill every column, including the right block.</p>{practice.noProgress && <p className="exploration-goal-note">This operation leaves the matrix unchanged. A correct answer will be accepted and reported as no progress.</p>}</div></div>
        {practice.affectedRows.map((row, answerRow) => <fieldset className="practice-answer-row" key={row} disabled={busy}>
          <legend>{rowName(row)} after the operation</legend><div className="practice-answer-scroll" role="region" aria-label={`${rowName(row)} answer columns; scroll horizontally to enter every value`} tabIndex={0}><div className="practice-answer-grid" style={{ gridTemplateColumns: `repeat(${practice.columnCount}, minmax(4.5rem, 1fr))` }}>{Array.from({ length: practice.columnCount }, (_, column) => {
            const mistake = diagnostics.some(item => item.row === row && item.column === column);
            return <label key={column} className={`${mistake ? 'has-error' : ''} ${column === practice.columnCount / 2 ? 'practice-block-divider' : ''}`}><span>{column < practice.columnCount / 2 ? `A · ${column + 1}` : `I · ${column - practice.columnCount / 2 + 1}`}</span><input aria-label={`${rowName(row)}, column ${column + 1}`} aria-invalid={mistake} aria-describedby={mistake ? `${diagnosticId}-${row}-${column}` : undefined} inputMode="text" autoComplete="off" spellCheck={false} maxLength={256} value={answers[answerRow]?.[column] ?? ''} onChange={event => updatePracticeAnswer(answerRow, column, event.target.value)}/></label>;
          })}</div></div>
        </fieldset>)}
        {diagnostics.length > 0 && <div className="practice-feedback" role="status"><strong>{diagnostics.length} {diagnostics.length === 1 ? 'entry needs' : 'entries need'} correction.</strong><p>Your entries are preserved; the accepted matrix is unchanged.</p><ul>{diagnostics.map(item => <li id={`${diagnosticId}-${item.row}-${item.column}`} key={`${item.row}-${item.column}`}>{rowName(item.row)}, column {item.column + 1}: {item.category === 'sign' ? 'check the sign' : item.category === 'identity_block_unchanged' ? 'remember to update the identity block too' : item.category === 'invalid_number' ? 'enter a valid exact number' : 'check this value'}</li>)}</ul></div>}
        <div className="exploration-actions"><button type="button" className="button button-primary" onClick={() => void submitPractice()} disabled={busy}>{pending === 'apply' ? 'Checking answers…' : 'Check all entries'}</button><button type="button" className="button button-secondary" onClick={cancelPractice} disabled={disabled || pending === 'apply'}>Cancel practice</button></div>

      </div>}

      {activity === 'explore' && preview && <div className="exploration-preview" aria-labelledby="exploration-preview-heading">
        <div className="exploration-preview-heading"><div><h3 id="exploration-preview-heading">{preview.description}</h3>{preview.noProgress && <p className="exploration-goal-note">This exact operation leaves every matrix entry unchanged.</p>}</div><span>Nothing has been applied yet</span></div>
        <div className="exploration-preview-matrices">
          <MatrixView matrix={preview.after} label="After the learner operation" split={state.matrix.length} animate={false}/>
        </div>
        <div className="exploration-actions"><button type="button" className="button button-primary" onClick={() => void applyPreview()} disabled={busy}>{pending === 'apply' ? 'Applying…' : 'Apply operation'}</button><button type="button" className="button button-secondary" onClick={() => { setPreview(null); setError(''); setNotice('Preview cancelled; the learner matrix is unchanged.'); }} disabled={busy}>Cancel</button></div>
      </div>}

      {activity === 'practice' && practice && <details className="exploration-guidance">
        <summary>Hints for this operation</summary>


        <div className="practice-hints"><div className="exploration-actions"><button type="button" className="button button-secondary" onClick={()=>void requestHint(hintLevel===0?1:hintLevel===1?2:3)} disabled={busy||hintLevel>=3}>{hintLevel===0?'Why this step?':hintLevel===1?'Which operation?':hintLevel===2?'Show the arithmetic':'All hints shown'}</button>{hintLevel>0&&<span className="exploration-field-note">Hint {hintLevel} of 3</span>}</div>
          {hintText && <p role="status">{hintText}</p>}{arithmeticHint && <div className="practice-arithmetic" aria-label="Revealed exact arithmetic">{arithmeticHint.map(row => <div key={row.row}><strong>{rowName(row.row)}</strong><ol>{row.cells.map((cell, index) => <li key={index}><span>Column {index + 1}:</span> {cell}</li>)}</ol></div>)}</div>}
        </div>
      </details>}
      </div>
      </div>

      {state.operations.length > 0 && <details className="exploration-history"><summary>Learner operation history <span>{state.operations.length}</span></summary><ol>{state.operations.map((operation, index) => <li key={`${index}-${operation.kind}-${operation.target}`}>{describe(operation)}</li>)}</ol></details>}
      {state.complete && <p className="exploration-proof-note">The service confirmed the left block is the identity and both products with the original matrix equal the identity.</p>}
    </>}
  </section>;
}
