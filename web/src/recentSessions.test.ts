import { describe, expect, it } from 'vitest';
import type { WebSession } from './contracts';
import {
  createMemoryRecentSessionAdapter,
  createRecentSessionRepository,
  MAX_RECENT_SESSIONS,
  MAX_SESSION_REVISIONS,
  RecentSessionConflictError,
  type RecentSessionAdapter,
  type StoredSession,
} from './recentSessions';

const session = (cell: string): WebSession => ({
  format: 'matrix-inverse-web', version: 2,
  problem: { a: [[cell]], b: ['1'], labels: ['y'] },
  preferences: { display: 'fraction', precision: 6, speed: 1, readingPause: 1, theme: 'light', mathZoom: 1, motionMode: 'system', playbackMode: 'continuous', teachingMode: false },
  position: { stage: 1, cursor: 0 },
});

function adapterWith(records: unknown[]): RecentSessionAdapter {
  let stored = structuredClone(records);
  return {
    persisted: false,
    async readAll() { return structuredClone(stored) as StoredSession[]; },
    async update(change) { const changed = change(structuredClone(stored) as StoredSession[]); stored = structuredClone(changed.next); return changed.result; },
  };
}

describe('recent session repository', () => {
  it('keeps a bounded recent list and only the three most recent valid revisions', async () => {
    const repository = createRecentSessionRepository(createMemoryRecentSessionAdapter());
    let entry = await repository.save(session('1'));
    for (let index = 2; index <= 6; index += 1) entry = await repository.save(session(String(index)), entry.id, entry.revision);
    expect(entry.revisions.map(revision => revision.revision)).toEqual([6, 5, 4]);
    expect(entry.revisions).toHaveLength(MAX_SESSION_REVISIONS);
    for (let index = 0; index < MAX_RECENT_SESSIONS + 4; index += 1) await repository.save(session(String(index + 1)));
    expect(await repository.list()).toHaveLength(MAX_RECENT_SESSIONS);
  });

  it('restores an earlier revision and rejects stale-tab writes without replacing saved data', async () => {
    const repository = createRecentSessionRepository(createMemoryRecentSessionAdapter());
    const first = await repository.save(session('first'));
    const second = await repository.save(session('second'), first.id, first.revision);
    await expect(repository.save(session('stale'), first.id, first.revision)).rejects.toBeInstanceOf(RecentSessionConflictError);
    expect((await repository.get(first.id)).problem.a[0][0]).toBe('second');
    expect((await repository.get(first.id, first.revision)).problem.a[0][0]).toBe('first');
    expect(second.revision).toBe(2);
  });

  it('falls back to the newest earlier revision that parseSession accepts', async () => {
    const original = session('safe');
    const records: StoredSession[] = [{
      id: 'corrupt-latest', label: 'one matrix', updatedAt: '2026-10-13T00:00:00.000Z',
      revisions: [
        { revision: 1, savedAt: '2026-10-11T00:00:00.000Z', json: JSON.stringify(original) },
        { revision: 2, savedAt: '2026-10-12T00:00:00.000Z', json: '{ invalid json' },
      ],
    }];
    const repository = createRecentSessionRepository(adapterWith(records));
    const [entry] = await repository.list();
    expect(entry.revision).toBe(1);
    expect(entry.revisions.map(revision => revision.revision)).toEqual([1]);
    expect((await repository.get(entry.id)).problem.a[0][0]).toBe('safe');
  });

  it('keeps three parseable revisions when a corrupt newest revision is replaced', async () => {
    const records: unknown[] = [{
      id: 'corrupt-newest', label: 'one matrix', updatedAt: '2026-10-13T00:00:00.000Z',
      revisions: [
        { revision: 1, savedAt: '2026-10-10T00:00:00.000Z', json: JSON.stringify(session('one')) },
        { revision: 2, savedAt: '2026-10-11T00:00:00.000Z', json: JSON.stringify(session('two')) },
        { revision: 3, savedAt: '2026-10-12T00:00:00.000Z', json: JSON.stringify(session('three')) },
        { revision: 4, savedAt: '2026-10-13T00:00:00.000Z', json: '{broken' },
      ],
    }];
    const repository = createRecentSessionRepository(adapterWith(records));
    const before = (await repository.list())[0];
    expect(before.revision).toBe(3);
    const saved = await repository.save(session('four'), before.id, before.revision);
    expect(saved.revisions.map(revision => revision.revision)).toEqual([5, 3, 2]);
    expect((await repository.get(before.id, 3)).problem.a[0][0]).toBe('three');
  });

  it('keeps healthy entries visible when an IndexedDB row has malformed metadata and allows discarding that row', async () => {
    const goodJson = JSON.stringify(session('healthy'));
    const records: unknown[] = [
      { id: 'healthy', label: 'matrix', updatedAt: '2026-10-12T00:00:00.000Z', revisions: [{ revision: 1, savedAt: '2026-10-12T00:00:00.000Z', json: goodJson }] },
      { id: 'malformed-row', label: null, updatedAt: 'not a date', revisions: null },
    ];
    const repository = createRecentSessionRepository(adapterWith(records));
    const entries = await repository.list();
    expect(entries.map(entry => entry.id)).toEqual(['healthy', 'malformed-row']);
    expect(entries[1].revisions).toEqual([]);
    expect(entries[1].label).toBe('Unreadable session');
    await repository.remove('malformed-row');
    expect((await repository.list()).map(entry => entry.id)).toEqual(['healthy']);
  });

  it('rejects invalid revision metadata and oversized JSON before trying to parse it', async () => {
    const records: unknown[] = [{
      id: 'bad-metadata', label: 'old label', updatedAt: 'also bad', revisions: [
        { revision: -1, savedAt: '2026-10-12T00:00:00.000Z', json: JSON.stringify(session('negative')) },
        { revision: 2, savedAt: 'bad date', json: JSON.stringify(session('date')) },
        { revision: 3, savedAt: '2026-10-12T00:00:00.000Z', json: 'x'.repeat(512 * 1024 + 1) },
      ],
    }];
    const repository = createRecentSessionRepository(adapterWith(records));
    const [entry] = await repository.list();
    expect(entry.label).toBe('old label');
    expect(entry.revision).toBe(0);
    expect(entry.revisions).toEqual([]);
  });

  it('removes a session atomically and reports memory-only persistence honestly', async () => {
    const repository = createRecentSessionRepository(createMemoryRecentSessionAdapter());
    const entry = await repository.save(session('1'));
    expect(entry.persisted).toBe(false);
    await repository.remove(entry.id);
    expect(await repository.list()).toEqual([]);
    await expect(repository.get(entry.id)).rejects.toThrow('no longer available');
  });
});
