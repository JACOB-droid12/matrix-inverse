import { useEffect, useId, useRef, useState } from 'react';
import type { ChangeEvent } from 'react';
import type { Problem } from '../contracts';
import { generate } from '../inputApi';
import type { Difficulty, GeneratedSystem, GenerationOptions, GenerationRecipe, NumberStyle, SystemType } from '../inputApi';
import { SystemPreview } from './SystemPreview';
import './RandomSystemPanel.css';

export interface RandomSystemPanelProps {
  size: number;
  disabled?: boolean;
  onApply: (problem: Problem, recipe: GenerationRecipe) => void;
}

function freshSeed(): string {
  if (typeof crypto !== 'undefined' && 'getRandomValues' in crypto) {
    const data = new Uint32Array(2);
    crypto.getRandomValues(data);
    return `${data[0].toString(36)}-${data[1].toString(36)}`;
  }
  return `${Date.now().toString(36)}-${Math.floor(Math.random() * 0x1_0000_0000).toString(36)}`;
}

const typeLabels: Record<SystemType, string> = {
  unique: 'Unique solution', infinite: 'Infinitely many solutions', no_solution: 'No solution', surprise: 'Surprise me',
};
const typeDescriptions: Record<SystemType, string> = {
  unique: 'Every variable has one value.',
  infinite: 'The equations are consistent and dependent.',
  no_solution: 'At least one equation conflicts with the others.',
  surprise: 'The generator chooses a verified outcome.',
};
const styleLabels: Record<NumberStyle, string> = { integer: 'Small integers', fraction: 'Fractions', decimal: 'Finite decimals' };
const difficultyLabels: Record<Difficulty, string> = { beginner: 'Beginner', intermediate: 'Intermediate', challenge: 'Challenge' };

export function RandomSystemPanel({ size, disabled = false, onApply }: RandomSystemPanelProps) {
  const titleId = useId();
  const [type, setType] = useState<SystemType>('unique');
  const [numberStyle, setNumberStyle] = useState<NumberStyle>('integer');
  const [difficulty, setDifficulty] = useState<Difficulty>('beginner');
  const [seed, setSeed] = useState(freshSeed);
  const [candidate, setCandidate] = useState<GeneratedSystem | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const controllerRef = useRef<AbortController | null>(null);
  const requestRef = useRef(0);

  useEffect(() => () => controllerRef.current?.abort(), []);
  useEffect(() => {
    controllerRef.current?.abort();
    setCandidate(null);
  }, [size]);

  const updateOption = <K extends 'type' | 'number_style' | 'difficulty'>(key: K, value: K extends 'type' ? SystemType : K extends 'number_style' ? NumberStyle : Difficulty) => {
    setCandidate(null);
    setError('');
    if (key === 'type') setType(value as SystemType);
    else if (key === 'number_style') setNumberStyle(value as NumberStyle);
    else setDifficulty(value as Difficulty);
  };

  const beginGenerate = async (chosenSeed = seed) => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    const revision = ++requestRef.current;
    const options: GenerationOptions = { size, type, number_style: numberStyle, difficulty, seed: chosenSeed };
    setSeed(chosenSeed);
    setPending(true);
    setCandidate(null);
    setError('');
    try {
      const result = await generate(options, controller.signal);
      if (revision === requestRef.current && !controller.signal.aborted) setCandidate(result);
    } catch (cause) {
      if (!controller.signal.aborted && revision === requestRef.current) {
        setError(cause instanceof Error ? cause.message : 'Could not generate an example. Try a different seed or option.');
      }
    } finally {
      if (revision === requestRef.current) setPending(false);
    }
  };

  const cancel = () => {
    controllerRef.current?.abort();
    controllerRef.current = null;
    requestRef.current++;
    setPending(false);
    setCandidate(null);
    setError('');
  };

  const changeSeed = (event: ChangeEvent<HTMLInputElement>) => {
    setSeed(event.currentTarget.value.slice(0, 128));
    setCandidate(null);
    setError('');
  };

  const apply = () => {
    if (!candidate || pending || disabled) return;
    onApply(candidate.problem, candidate.recipe);
    setCandidate(null);
  };

  return <section className="random-system-panel" aria-labelledby={titleId}>
    <div className="random-system-heading">
      <div>
        <h2 id={titleId}>Generate example</h2>
        <p>Create a reproducible {size} × {size} system, review it, then apply it to the editor.</p>
      </div>
      <details className="random-system-options">
        <summary>Options</summary>
        <div className="random-system-fields">
          <label>System type
            <select value={type} disabled={disabled || pending} onChange={event => updateOption('type', event.currentTarget.value as SystemType)}>
              {(Object.keys(typeLabels) as SystemType[]).map(option => <option key={option} value={option}>{typeLabels[option]}</option>)}
            </select>
            <span>{typeDescriptions[type]}</span>
          </label>
          <label>Number style
            <select value={numberStyle} disabled={disabled || pending} onChange={event => updateOption('number_style', event.currentTarget.value as NumberStyle)}>
              {(Object.keys(styleLabels) as NumberStyle[]).map(option => <option key={option} value={option}>{styleLabels[option]}</option>)}
            </select>
          </label>
          <label>Difficulty
            <select value={difficulty} disabled={disabled || pending} onChange={event => updateOption('difficulty', event.currentTarget.value as Difficulty)}>
              {(Object.keys(difficultyLabels) as Difficulty[]).map(option => <option key={option} value={option}>{difficultyLabels[option]}</option>)}
            </select>
          </label>
          <label>Seed
            <span className="random-system-seed-control">
              <input value={seed} maxLength={128} disabled={disabled || pending} onChange={changeSeed} />
              <button type="button" className="random-system-link" disabled={disabled || pending} onClick={() => { const next = freshSeed(); setSeed(next); setCandidate(null); setError(''); }}>New seed</button>
            </span>
            <span>Reuse this seed and options to reproduce the same example.</span>
          </label>
        </div>
      </details>
    </div>

    <div className="random-system-actions">
      <button type="button" className="button button-secondary" disabled={disabled || pending} onClick={() => void beginGenerate()}>
        {pending ? 'Generating…' : 'Generate candidate'}
      </button>
      {pending && <button type="button" className="random-system-link" onClick={cancel}>Cancel</button>}
    </div>
    {error && <p className="random-system-error" role="alert">{error}</p>}

    {candidate && <div className="random-system-candidate" aria-live="polite">
      <div className="random-system-heading random-system-candidate-heading">
        <div><h3>Candidate preview</h3><p>{candidate.recipe.options.size} × {candidate.recipe.options.size} · {candidate.recipe.algorithm} · seed {String(candidate.recipe.seed)}</p></div>
      </div>
      <SystemPreview problem={candidate.problem} kind="equations" />
      <details className="random-system-outcome">
        <summary>Show expected outcome</summary>
        <p>This exact-generated system is verified as: <strong>{typeLabels[candidate.classification.kind]}</strong>.</p>
      </details>
      <div className="random-system-actions random-system-candidate-actions">
        <button type="button" className="button button-primary" disabled={disabled} onClick={apply}>Apply example</button>
        <button type="button" className="button button-quiet" disabled={disabled} onClick={cancel}>Discard</button>
      </div>
    </div>}
  </section>;
}
