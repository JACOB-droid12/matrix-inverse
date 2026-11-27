import { afterEach, expect, it, vi } from 'vitest';
import { discardRawDraft, readRecoveryFailure } from '../persistence';

afterEach(() => vi.unstubAllGlobals());

it.each(['{broken envelope', JSON.stringify({ updatedAt: 1, session: '{broken session', history: null })])(
  'protects a damaged draft revision and discards only that record',
  raw => {
    const key = 'matrix-inverse-draft:damaged';
    const storage: Record<string, unknown> = {
      [key]: raw,
      getItem: (name: string) => typeof storage[name] === 'string' ? storage[name] : null,
      removeItem: (name: string) => { delete storage[name]; },
    };
    vi.stubGlobal('localStorage', storage);
    const failure = readRecoveryFailure();
    expect(failure?.raw).toBe(raw);
    expect(failure?.error).toBeTruthy();
    expect(failure).toHaveProperty('key', key);
    discardRawDraft(raw, key);
    expect(readRecoveryFailure()).toBeNull();
  },
);
