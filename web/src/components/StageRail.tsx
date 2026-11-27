interface Props { stage: 1|2|3; onChange: (stage: 1|2|3) => void; hasResult: boolean; canSolve: boolean; singular?: boolean; inverseOnly?:boolean; }
const stages = [1, 2, 3] as const;
export function StageRail({ stage, onChange, hasResult, canSolve, singular = false, inverseOnly=false }: Props) {
  return <nav className="stage-rail" aria-label="Solution stages"><ol>{stages.map((step) => {
    const available = step === 1 || (step === 2 && hasResult) || (step === 3 && canSolve);
    const title = step === 1 ? (inverseOnly ? 'Enter matrix' : 'Enter system') :
      step === 2 ? 'Row operations' : (inverseOnly ? 'Inverse & check' : 'Solution & check');
    return <li key={step} className={stage === step ? 'is-current' : available && step < stage ? 'is-complete' : ''}>
      <button type="button" disabled={!available} aria-current={stage === step ? 'step' : undefined}
        onClick={() => onChange(step)} title={singular && step === 3 ? 'The matrix has no inverse' : undefined}>
        <span className="stage-index">{step}</span><span className="stage-copy"><strong>{title}</strong></span>
      </button>
    </li>;
  })}</ol></nav>;
}
