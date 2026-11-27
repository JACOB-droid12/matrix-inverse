import { useRef } from 'react';

export type LearningMode = 'watch' | 'practice' | 'explore';
const modes = [
  { id: 'watch', title: 'Watch', detail: 'Follow the worked solution' },
  { id: 'explore', title: 'Explore', detail: 'Choose your own operations' },
  { id: 'practice', title: 'Practice', detail: 'Predict a row operation' },
] as const;

export function LearningModes({ mode, onChange, disabled = false }: {
  mode: LearningMode; onChange: (mode: LearningMode) => void; disabled?: boolean;
}) {
  const tabs = useRef<HTMLDivElement>(null);
  return <div className="learning-modes" role="tablist" aria-label="Learning mode" ref={tabs}>
    {modes.map((item, index) => <button type="button" role="tab" id={`mode-${item.id}`} key={item.id}
      aria-selected={mode === item.id} aria-controls="activity-workspace" tabIndex={mode === item.id ? 0 : -1}
      disabled={disabled} onClick={() => onChange(item.id)}
      onKeyDown={event => {
        let next = index;
        if (event.key === 'ArrowRight') next = (index + 1) % modes.length;
        else if (event.key === 'ArrowLeft') next = (index + modes.length - 1) % modes.length;
        else if (event.key === 'Home') next = 0;
        else if (event.key === 'End') next = modes.length - 1;
        else return;
        event.preventDefault(); onChange(modes[next].id);
        tabs.current?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus();
      }}><strong>{item.title}</strong><span className="visually-hidden">{item.detail}</span></button>)}
  </div>;
}
