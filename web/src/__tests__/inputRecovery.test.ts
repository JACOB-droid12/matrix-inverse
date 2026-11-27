import { describe, expect, it, vi } from 'vitest';
import { EditorHistory, gridDraft } from '../inputDraft';
import { defaults, parseSession, readRecoveryFailure, storeDraft } from '../persistence';
import { emptyStudyRecord } from '../notebook';
import type { EditorSnapshot } from '../inputDraft';
import type { Problem, WebSession } from '../contracts';

const original: Problem = {
  a: [['2', '1'], ['1', '3']],
  b: ['5', '7'],
  labels: ['x₁', 'x₂'],
};

const generated: Problem = {
  a: [['3', '-2'], ['1/2', '4']],
  b: ['11', '9/2'],
  labels: ['x₁', 'x₂'],
};

function session(overrides: Partial<WebSession> = {}): WebSession {
  return {
    format: 'matrix-inverse-web',
    version: 5,
    problem: original,
    preferences: { ...defaults },
    position: { stage: 1, cursor: 0 },
    exploration: { operations: [] },
    lessonId: null,
    input: gridDraft(original),
    study: emptyStudyRecord(),
    ...overrides,
  };
}

describe('input recovery', () => {
  it('undoes a generated example back to the exact unfinished equation draft', () => {
    const previous: EditorSnapshot = {
      problem: original,
      input: {
        mode: 'equations',
        source: ' 2x + y = 5\nx + 3y = ?',
        variables: ['x', 'y'],
        recipe: null,
      },
    };
    const history = new EditorHistory({ problem: original, input: gridDraft(original) });
    history.update(previous, 'equation-typing');

    const recipe = {
      version: 1,
      algorithm: 'exact-test-generator',
      seed: 'saved-seed-17',
      options: { size: 2, type: 'unique', number_style: 'fraction', difficulty: 'beginner', seed: 'saved-seed-17' },
    };
    const applied: EditorSnapshot = {
      problem: generated,
      input: { ...gridDraft(generated), mode: 'equations', recipe },
    };
    history.update(applied);

    expect(history.undo()).toEqual(previous);
    expect(history.redo()).toEqual(applied);
  });

  it('restores bounded editor history only when its current snapshot matches the recovered session', () => {
    const before: EditorSnapshot = {
      problem: original,
      input: { mode: 'equations', source: 'x + y = 5\nx + 3y = 7', variables: ['x', 'y'], recipe: null },
    };
    const present: EditorSnapshot = {
      problem: generated,
      input: { ...gridDraft(generated), recipe: { seed: 'repeatable' } },
    };
    const history = new EditorHistory(before);
    history.update(present);
    const saved = history.persistenceSnapshot();
    const restored = EditorHistory.restore(saved, present);

    expect(restored.undo()).toEqual(before);
    expect(EditorHistory.restore(saved, before).canUndo).toBe(false);
    expect(EditorHistory.restore({ ...saved, future: [{ ...before, extra: true }] }, present).canUndo).toBe(false);
  });

  it('keeps a parsed equation system aligned with the present snapshot without losing the raw source undo point', () => {
    const initial: EditorSnapshot = { problem: original, input: gridDraft(original) };
    const typed: EditorSnapshot = {
      problem: original,
      input: { mode: 'equations', source: ' 3x - 2y = 11\n(1/2)x + 4y = 9/2', variables: ['x', 'y'], recipe: null },
    };
    const committed: EditorSnapshot = { ...typed, problem: generated };
    const history = new EditorHistory(initial);
    history.update(typed, 'equation-typing');
    history.commit();
    history.replacePresentProblem(generated);

    const snapshot = history.persistenceSnapshot();
    expect(snapshot.present).toEqual(committed);
    const restored = EditorHistory.restore(snapshot, committed);
    expect(restored.undo()).toEqual(initial);
    expect(restored.redo()).toEqual(committed);
  });

  it('round-trips a v5 session with equation source, generator recipe, and study record', () => {
    const source = session({
      input: {
        mode: 'equations',
        source: 'x + y = 5\nx + 3y = 7',
        variables: ['x', 'y'],
        recipe: { version: 1, algorithm: 'exact-test-generator', seed: 'seed-5', options: { size: 2 } },
      },
      study: {
        ...emptyStudyRecord(),
        name: 'Recovery check',
        notes: 'Keep this note.',
        bookmarks: [{ id: 'mark-1', cursor: 2, note: 'resume here' }],
      },
    });
    const recovered = parseSession(JSON.stringify(source));

    expect(recovered).toEqual(source);
  });

  it('rejects a corrupt v5 saved input draft rather than restoring it partially', () => {
    const corrupt = session({
      input: { mode: 'equations', source: 'x = 1', variables: ['x', 'x'], recipe: null },
    });
    expect(() => parseSession(JSON.stringify(corrupt))).toThrow('The saved input draft is invalid.');
  });
});

 describe('bounded recovery storage',()=>{
  it('protects unreadable recovery text for an explicit download',()=>{
    vi.stubGlobal('localStorage',{getItem:()=>'{broken recovery',setItem:vi.fn()});
    try{expect(readRecoveryFailure()?.raw).toBe('{broken recovery');expect(readRecoveryFailure()?.error).toBeTruthy();}finally{vi.unstubAllGlobals();}
  });
  it('refuses a session beyond the portable size limit before replacing the old draft',()=>{
    const write=vi.fn();vi.stubGlobal('localStorage',{getItem:()=>null,setItem:write});
    const value=session();value.study!.branches=Array.from({length:20},(_,i)=>({id:`branch-${i}`,name:'Large saved branch',origin:128,operations:Array.from({length:128},()=>({kind:'scale' as const,target:0,source:null,factor:'1'.repeat(256)}))}));
    try{expect(storeDraft(value)).toBe(false);expect(write).not.toHaveBeenCalled();}finally{vi.unstubAllGlobals();}
  });
});
