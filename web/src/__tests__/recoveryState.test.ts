import { describe, expect, it } from 'vitest';
import type { WebSession } from '../contracts';
import { resolveRecovery } from '../recoveryState';

const session = (cell: string, stage: 1 | 2 | 3, cursor: number): WebSession => ({
  format: 'matrix-inverse-web', version: 1,
  problem: { a: [[cell]], b: [''], labels: ['x'] },
  preferences: { display: 'fraction', precision: 6, speed: 1, readingPause: 1, theme: 'light' },
  position: { stage, cursor },
});

describe('resolveRecovery', () => {
  it('keeps the pending saved position unchanged while the choice is open', () => {
    const pending = session('saved', 2, 3);
    const live = session('live', 1, 0);
    expect(resolveRecovery(pending, live, 'pending')).toEqual(pending);
    expect(resolveRecovery(pending, live, 'pending')?.position).toEqual({ stage: 2, cursor: 3 });
    expect(pending.problem.a[0][0]).toBe('saved');
  });

  it('resumes saved work or continues with the current live session after choice', () => {
    const pending = session('saved', 2, 3);
    const live = session('live', 1, 0);
    expect(resolveRecovery(pending, live, 'resume')).toEqual(pending);
    expect(resolveRecovery(pending, live, 'continue')).toEqual(live);
    const resumed = resolveRecovery(pending, live, 'resume')!;
    resumed.problem.a[0][0] = 'changed';
    expect(pending.problem.a[0][0]).toBe('saved');
  });

  it('discards pending work and handles an absent pending session', () => {
    expect(resolveRecovery(session('saved', 2, 3), session('live', 1, 0), 'discard')).toBeNull();
    expect(resolveRecovery(null, session('live', 1, 0), 'pending')).toEqual(session('live', 1, 0));
    expect(resolveRecovery(null, session('live', 1, 0), 'resume')).toEqual(session('live', 1, 0));
  });
});
