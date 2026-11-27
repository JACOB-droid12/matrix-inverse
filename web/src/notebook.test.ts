import { describe, expect, it } from 'vitest';
import type { LearnerOperation, Problem } from './contracts';
import { addBookmark, addStudyBranch, editBookmark, emptyStudyRecord, learnerWorkingText, removeBookmark, removeStudyBranch } from './notebook';

const problem: Problem = { a: [['1/3', 'bad'], ['0', '2']], b: ['?', '4'], labels: ['x', 'y'] };
const operations: LearnerOperation[] = [
  { kind: 'replace', target: 1, source: 0, factor: '-2' },
  { kind: 'scale', target: 0, source: null, factor: '3' },
];

describe('learner notebook records', () => {
  it('adds stable bookmarks, edits notes, seeks by cursor, and removes by ID', () => {
    const study = addBookmark(emptyStudyRecord(), 4, 'Check the sign', () => 'bookmark-a');
    expect(study.bookmarks).toEqual([{ id: 'bookmark-a', cursor: 4, note: 'Check the sign' }]);
    const edited = editBookmark(study, 'bookmark-a', { note: 'Compare both blocks' });
    expect(edited.bookmarks[0]).toEqual({ id: 'bookmark-a', cursor: 4, note: 'Compare both blocks' });
    expect(removeBookmark(edited, 'bookmark-a').bookmarks).toEqual([]);
    expect(study.bookmarks[0].note).toBe('Check the sign');
  });

  it('stores an isolated named branch snapshot and removes it without mutating the parent path', () => {
    const source = structuredClone(operations.slice(0, 1));
    const saved = addStudyBranch(emptyStudyRecord(), 'Alternate pivot', source, 1, () => 'branch-a');
    source[0].factor = '999';
    expect(saved.branches[0]).toEqual({ id: 'branch-a', name: 'Alternate pivot', operations: [operations[0]], origin: 1 });
    expect(saved.branches[0].operations).not.toBe(source);
    expect(removeStudyBranch(saved, 'branch-a').branches).toEqual([]);
    expect(saved.branches).toHaveLength(1);
  });

  it('bounds names, cursor and note lengths', () => {
    expect(() => addBookmark(emptyStudyRecord(), -1)).toThrow(RangeError);
    expect(() => addBookmark(emptyStudyRecord(), 0, 'n'.repeat(1001))).toThrow(RangeError);
    expect(() => addStudyBranch(emptyStudyRecord(), ' ', [], 0, () => 'id')).toThrow(RangeError);
    expect(() => addStudyBranch(emptyStudyRecord(), 'Valid', [], 1.5, () => 'id')).toThrow(RangeError);
  });

  it('exports raw input and verified learner steps, but never presents unverified operations as proof', () => {
    const study = addBookmark({ ...emptyStudyRecord(), name: 'Linear study', notes: 'Check row two.' }, 1, 'Return here', () => 'bookmark-a');
    const verified = learnerWorkingText(problem, study, operations, true, { includeNotes: true, includeBookmarks: true });
    expect(verified).toContain('1/3  bad  |  ?');
    expect(verified).toContain('1. Add -2 times R1 to R2.');
    expect(verified).toContain('Check row two.');
    expect(verified).toContain('Step 1 — Return here');

    const pending = learnerWorkingText(problem, study, operations, false, { includeNotes: false, includeBookmarks: false });
    expect(pending).toContain('pending exact verification');
    expect(pending).not.toContain('Add -2 times');
    expect(pending).not.toContain('Check row two.');
    expect(pending).not.toContain('Return here');
  });
});

