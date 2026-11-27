import { useRef } from 'react';
import type { MouseEvent, ReactNode } from 'react';
import { destinations, workspaceHref } from '../workspaceNavigation';
import type { Destination, WorkspaceLocation } from '../workspaceNavigation';

const icons: Record<Destination, ReactNode> = {
  inverse: <><rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 12h16M12 4v16"/></>,
  system: <path d="M7 6h13M7 12h13M7 18h13M4 6h.01M4 12h.01M4 18h.01"/>,
  reduction: <path d="M4 6h16M4 12h11M4 18h6m6 0h4"/>,
  understand: <path d="M3 19h18M5 21V3m4 12 5-7 5 2m0-5v5h-5"/>,
  investigations: <path d="M9 3h6m-5 0v7l-6 8a2 2 0 0 0 2 3h12a2 2 0 0 0 2-3l-6-8V3M8 15h8"/>,
  learning: <path d="m3 7 9-4 9 4-9 4-9-4Zm2 5 7 3 7-3M5 17l7 3 7-3"/>,
  study: <path d="M4 6a2 2 0 0 1 2-2h4l2 3h6a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2Z"/>,
};

const groups: Destination[][] = [
  ['inverse', 'system', 'reduction', 'understand'],
  ['investigations', 'learning', 'study'],
];

interface Props {
  current: WorkspaceLocation;
  onNavigate: (next: WorkspaceLocation) => void;
  disabled: (destination: Destination) => boolean;
}

function NavigationItems({ current, onNavigate, disabled }: Props) {
  function follow(event: MouseEvent<HTMLAnchorElement>, destination: Destination) {
    if (disabled(destination)) {
      event.preventDefault();
      return;
    }
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    onNavigate({ destination, studyTab: destination === 'study' ? current.studyTab : 'notebook' });
  }

  return <nav className="destination-nav" aria-label="Workspace destinations">
    {groups.map(group => <ul key={group[0]}>
      {group.map(destination => {
        const blocked = disabled(destination);
        return <li key={destination}><a
          href={blocked ? undefined : workspaceHref({ destination, studyTab: current.studyTab })}
          aria-current={current.destination === destination ? 'page' : undefined}
          aria-disabled={blocked || undefined}
          onClick={event => follow(event, destination)}
        >
          <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{icons[destination]}</svg>
          {destinations[destination].label}
        </a></li>;
      })}
    </ul>)}
  </nav>;
}

export function WorkspaceNavigation(props: Props) {
  return <div className="workspace-destinations">
    <NavigationItems {...props}/>
  </div>;
}

export function CompactNavigation(props: Props) {
  const drawer = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const navigating = useRef(false);

  return <div className="compact-navigation">
    <button ref={trigger} type="button" className="button button-secondary" aria-haspopup="dialog" aria-controls="workspace-menu"
      onClick={() => { navigating.current = false; drawer.current?.showModal(); }}>
      <svg viewBox="0 0 24 24" width="18" height="18" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="M4 6h16M4 12h16M4 18h16"/></svg>
      Menu
    </button>
    <dialog ref={drawer} id="workspace-menu" className="workspace-menu" aria-labelledby="workspace-menu-title"
      onClose={() => { if (!navigating.current) trigger.current?.focus(); }}>
      <div className="menu-heading">
        <strong id="workspace-menu-title">Matrix Inverse</strong>
        <button className="button button-secondary" onClick={() => drawer.current?.close()}>Close</button>
      </div>
      <NavigationItems {...props} onNavigate={next => {
        navigating.current = next.destination !== props.current.destination;
        drawer.current?.close();
        props.onNavigate(next);
      }}/>
    </dialog>
  </div>;
}

