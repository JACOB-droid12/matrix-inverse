import {InverseExtraction} from '../components/InverseExtraction';
import type {InverseResult} from '../contracts';
import {MatrixView} from '../components/MatrixView';
import type {Operation} from '../contracts';
import {describe,it,expect} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {dotEvidence,identityProgress,inverseExamples,literal,rational} from '../inverseTeaching';
import {InverseMilestones,InverseSetup} from '../components/InverseTeaching';
import {InverseMistakes,inverseMistakes} from '../components/InverseMistakes';
describe('inverse teaching evidence',()=>{
 it('preserves large values beyond JavaScript floating-point precision',()=>{
  const value='900719925474099312345';
  expect(dotEvidence([[value,'1']], [['1'],['-'+value]],0,0).total).toBe('0');
 });
 it('explains diagonal and off-diagonal entries in both multiplication orders',()=>{
  for(const e of inverseExamples.filter(e=>e.inverse!==null)){
   for(const [a,b] of [[e.a,e.inverse!],[e.inverse!,e.a]]){
    for(let r=0;r<a.length;r++)for(let c=0;c<a.length;c++){
     const proof=dotEvidence(a,b,r,c);expect(proof.matches).toBe(true);expect(proof.total).toBe(r===c?'1':'0');
    }
   }
  }
 });
 it('shows a failing candidate rather than claiming it is an identity',()=>{
  expect(dotEvidence([['2']],[['1']],0,0)).toMatchObject({total:'2',expected:'1',matches:false});
 });
 it('handles signs, exact decimals and bounded scientific notation',()=>{
  expect(literal(rational('-2/-4'))).toBe('1/2');
  expect(literal(rational('-.125'))).toBe('-1/8');
  expect(literal(rational('2.5e-3'))).toBe('1/400');
  expect(literal(rational('0'))).toBe('0');
  for(const v of ['1/0','NaN','Infinity','1e999999','x','1/2/3'])expect(()=>rational(v)).toThrow();
 });
 it('recomputes identity progress when a valid exploratory step changes a completed column',()=>{
  const done=identityProgress([['1','0','2','0'],['0','1','0','3']],2);
  expect(done).toEqual({columns:[true,true],diagonal:true,offDiagonal:true});
  const changed=identityProgress([['1','2'],['0','1']],2);
  expect(changed.columns).toEqual([true,false]);expect(changed.offDiagonal).toBe(false);
 });
 it('does not mistake a rounded near-identity for an exact identity',()=>{
  expect(identityProgress([['999999/1000000']],1).columns).toEqual([false]);
 });
 it('does not imply a singular matrix has an inverse to verify',()=>{
  const html=renderToStaticMarkup(<InverseMilestones stage={3} singular/>);
  expect(html).toContain('Explain the failed pivot');
  expect(html).toContain('No inverse exists');
  expect(html).not.toContain('Read A⁻¹');
 });
 it('uses exact trace operands for source contributions in decimal display',()=>{
  const exact:Operation={id:'step-1',index:1,kind:'replace',target:1,source:0,factor:'3',description:'',explanation:'',before:[['1/3'],['0']],after:[['1/3'],['1']],affectedRows:[1],affectedCells:[[1,0]],pivotRow:0,pivotCol:0};
  const displayed={...exact,before:[['0.333'],['0']],after:[['0.333'],['1']]};
  const html=renderToStaticMarkup(<MatrixView label="Test" matrix={displayed.after} operation={displayed} exactOperation={exact}/>);
  const overlay=html.split('aria-label="Scaled source contribution"')[1].split('matrix-scroll')[0];
  expect(overlay).not.toContain('999');
  expect(overlay).toContain('>1<');
 });
 it('shows extraction only for an invertible result and preserves both blocks',()=>{
  const value={jobId:'job',status:'invertible',size:1,final:[['1','1/3']],inverse:[['1/3']]} as InverseResult;
  const html=renderToStaticMarkup(<InverseExtraction result={value} reducedMotion/>);
  expect(html).toContain('Completed reduction [I | A⁻¹]');expect(html).toContain('Read the right block');
  expect(html).toContain('extraction-right');expect(html).toContain('Inverse A⁻¹');
  expect(renderToStaticMarkup(<InverseExtraction result={{...value,status:'singular',inverse:null}}/>)).toBe('');
 });
 it('provides the inverse milestones, identity explanation and optional exercises',()=>{
  expect(renderToStaticMarkup(<InverseMilestones stage={2} singular={false}/>)).toContain('Reduce both blocks');
  const html=renderToStaticMarkup(<InverseSetup problem={{a:[['1']],b:['0'],labels:['x']}}/>);
  expect(html).toContain('Why attach the identity?');expect(html).toContain('Identity of order 1');
  expect(renderToStaticMarkup(<InverseMistakes/>)).toContain('Check correction');
  expect(inverseMistakes).toHaveLength(5);
 });
});

