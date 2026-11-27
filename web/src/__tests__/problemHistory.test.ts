import { describe, expect, it } from 'vitest';
import { ProblemHistory } from '../problemHistory';
import type { Problem } from '../contracts';

const initial: Problem = { a: [['1', '2'], ['3', '4']], b: ['5', '6'], labels: ['x₁', 'x₂'] };

describe('ProblemHistory', () => {
  it('coalesces contiguous input edits with the same group until commit', () => {
    const history = new ProblemHistory(initial);
    history.update({ ...initial, a: [['12', '2'], ['3', '4']] }, 'cell-0-0');
    history.update({ ...initial, a: [['123', '2'], ['3', '4']] }, 'cell-0-0');
    expect(history.undo()?.a[0][0]).toBe('1');
    expect(history.redo()?.a[0][0]).toBe('123');

    history.update({ ...initial, a: [['1234', '2'], ['3', '4']] }, 'cell-0-0');
    history.commit();
    history.update({ ...initial, a: [['12345', '2'], ['3', '4']] }, 'cell-0-0');
    expect(history.undo()?.a[0][0]).toBe('1234');
  });

  it('records resize, example selection, and whole paste as one transaction each', () => {
    const history = new ProblemHistory(initial);
    const resized: Problem = { a: [['1']], b: [''], labels: ['x'] };
    history.update(resized);
    expect(history.undo()).toEqual(initial);
    expect(history.redo()).toEqual(resized);
    history.update({ a: [['2']], b: ['9'], labels: ['u'] });
    expect(history.undo()).toEqual(resized);
    const pasted: Problem = { a: [['1/2', 'bad'], ['', '4']], b: ['3', ''], labels: ['α', 'β'] };
    history.update(pasted);
    expect(history.undo()).toEqual(resized);
  });

  it('preserves blank and invalid raw values and isolates all snapshots deeply', () => {
    const source: Problem = { a: [['', 'not-a-number']], b: ['?'], labels: [''] };
    const history = new ProblemHistory(source);
    source.a[0][1] = 'changed outside';
    const next: Problem = { a: [['', 'also invalid']], b: [''], labels: ['x'] };
    history.update(next);
    next.a[0][1] = 'mutated after update';
    const undone = history.undo()!;
    expect(undone).toEqual({ a: [['', 'not-a-number']], b: ['?'], labels: [''] });
    undone.a[0][1] = 'mutated returned value';
    expect(history.redo()?.a[0][1]).toBe('also invalid');
  });

  it('ignores no-ops, clears redo on a new edit, and caps history at 100 transactions', () => {
    const history = new ProblemHistory(initial);
    history.update(initial);
    expect(history.canUndo).toBe(false);
    for (let i = 1; i <= 105; i++) history.update({ a: [[String(i)]], b: [''], labels: ['x'] });
    for (let i = 0; i < 100; i++) expect(history.undo()).not.toBeNull();
    expect(history.undo()).toBeNull();
    expect(history.canUndo).toBe(false);
    history.redo();
    history.update({ a: [['branch']], b: [''], labels: ['x'] });
    expect(history.canRedo).toBe(false);
    expect(history.redo()).toBeNull();
  });

  it('trims the oldest snapshots to stay within the serialized 8 MiB budget', () => {
    const history = new ProblemHistory({ a: [['']], b: [''], labels: ['x'] });
    for (let i = 0; i < 6; i++) {
      const payload = String(i).repeat(1_600_000);
      history.update({ a: [[payload]], b: [''], labels: ['x'] });
    }
    let undoCount = 0;
    while (history.undo()) undoCount++;
    expect(undoCount).toBeGreaterThan(0);
    expect(undoCount).toBeLessThan(6);
  });

  it('round-trips an isolated persistence snapshot and rejects malformed or mismatched history', () => {
    const history = new ProblemHistory(initial);
    const second = { a: [['2']], b: [''], labels: ['u'] };
    history.update(second);
    const snapshot = history.snapshot();
    const restored = ProblemHistory.restore(snapshot, second);
    expect(restored.undo()).toEqual(initial);
    snapshot.present.a[0][0] = 'corrupted external copy';
    expect(history.undo()).toEqual(initial);
    expect(ProblemHistory.restore(snapshot, second).canUndo).toBe(false);
    expect(ProblemHistory.restore({ past: [], present: second, future: [], extra: true }, second).canUndo).toBe(false);
    expect(ProblemHistory.restore({ past: [{ a: [['bad']], b: [], labels: [] }], present: second, future: [] }, second).canUndo).toBe(false);
  });

  it('bounds persisted history without mutating in-memory undo or redo states', () => {
    const history = new ProblemHistory({ a: [['']], b: [''], labels: ['x'] });
    for (let i = 0; i < 6; i++) history.update({ a: [[String(i).repeat(300_000)]], b: [''], labels: ['x'] });
    const before = history.snapshot();
    const persisted = history.persistenceSnapshot(1_000_000);
    expect(new TextEncoder().encode(JSON.stringify(persisted)).byteLength).toBeLessThanOrEqual(1_000_000);
    expect(history.snapshot()).toEqual(before);
  });
});
