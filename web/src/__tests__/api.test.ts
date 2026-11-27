import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, delay, RequestError, request, waitJob } from '../api';
import type { JobStatus } from '../contracts';

const status = (state: JobStatus['state'], phase: string = state): JobStatus => ({ id: 'job-1', generation: 4, state, phase, error: null });
const response = (body: unknown, init: ResponseInit = {}) => new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' }, ...init });
const mockFetch = (implementation: typeof fetch) => vi.stubGlobal('fetch', vi.fn(implementation));

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('request and API wrappers', () => {
  it('throws RequestError with structured API error details', async () => {
    mockFetch(async () => response({ error: { code: 'invalid_input', message: 'Cell is invalid.', field: 'a', row: 1, column: 2 } }, { status: 422 }));
    await expect(request('/api/example')).rejects.toMatchObject({
      name: 'Error', message: 'Cell is invalid.',
      detail: { code: 'invalid_input', message: 'Cell is invalid.', field: 'a', row: 1, column: 2 },
    });
    try { await request('/api/example'); } catch (error) { expect(error).toBeInstanceOf(RequestError); }
  });

  it('uses a fallback structured error when the failure body is not JSON', async () => {
    mockFetch(async () => new Response('not json', { status: 503 }));
    await expect(request('/api/example')).rejects.toMatchObject({
      detail: { code: 'request_failed', message: expect.stringContaining('503') },
    });
  });

  it('preserves caller headers and serializes solve data with the expected endpoint', async () => {
    const fetchMock = vi.fn(async () => response(status('running')));
    mockFetch(fetchMock as unknown as typeof fetch);
    const signal = new AbortController().signal;
    const problem = { a: [['2']], b: ['4'], labels: ['x'], generation: 4 };
    await api.solve(problem, signal);
    expect(fetchMock).toHaveBeenCalledOnce();
    const [path, options] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe('/api/inverse/jobs');
    expect(options.method).toBe('POST');
    expect(options.body).toBe(JSON.stringify(problem));
    expect(options.signal).toBe(signal);
    expect(options.headers).toMatchObject({ 'Content-Type': 'application/json' });
  });
});

describe('waitJob', () => {
  it('reports each real status and keeps polling through running and cancelling states', async () => {
    const states = [status('running', 'forward'), status('cancelling', 'cancel_requested'), status('succeeded', 'verified')];
    const fetchMock = vi.fn(async () => response(states.shift()));
    mockFetch(fetchMock as unknown as typeof fetch);
    const progress: JobStatus[] = [];
    const result = await waitJob('job-1', new AbortController().signal, item => progress.push(item));
    expect(result.state).toBe('succeeded');
    expect(progress.map(item => item.phase)).toEqual(['forward', 'cancel_requested', 'verified']);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it.each(['cancelled', 'failed'] as const)('returns immediately for terminal %s status', async state => {
    const fetchMock = vi.fn(async () => response(status(state)));
    mockFetch(fetchMock as unknown as typeof fetch);
    const progress: JobStatus[] = [];
    const result = await waitJob('job-1', new AbortController().signal, item => progress.push(item));
    expect(result.state).toBe(state);
    expect(progress).toEqual([result]);
    expect(fetchMock).toHaveBeenCalledOnce();
  });
});

describe('abortable delay', () => {
  it('removes its abort listener after resolving', async () => {
    const controller = new AbortController();
    const remove = vi.spyOn(controller.signal, 'removeEventListener');
    await delay(1, controller.signal);
    expect(remove).toHaveBeenCalledOnce();
    expect(remove.mock.calls[0][0]).toBe('abort');
  });

  it('rejects promptly when aborted and clears the pending timer', async () => {
    vi.useFakeTimers();
    const controller = new AbortController();
    const promise = delay(60_000, controller.signal);
    expect(vi.getTimerCount()).toBe(1);
    controller.abort();
    await expect(promise).rejects.toMatchObject({ name: 'AbortError' });
    expect(vi.getTimerCount()).toBe(0);
  });

  it('rejects immediately for an already-aborted signal without starting a timer', async () => {
    vi.useFakeTimers();
    const controller = new AbortController(); controller.abort();
    await expect(delay(60_000, controller.signal)).rejects.toMatchObject({ name: 'AbortError' });
    expect(vi.getTimerCount()).toBe(0);
  });
});
