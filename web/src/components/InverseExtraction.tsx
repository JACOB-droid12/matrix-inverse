import {useLayoutEffect,useRef} from 'react';
import {gsap} from 'gsap';
import type {InverseResult,Matrix} from '../contracts';
import {MathValue} from './MathText';

function Values({matrix,caption,split}:{matrix:Matrix;caption:string;split?:number}){
 return <div className="matrix-scroll" role="region" tabIndex={0} aria-label={caption}><table className="matrix-table"><caption>{caption}</caption><tbody>{matrix.map((row,r)=><tr key={r}><th scope="row">R{r+1}</th>{row.map((v,c)=><td key={c} className={split!==undefined&&c>=split?'extraction-right'+(c===split?' matrix-divider':''):undefined}><MathValue value={v}/></td>)}</tr>)}</tbody></table></div>;
}
export function InverseExtraction({result,reducedMotion=false}:{result:InverseResult;reducedMotion?:boolean}){
 const root=useRef<HTMLDivElement>(null);
 useLayoutEffect(()=>{
  if(!root.current||reducedMotion)return;
  const media=window.matchMedia('(prefers-reduced-motion: reduce)');
  if(media.matches)return;
  const context=gsap.context(()=>{
   gsap.fromTo('.extraction-right',{opacity:.55},{opacity:1,duration:.3});
   gsap.fromTo('.extracted-inverse',{x:-18,opacity:.7},{x:0,opacity:1,duration:.55,delay:.18,ease:'expo.out'});
  },root);
  const settle=()=>context.revert();
  media.addEventListener('change',settle);document.addEventListener('visibilitychange',settle);window.addEventListener('resize',settle);
  return()=>{media.removeEventListener('change',settle);document.removeEventListener('visibilitychange',settle);window.removeEventListener('resize',settle);context.revert();};
 },[result.jobId,reducedMotion]);
 if(!result.inverse||result.status!=='invertible')return null;
 return <div className="inverse-extraction-visual" ref={root}>
  <div><Values matrix={result.final} caption="Completed reduction [I | A⁻¹]" split={result.size}/><p>The left block is I. The shaded right block is the inverse.</p></div>
  <div className="extraction-direction"><svg aria-hidden="true" viewBox="0 0 48 24" width="48" height="24"><path d="M2 12h42M34 3l10 9-10 9" fill="none" stroke="currentColor" strokeWidth="2"/></svg><span>Read the right block</span></div>
  <div className="extracted-inverse"><Values matrix={result.inverse} caption="Inverse A⁻¹"/><p>These are the same right-block entries.</p></div>
 </div>;
}
