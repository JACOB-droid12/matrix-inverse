import type { LearnerOperation, Problem } from './contracts';

export interface StudyBookmark {
  id: string;
  cursor: number;
  note: string;
}

export interface StudyBranch {
  id: string;
  name: string;
  operations: LearnerOperation[];
  origin: number;
}

export interface StudyRecord {
  name: string;
  notes: string;
  bookmarks: StudyBookmark[];
  branches: StudyBranch[];
  practiceDraft:{operation:LearnerOperation;answers:string[][]}|null;
  mistakeDrafts:Record<string,{row:number|null;column:number|null;value:string}>;
}

export const MAX_STUDY_BOOKMARKS = 100;
export const MAX_STUDY_BRANCHES = 20;
export const MAX_STUDY_OPERATIONS = 128;

export function emptyStudyRecord(): StudyRecord {
  return { name: 'Untitled study', notes: '', bookmarks: [], branches: [], practiceDraft:null, mistakeDrafts:{} };
}

function idOf(makeId?: () => string): string {
  const id = makeId ? makeId() : globalThis.crypto?.randomUUID?.();
  if (typeof id !== 'string' || !id.trim()) throw new Error('A stable UUID is required to save learner work.');
  return id;
}

export function addBookmark(study: StudyRecord, cursor: number, note = '', makeId?: () => string): StudyRecord {
  if (!Number.isInteger(cursor) || cursor < 0) throw new RangeError('Bookmark cursor must be a nonnegative integer.');
  if (typeof note !== 'string' || note.length > 1000) throw new RangeError('Bookmark notes are limited to 1000 characters.');
  if (study.bookmarks.length >= MAX_STUDY_BOOKMARKS) throw new RangeError('This study reached its bookmark limit.');
  const bookmark: StudyBookmark = { id: idOf(makeId), cursor, note };
  return { ...study, bookmarks: [...study.bookmarks, bookmark] };
}

export function editBookmark(study: StudyRecord, id: string, patch: Partial<Pick<StudyBookmark, 'cursor' | 'note'>>): StudyRecord {
  if (patch.cursor !== undefined && (!Number.isInteger(patch.cursor) || patch.cursor < 0)) throw new RangeError('Bookmark cursor must be a nonnegative integer.');
  if (patch.note !== undefined && (typeof patch.note !== 'string' || patch.note.length > 1000)) throw new RangeError('Bookmark notes are limited to 1000 characters.');
  return { ...study, bookmarks: study.bookmarks.map(bookmark => bookmark.id === id ? { ...bookmark, ...patch } : bookmark) };
}

export function removeBookmark(study: StudyRecord, id: string): StudyRecord {
  return { ...study, bookmarks: study.bookmarks.filter(bookmark => bookmark.id !== id) };
}

export function addStudyBranch(
  study: StudyRecord,
  name: string,
  operations: LearnerOperation[],
  origin: number,
  makeId?: () => string,
): StudyRecord {
  const cleanName = name.trim();
  if (!cleanName || cleanName.length > 80) throw new RangeError('Branch names must contain 1 to 80 characters.');
  if (!Number.isInteger(origin) || origin < 0) throw new RangeError('Branch origin must be a nonnegative step index.');
  if (operations.length > MAX_STUDY_OPERATIONS) throw new RangeError('This branch exceeds the operation limit.');
  if (study.branches.length >= MAX_STUDY_BRANCHES) throw new RangeError('This study reached its saved branch limit.');
  const branch: StudyBranch = {
    id: idOf(makeId), name: cleanName,
    operations: operations.map(operation => ({ ...operation })), origin,
  };
  return { ...study, branches: [...study.branches, branch] };
}

export function removeStudyBranch(study: StudyRecord, id: string): StudyRecord {
  return { ...study, branches: study.branches.filter(branch => branch.id !== id) };
}

export function formatLearnerOperation(operation: LearnerOperation): string {
  const row = (index: number) => `R${index + 1}`;
  if (operation.kind === 'swap') return `Swap ${row(operation.target)} and ${row(operation.source ?? 0)}.`;
  if (operation.kind === 'scale') return `Multiply ${row(operation.target)} by ${operation.factor}.`;
  return `Add ${operation.factor} times ${row(operation.source ?? 0)} to ${row(operation.target)}.`;
}

export interface LearnerExportOptions {
  includeNotes: boolean;
  includeBookmarks: boolean;
}

/** Build a plain-text local working export without turning unverified history into a proof. */
export function learnerWorkingText(
  problem: Problem,
  study: StudyRecord,
  operations: LearnerOperation[],
  verified: boolean,
  options: LearnerExportOptions,
): string {
  const lines = [study.name.trim() || 'Untitled study', '', 'Original input (exact saved strings)'];
  problem.a.forEach((row, index) => lines.push(`${row.map(value => value).join('  ')}  |  ${problem.b[index]}`));
  lines.push('', 'Variable labels', problem.labels.join(', '), '', 'Learner working');
  if (verified) {
    lines.push(...(operations.length ? operations.map((operation, index) => `${index + 1}. ${formatLearnerOperation(operation)}`) : ['No learner row operations recorded.']));
  } else {
    lines.push('The saved learner operation history is pending exact verification and is omitted from this export.');
  }
  if (study.branches.length) {
    lines.push('', 'Saved branches (unfinished)');
    for (const branch of study.branches) lines.push(`${branch.name} — forked from step ${branch.origin}; unfinished saved branch.`);
  }
  if (options.includeNotes && study.notes.trim()) lines.push('', 'Study notes', study.notes.trim());
  if (options.includeBookmarks && study.bookmarks.length) {
    lines.push('', 'Bookmarks');
    for (const bookmark of study.bookmarks) {
      lines.push(`Step ${bookmark.cursor}${bookmark.note.trim() ? ` — ${bookmark.note.trim()}` : ''}`);
    }
  }
  return `${lines.join('\n')}\n`;
}
