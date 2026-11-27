import type { WebSession } from './contracts';

export type RecoveryDisposition = 'pending' | 'continue' | 'discard' | 'resume';

/**
 * Resolves an explicit recovery choice. `pending` preserves the saved session
 * while the choice is still open; `resume` adopts it; `continue` keeps the live
 * session; and `discard` clears the recovered session. Inputs are never mutated.
 */
export function resolveRecovery(
  pending: WebSession | null,
  live: WebSession,
  disposition: RecoveryDisposition,
): WebSession | null {
  switch (disposition) {
    case 'pending':
    case 'resume':
      return pending ? cloneSession(pending) : cloneSession(live);
    case 'continue':
      return cloneSession(live);
    case 'discard':
      return null;
  }
}

function cloneSession(session: WebSession): WebSession {
  return {
    ...session,
    problem: {
      a: session.problem.a.map((row) => [...row]),
      b: [...session.problem.b],
      labels: [...session.problem.labels],
    },
    preferences: { ...session.preferences },
    position: { ...session.position },
  };
}
