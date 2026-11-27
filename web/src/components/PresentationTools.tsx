import { useEffect, useId, useState } from 'react';
import { createPortal } from 'react-dom';
import './PresentationTools.css';

export interface PresentationToolsProps {
  active: boolean;
  onChange: (active: boolean) => void;
  onPause: () => void;
}

const predictions = [
  { value: 'unique', label: 'One solution' },
  { value: 'infinite', label: 'Infinitely many solutions' },
  { value: 'none', label: 'No solution' },
];

export function PresentationTools({ active, onChange, onPause }: PresentationToolsProps) {
  const id = useId();
  const [spotlight, setSpotlight] = useState(false);
  const [toolsExpanded, setToolsExpanded] = useState(false);
  const [prediction, setPrediction] = useState('');
  const [revealed, setRevealed] = useState(false);
  const [notes, setNotes] = useState('');

  useEffect(() => {
    if (active) document.documentElement.dataset.presentation = 'true';
    else delete document.documentElement.dataset.presentation;
    return () => { delete document.documentElement.dataset.presentation; };
  }, [active]);

  useEffect(() => {
    document.documentElement.dataset.presentationSpotlight = String(active && spotlight);
    return () => { delete document.documentElement.dataset.presentationSpotlight; };
  }, [active, spotlight]);

  useEffect(() => {
    if (!active) { setSpotlight(false); setToolsExpanded(false); return; }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.altKey || event.ctrlKey || event.metaKey) return;
      const target = event.target;
      const editing = target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
      if (editing) return;
      if (event.key.toLowerCase() === 's') { event.preventDefault(); setSpotlight(value => !value); }
      if (event.key === 'Escape') { event.preventDefault(); onChange(false); }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [active, onChange]);

  const enter = () => {
    if (!active) onPause();
    onChange(!active);
  };

  const content = <section className={`presentation-tools${active ? ' is-active' : ''}${spotlight ? ' has-spotlight' : ''}`} aria-labelledby={`${id}-title`}>
    <div className="presentation-tools-heading">
      <h2 id={`${id}-title`}>{active ? 'Presentation mode' : 'Presentation tools'}</h2>
      <button type="button" className="presentation-toggle" aria-pressed={active} onClick={enter}>{active ? 'Exit presentation' : 'Present'}</button>
    </div>
    {active && <>
      <div className="presentation-controls">
        <button type="button" className="presentation-disclosure" aria-expanded={toolsExpanded} aria-controls={`${id}-content`} onClick={() => setToolsExpanded(value => !value)}>{toolsExpanded ? 'Hide tools' : 'Show tools'}</button>
        <button type="button" className="presentation-spotlight-toggle" aria-pressed={spotlight} aria-keyshortcuts="S" onClick={() => setSpotlight(value => !value)}>{spotlight ? 'Turn spotlight off' : 'Spotlight workspace'}</button>
      </div>
      <p className="presentation-key-help"><kbd>S</kbd> spotlight · <kbd>Esc</kbd> exit. Playback is paused.</p>
      <div id={`${id}-content`} className="presentation-tools-content" hidden={!toolsExpanded}>
      <fieldset className="presentation-prediction">
        <legend>Make a prediction</legend>
        <p>What do you expect for this system? This is for reflection and is not graded.</p>
        {predictions.map(option => <label key={option.value}>
          <input type="radio" name={`${id}-prediction`} value={option.value} checked={prediction === option.value} onChange={() => { setPrediction(option.value); setRevealed(false); }} />
          {option.label}
        </label>)}
        <button type="button" className="button button-secondary" disabled={!prediction} onClick={() => setRevealed(true)}>{revealed ? 'Prediction revealed' : 'Reveal and compare'}</button>
        {revealed && <p className="presentation-reveal" role="status">You predicted: {predictions.find(option => option.value === prediction)?.label}. No score is recorded. Compare it with the exact result displayed in the workspace.</p>}
      </fieldset>

      <div className="presentation-notes">
        <label htmlFor={`${id}-notes`}>Temporary presenter notes</label>
        <textarea id={`${id}-notes`} rows={3} value={notes} onChange={event => setNotes(event.currentTarget.value)} placeholder="Notes for this presentation" />
        <button type="button" className="presentation-clear-notes" disabled={!notes} onClick={() => setNotes('')}>Clear notes</button>
      </div>
      </div>
    </>}
  </section>;
  return active && typeof document !== 'undefined' ? createPortal(content, document.body) : content;
}
