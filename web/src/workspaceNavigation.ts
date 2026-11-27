import type { WorkspaceTask } from './contracts';

export const destinations = {
  inverse: { path: '/inverse', label: 'Find an inverse' },
  system: { path: '/solve', label: 'Solve a system' },
  reduction: { path: '/reduction', label: 'Row reduction' },
  understand: { path: '/understand', label: 'Understand the method' },
  investigations: { path: '/investigations', label: 'Investigations' },
  learning: { path: '/learning', label: 'Learning' },
  study: { path: '/study', label: 'My study' },
} as const;

export type Destination = keyof typeof destinations;
export type StudyTab = 'notebook' | 'saved';
export type WorkspaceLocation = { destination: Destination; studyTab: StudyTab };

export function isCalculator(destination: Destination): destination is WorkspaceTask {
  return destination === 'inverse' || destination === 'system' || destination === 'reduction';
}

export function readWorkspaceLocation(url: Pick<Location, 'pathname' | 'search'>): WorkspaceLocation {
  const match = (Object.keys(destinations) as Destination[]).find(key => destinations[key].path === url.pathname);
  return {
    destination: match ?? 'inverse',
    studyTab: new URLSearchParams(url.search).get('tab') === 'saved' ? 'saved' : 'notebook',
  };
}

export function workspaceHref({ destination, studyTab }: WorkspaceLocation) {
  return destinations[destination].path + (destination === 'study' && studyTab === 'saved' ? '?tab=saved' : '');
}

