import { request } from './api';

export type ExplorationOperationKind = 'swap' | 'scale' | 'replace';

/** Portable learner intent. Matrices are always reconstructed by the exact service. */
export interface ExplorationOperation {
  kind: ExplorationOperationKind;
  target: number;
  source: number | null;
  factor: string | null;
}

export interface ExplorationState {
  id: string;
  jobId: string;
  revision: number;
  matrix: string[][];
  operations: ExplorationOperation[];
  complete: boolean;
}

export interface ExplorationPreview {
  token: string;
  revision: number;
  before: string[][];
  after: string[][];
  operation: ExplorationOperation;
  description: string;
  noProgress?: boolean;
}

export interface PracticePreview {
  token: string;
  revision: number;
  operation: ExplorationOperation;
  description: string;
  /** Row indexes aligned with the answer rows required by practice-submit. */
  affectedRows: number[];
  columnCount: number;
  noProgress?: boolean;
}

export interface PracticeDiagnostic {
  row: number;
  column: number;
  category: 'sign' | 'value' | 'invalid_number' | 'identity_block_unchanged' | string;
}

export interface PracticeResult {
  correct: boolean;
  diagnostics: PracticeDiagnostic[];
  noProgress?: boolean;
  state?: ExplorationState;
}

export interface PracticeHint {
  level: 1 | 2 | 3;
  text: string;
  arithmetic?: { row: number; cells: string[] }[];
}

export interface EligibleLesson {
  id: string;
  lessonId: string;
  lessonTitle: string;
  title: string;
  concept: string;
  prompt: string;
  activity: 'worked_example' | 'guided' | 'independent_challenge';
  problem: { a: string[][]; b: string[]; labels: string[] };
  augmentedRows: string[][];
  objectiveIds: string[];
}

interface LessonListDto extends Omit<EligibleLesson, 'problem'> {
  problem: { a: string[][]; b: string[] };
}

function withLabels(lesson: LessonListDto): EligibleLesson {
  return {
    ...lesson,
    problem: {
      ...lesson.problem,
      labels: lesson.problem.a.map((_, index) => `x${index + 1}`),
    },
  };
}

export const explorationApi = {
  create: (jobId: string, operations: ExplorationOperation[], signal?: AbortSignal) =>
    request<ExplorationState>('/api/explorations', {
      method: 'POST', body: JSON.stringify({ jobId, operations }), signal,
    }),
  preview: (id: string, revision: number, operation: ExplorationOperation, signal?: AbortSignal) =>
    request<ExplorationPreview>(`/api/explorations/${encodeURIComponent(id)}/preview`, {
      method: 'POST', body: JSON.stringify({ revision, operation }), signal,
    }),
  practicePreview: (id: string, revision: number, operation: ExplorationOperation, signal?: AbortSignal) =>
    request<PracticePreview>(`/api/explorations/${encodeURIComponent(id)}/practice-preview`, {
      method: 'POST', body: JSON.stringify({ revision, operation }), signal,
    }),
  practiceSubmit: (id: string, revision: number, token: string, answers: string[][], signal?: AbortSignal) =>
    request<PracticeResult>(`/api/explorations/${encodeURIComponent(id)}/practice-submit`, {
      method: 'POST', body: JSON.stringify({ revision, token, answers }), signal,
    }),
  practiceHint: (id: string, revision: number, token: string, level: 1 | 2 | 3, signal?: AbortSignal) =>
    request<PracticeHint>(`/api/explorations/${encodeURIComponent(id)}/practice-hint`, {
      method: 'POST', body: JSON.stringify({ revision, token, level }), signal,
    }),
  apply: (id: string, revision: number, token: string, signal?: AbortSignal) =>
    request<ExplorationState>(`/api/explorations/${encodeURIComponent(id)}/apply`, {
      method: 'POST', body: JSON.stringify({ revision, token }), signal,
    }),
  undo: (id: string, revision: number, signal?: AbortSignal) =>
    request<ExplorationState>(`/api/explorations/${encodeURIComponent(id)}/undo`, {
      method: 'POST', body: JSON.stringify({ revision }), signal,
    }),
  state: (id: string, signal?: AbortSignal) =>
    request<ExplorationState>(`/api/explorations/${encodeURIComponent(id)}`, { signal }),
  lessons: async (signal?: AbortSignal): Promise<EligibleLesson[]> => {
    const data = await request<{ lessons: LessonListDto[] }>('/api/lessons', { signal });
    return data.lessons.map(withLabels);
  },
};
