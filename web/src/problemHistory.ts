import type { Problem } from './contracts';

const MAX_TRANSACTIONS = 100;
const MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024;
const MAX_PERSISTED_BYTES = 1024 * 1024;

export interface ProblemHistorySnapshot {
  past: Problem[];
  present: Problem;
  future: Problem[];
}

/** Keeps raw editor values, including blanks and invalid text, in undoable snapshots. */
export class ProblemHistory {
  private snapshots: Problem[];
  private cursor = 0;
  private openGroup: string | undefined;

  constructor(initial: Problem) {
    this.snapshots = [cloneProblem(initial)];
  }

  /** Restores valid bounded history only when it belongs to the supplied live problem. */
  static restore(snapshot: unknown, current: Problem): ProblemHistory {
    const fresh = () => new ProblemHistory(current);
    if (!isHistorySnapshot(snapshot) || !isValidProblem(current)) return fresh();
    const entries = [...snapshot.past, snapshot.present, ...snapshot.future];
    if (entries.length > MAX_TRANSACTIONS + 1 || !entries.every(isValidProblem)) return fresh();
    const cloned = entries.map(cloneProblem);
    const cursor = snapshot.past.length;
    if (!problemsEqual(cloned[cursor], current)) return fresh();
    const history = new ProblemHistory(current);
    history.snapshots = cloned;
    history.cursor = cursor;
    history.trim();
    return history;
  }

  get canUndo(): boolean {
    return this.cursor > 0;
  }

  get canRedo(): boolean {
    return this.cursor < this.snapshots.length - 1;
  }

  /**
   * Adds a state. Consecutive updates with the same defined group replace the
   * current group snapshot; an omitted group is a complete one-step transaction.
   */
  update(next: Problem, group?: string): void {
    const snapshot = cloneProblem(next);
    if (problemsEqual(snapshot, this.snapshots[this.cursor])) return;

    if (group !== undefined && this.openGroup === group) {
      this.snapshots[this.cursor] = snapshot;
      if (this.cursor > 0 && problemsEqual(snapshot, this.snapshots[this.cursor - 1])) {
        this.snapshots.pop();
        this.cursor--;
        this.openGroup = undefined;
      }
      this.trim();
      return;
    }

    this.commit();
    this.snapshots.splice(this.cursor + 1);
    this.snapshots.push(snapshot);
    this.cursor++;
    this.openGroup = group;
    this.trim();
    if (group === undefined) this.openGroup = undefined;
  }

  /** Closes the current coalescing group so the next update starts a new transaction. */
  commit(): void {
    this.openGroup = undefined;
  }

  undo(): Problem | null {
    this.commit();
    if (!this.canUndo) return null;
    this.cursor--;
    return cloneProblem(this.snapshots[this.cursor]);
  }

  redo(): Problem | null {
    this.commit();
    if (!this.canRedo) return null;
    this.cursor++;
    return cloneProblem(this.snapshots[this.cursor]);
  }

  /** Returns an isolated serialization shape without changing live undo history. */
  snapshot(): ProblemHistorySnapshot {
    return {
      past: this.snapshots.slice(0, this.cursor).map(cloneProblem),
      present: cloneProblem(this.snapshots[this.cursor]),
      future: this.snapshots.slice(this.cursor + 1).map(cloneProblem),
    };
  }

  /** Returns a disk-friendly copy, trimming oldest undo and farthest redo states to maxBytes. */
  persistenceSnapshot(maxBytes = MAX_PERSISTED_BYTES): ProblemHistorySnapshot {
    const result = this.snapshot();
    const bytes = () => new TextEncoder().encode(JSON.stringify(result)).byteLength;
    while (bytes() > maxBytes && (result.past.length || result.future.length)) {
      if (result.past.length) result.past.shift();
      else result.future.pop();
    }
    return result;
  }

  private trim(): void {
    // At most 100 transitions are retained. Snapshot zero is the oldest state
    // needed to undo those transitions.
    while (this.snapshots.length > MAX_TRANSACTIONS + 1) this.dropOldest();

    // The budget counts UTF-8 JSON bytes for every retained complete snapshot.
    // Keep the current state even if that single state alone exceeds the budget.
    while (this.snapshots.length > 1 && this.snapshotBytes() > MAX_SNAPSHOT_BYTES) this.dropOldest();
  }

  private dropOldest(): void {
    if (this.cursor > 0) {
      this.snapshots.shift();
      this.cursor--;
    } else {
      this.snapshots.pop();
    }
  }

  private snapshotBytes(): number {
    const encoder = new TextEncoder();
    return this.snapshots.reduce((sum, problem) => sum + encoder.encode(JSON.stringify(problem)).byteLength, 0);
  }
}

function cloneProblem(problem: Problem): Problem {
  return { a: problem.a.map((row) => [...row]), b: [...problem.b], labels: [...problem.labels] };
}

function problemsEqual(left: Problem, right: Problem): boolean {
  return JSON.stringify(left) === JSON.stringify(right);
}

function isHistorySnapshot(value: unknown): value is ProblemHistorySnapshot {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return false;
  const candidate = value as Record<string, unknown>;
  return Object.keys(candidate).length === 3
    && Object.hasOwn(candidate, 'past') && Object.hasOwn(candidate, 'present') && Object.hasOwn(candidate, 'future')
    && Array.isArray(candidate.past) && isValidProblem(candidate.present)
    && Array.isArray(candidate.future);
}

function isValidProblem(value: unknown): value is Problem {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return false;
  const problem = value as Record<string, unknown>;
  if (Object.keys(problem).length !== 3 || !Object.hasOwn(problem, 'a') || !Object.hasOwn(problem, 'b') || !Object.hasOwn(problem, 'labels')) return false;
  if (!Array.isArray(problem.a) || problem.a.length < 1 || problem.a.length > 20) return false;
  const n = problem.a.length;
  const rawCell = (cell: unknown) => typeof cell === 'string' && cell.length <= 256;
  return problem.a.every((row) => Array.isArray(row) && row.length === n && row.every(rawCell))
    && Array.isArray(problem.b) && problem.b.length === n && problem.b.every(rawCell)
    && Array.isArray(problem.labels) && problem.labels.length === n
    && problem.labels.every((label) => typeof label === 'string' && label.length <= 80);
}
