import {useContext,useEffect,useRef,useState} from 'react';
import type {Matrix} from '../../contracts';
import type {Evidence} from './types';
import {ToolVisibility} from '../DeferredDetails';
import {Tuple} from './Evidence';

const numeric=(v:string)=>{const [n,d]=v.split('/');return Number(n)/(d?Number(d):1);};
const flat=(a:Matrix)=>a.flat().map(numeric);
const corners=(m:number[])=>[[0,0],[m[0],m[2]],[m[0]+m[1],m[2]+m[3]],[m[1],m[3]]];
export function Plane({left,right,labels,reducedMotion,autoSelect=false,allMatrices,vector,speed=1}:{left:Matrix;right:Matrix;labels:[string,string];reducedMotion:boolean;autoSelect?:boolean;allMatrices?:Matrix[];vector?:string[];speed?:number}){
  const visible=useContext(ToolVisibility),[destination,setDestination]=useState(autoSelect),[moving,setMoving]=useState(false);
  const [pose,setPose]=useState(()=>flat(left)),current=useRef(pose);
  const target=flat(autoSelect||destination?right:left),targetKey=JSON.stringify(target);
  useEffect(()=>{
    const from=current.current,to=JSON.parse(targetKey) as number[];
    if(reducedMotion||!visible||document.hidden){current.current=to;setPose(to);setMoving(false);return;}
    let frame=0,start:number|undefined;
    setMoving(from.some((v,i)=>v!==to[i]));
    const settle=()=>{cancelAnimationFrame(frame);current.current=to;setPose(to);setMoving(false);};
    const tick=(time:number)=>{
      start??=time;const t=Math.min(1,(time-start)/(650/speed)),p=1-Math.pow(1-t,3);
      current.current=from.map((v,i)=>v+(to[i]-v)*p);setPose(current.current);
      if(t<1&&!document.hidden)frame=requestAnimationFrame(tick);else settle();
    };
    frame=requestAnimationFrame(tick);
    const hidden=()=>{if(document.hidden)settle();};document.addEventListener('visibilitychange',hidden);
    return()=>{cancelAnimationFrame(frame);document.removeEventListener('visibilitychange',hidden);};
  },[targetKey,reducedMotion,visible,speed]);
  if([left,right].some(a=>a.length!==2||a.some(row=>row.length!==2)))return <p>The plane view applies to two 2×2 matrices. Algebraic comparison supports other shapes.</p>;
  const v=vector?.map(numeric),transformVector=(m:number[])=>v?[m[0]*v[0]+m[1]*v[1],m[2]*v[0]+m[3]*v[1]]:null;
  const values=(allMatrices??[left,right]).flatMap(a=>[...corners(flat(a)).flat(),...(transformVector(flat(a))??[])]);
  if(![...values,...pose].every(v=>Number.isFinite(v)&&Math.abs(v)<=1e6))return <p>These coordinates exceed the safe plotting range. Exact endpoint values remain available.</p>;
  const extent=Math.max(2,...values.map(Math.abs))*1.2,px=(v:number)=>180+v*145/extent,py=(v:number)=>180-v*145/extent;
  const points=corners(pose),pointText=(p:number[][])=>p.map(v=>`${px(v[0])},${py(v[1])}`).join(' '),vp=transformVector(pose);
  return <section className="study-plane"><h3>{vector?'Vector and unit square':'Compare their effect on the unit square'}</h3>
    {!autoSelect&&<div className="trace-controls"><button className="button button-secondary" aria-pressed={!destination} onClick={()=>setDestination(false)}>{labels[0]}</button><button className="button button-secondary" aria-pressed={destination} onClick={()=>setDestination(true)}>{labels[1]}</button></div>}
    <p role="status">{moving?'Illustrative transition':autoSelect||destination?labels[1]:labels[0]}</p>
    <svg viewBox="0 0 360 360" role="img" aria-label={`Transformed unit square, basis directions${vp?' and starting vector':''}. Exact endpoint values are listed alongside.`}>
      <line x1="20" x2="340" y1="180" y2="180"/><line x1="180" x2="180" y1="20" y2="340"/>
      <polygon className="plane-reference" points={pointText(corners(flat(left)))}/><polygon className="plane-active" points={pointText(points)}/>
      {[points[1],points[3]].map((p,i)=><g key={i}><line className="plane-basis" x1={180} y1={180} x2={px(p[0])} y2={py(p[1])}/><text x={px(p[0])+6} y={py(p[1])-8}>{i?'e₂ image':'e₁ image'}</text></g>)}
      {vp&&<g><line className="plane-vector" x1={180} y1={180} x2={px(vp[0])} y2={py(vp[1])}/><circle className="plane-vector-tip" cx={px(vp[0])} cy={py(vp[1])} r={4}/><text x={px(vp[0])+6} y={py(vp[1])+15}>vector image</text></g>}
      {[-1,1].map(s=><text key={s} x={180+s*145} y="200" textAnchor="middle">{(s*extent).toPrecision(2)}</text>)}
    </svg><p>Dashed outline: {labels[0]}. Solid outline: selected endpoint. The scale stays fixed throughout this sequence. Moving frames are illustrative; only endpoint values provide exact evidence. A singular transformation collapses the square to a line or point.</p>
  </section>;
}

export function CompositionJourney({data,reducedMotion}:{data:Extract<Evidence,{task:'composition'}>;reducedMotion:boolean}){
  const [order,setOrder]=useState<'ab'|'ba'|'undo'>('ab'),[step,setStep]=useState(0),[playing,setPlaying]=useState(false),[speed,setSpeed]=useState(1),[reference,setReference]=useState(0);
  const visible=useContext(ToolVisibility),identity=[['1','0'],['0','1']];
  const matrices=order==='ab'?[identity,data.left.a,data.ba]:order==='ba'?[identity,data.right.a,data.ab]:[data.ba,data.left.a,identity];
  const chain=order==='ab'?data.chainAB:order==='ba'?data.chainBA:data.undo??data.chainAB;
  const names=order==='ab'?['Original','After A','After B (BA)']:order==='ba'?['Original','After B','After A (AB)']:['After BA','After B⁻¹','After A⁻¹'];
  const seek=(next:number)=>{setPlaying(false);setReference(step);setStep(next);};
  useEffect(()=>{if(!playing||!visible)return;if(step===2){setPlaying(false);return;}const timer=setTimeout(()=>{setReference(step);setStep(step+1);},1400/speed);return()=>clearTimeout(timer);},[playing,step,visible,speed]);
  useEffect(()=>{if(!visible)setPlaying(false);const hidden=()=>{if(document.hidden)setPlaying(false);};document.addEventListener('visibilitychange',hidden);return()=>document.removeEventListener('visibilitychange',hidden);},[visible]);
  return <section className="composition-journey"><h3>Watch the composition in stages</h3><label>Sequence<select aria-label="Composition sequence" value={order} onChange={e=>{setPlaying(false);setStep(0);setReference(0);setOrder(e.target.value as typeof order);}}><option value="ab">A then B</option><option value="ba">B then A</option><option value="undo" disabled={!data.undo}>Undo: B⁻¹ then A⁻¹</option></select></label>
    <div className="trace-controls"><button className="button button-secondary" disabled={!step} onClick={()=>seek(step-1)}>Previous transformation</button><button className="button button-secondary" onClick={()=>{if(step===2){setReference(2);setStep(0);}setPlaying(v=>!v);}}>{playing?'Pause sequence':'Play sequence'}</button><button className="button button-secondary" disabled={step===2} onClick={()=>seek(step+1)}>Next transformation</button><label>Speed<select aria-label="Composition playback speed" value={speed} onChange={e=>setSpeed(Number(e.target.value))}><option value={.5}>0.5×</option><option value={1}>1×</option><option value={2}>2×</option></select></label></div>
    <p role="status">{names[step]}: vector <Tuple value={chain[step]}/></p>
    <Plane key={order} left={matrices[reference]} right={matrices[step]} labels={[names[reference],names[step]]} reducedMotion={reducedMotion} autoSelect allMatrices={[identity,data.left.a,data.right.a,data.ba,data.ab]} vector={data.chainAB[0]} speed={speed}/>
    <details><summary>Static endpoint comparison</summary><ol>{chain.map((v,i)=><li key={i}>{names[i]}: <Tuple value={v}/></li>)}</ol></details>
  </section>;
}
