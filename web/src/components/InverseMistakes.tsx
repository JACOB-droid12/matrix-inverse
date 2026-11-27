import {useState} from 'react';
export const inverseMistakes=[
 {title:'Scale by zero',proposal:'R₁ ← 0 × R₁',choices:['Apply it to create zeros.','Use a nonzero scaling factor.'],answer:1,why:'Zero scaling destroys the row and cannot be reversed. To normalize a pivot, multiply by its nonzero reciprocal.'},
 {title:'Update both blocks',proposal:'R₁ ← 2R₁ changes [1, 2 | 1, 0] into [2, 4 | 1, 0].',choices:['The whole row is [2, 4 | 2, 0].','Only the left block needs to change.'],answer:0,why:'The identity block records the same transformation as the left block. Every entry in the augmented row must be scaled.'},
 {title:'Swap whole rows',proposal:'R₁ ↔ R₂ swaps the left blocks and leaves the right blocks where they were.',choices:['Swap only the diagonal entries.','Move both complete augmented rows.'],answer:1,why:'A row swap moves every entry in the two rows, including the attached identity block.'},
 {title:'Preserve the source',proposal:'R₂ ← R₂ + 3R₁ also replaces R₁ with 3R₁.',choices:['Keep R₁ unchanged; change only R₂.','Change both rows to preserve the factor.'],answer:0,why:'The multiple of the source is used in the calculation. It does not overwrite the source row.'},
 {title:'Recognize completion',proposal:'The left block is [[1, 2], [0, 1]]. The right block is declared to be A⁻¹.',choices:['The diagonal ones are sufficient.','Clear the 2 so the left block is I.'],answer:1,why:'Echelon form alone is insufficient. Every off-diagonal entry must also be zero before the right block can be read as the inverse.'},
];
export function InverseMistakes(){
 const [index,setIndex]=useState(0),[selected,setSelected]=useState<number|null>(null),[checked,setChecked]=useState(false);
 const exercise=inverseMistakes[index];
 return <details className="inverse-mistakes"><summary>Practice five inverse mistakes</summary><label>Situation<select value={index} onChange={e=>{setIndex(Number(e.target.value));setSelected(null);setChecked(false);}}>{inverseMistakes.map((v,i)=><option key={v.title} value={i}>{v.title}</option>)}</select></label><p>{exercise.proposal}</p><fieldset><legend>Choose the correction</legend>{exercise.choices.map((v,i)=><label key={v}><input type="radio" name="inverse-correction" checked={selected===i} onChange={()=>{setSelected(i);setChecked(false);}}/>{v}</label>)}</fieldset><button className="button button-secondary" disabled={selected===null} onClick={()=>setChecked(true)}>Check correction</button>{checked&&<p role="status"><strong>{selected===exercise.answer?'Correct.':'Try again.'}</strong> {exercise.why}</p>}<p>This practice does not change your workspace matrix.</p></details>;
}

