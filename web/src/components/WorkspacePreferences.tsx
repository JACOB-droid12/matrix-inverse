import { useEffect, useId, useRef } from 'react';
import type { ReactNode } from 'react';
import type { Preferences } from '../contracts';
import './WorkspacePreferences.css';

export function WorkspacePreferences({ preferences, onChange, children }: { preferences: Preferences; onChange: (patch: Partial<Preferences>) => void; children?: ReactNode }) {
  const id = useId();
  const disclosure = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const outside = (event: PointerEvent) => {
      const element = disclosure.current;
      if (element?.open && event.target instanceof Node && !element.contains(event.target)) element.open = false;
    };
    const escape = (event: KeyboardEvent) => {
      const element = disclosure.current;
      if (event.key !== 'Escape' || event.defaultPrevented || !element?.open || (event.target instanceof HTMLElement && event.target.tagName === 'SELECT')) return;
      event.preventDefault(); element.open = false; element.querySelector<HTMLElement>('summary')?.focus();
    };
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', escape);
    return () => { document.removeEventListener('pointerdown', outside); document.removeEventListener('keydown', escape); };
  }, []);
  const mathZoom = preferences.mathZoom ?? 1;
  return <details className="workspace-preferences" ref={disclosure}>
    <summary>View</summary>
    <div className="workspace-preferences-body">
      {children}
      <label className="math-zoom-control" htmlFor={`${id}-zoom`}><span><strong>Mathematics size</strong><small>Scales equations and matrix values.</small></span><input id={`${id}-zoom`} aria-label="Mathematics size" type="range" min="0.75" max="2" step="0.05" value={mathZoom} onChange={event => onChange({ mathZoom: Number(event.target.value) })} /><output htmlFor={`${id}-zoom`}>{Math.round(mathZoom * 100)}%</output></label>
      <label htmlFor={`${id}-motion`}><span><strong>Motion</strong><small>Choose reduced motion or follow your system setting.</small></span><select id={`${id}-motion`} value={preferences.motionMode ?? 'system'} onChange={event => onChange({ motionMode: event.target.value as 'system' | 'reduced' | 'full' })}><option value="system">Use system setting</option><option value="reduced">Reduce motion</option><option value="full">Full motion</option></select></label>
      <label htmlFor={`${id}-mode`}><span><strong>Playback</strong><small>Choose how row operations advance.</small></span><select id={`${id}-mode`} value={preferences.playbackMode ?? 'continuous'} onChange={event => onChange({ playbackMode: event.target.value as 'continuous' | 'single' })}><option value="continuous">Continuous</option><option value="single">One step at a time</option></select></label>
      <label className="teaching-mode-control" htmlFor={`${id}-teaching`}><span><strong>Teaching transitions</strong><small>Show the recorded change between each pair of exact matrices.</small></span><input id={`${id}-teaching`} type="checkbox" checked={preferences.teachingMode ?? false} onChange={event => onChange({ teachingMode: event.target.checked })} /></label>
    </div>
  </details>;
}
