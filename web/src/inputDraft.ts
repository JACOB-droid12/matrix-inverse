import {parseSession,defaults} from './persistence';
import type {InputDraft,Problem} from './contracts';
export interface EditorSnapshot {problem:Problem;input:InputDraft;}
export function variablesFor(problem:Problem):string[]{const tokens=problem.labels.map(s=>s.replace(/[₀-₉]/g,c=>String('₀₁₂₃₄₅₆₇₈₉'.indexOf(c))));return tokens.every(t=>/^(x|y|z|x(?:[1-9]|1\d|20))$/.test(t))&&new Set(tokens).size===tokens.length?tokens:problem.labels.map((_,i)=>`x${i+1}`);}
export function equationSource(problem:Problem,variables=variablesFor(problem)):string{return problem.a.map((row,r)=>row.map((v,c)=>{const value=v.trim();return `${value.startsWith('-')?'-':'+'}${value.replace(/^[+-]/,'')}*${variables[c]}`;}).join(' ').replace(/^\+/,'')+` = ${problem.b[r].trim()}`).join('\n');}
export function gridDraft(problem:Problem):InputDraft{return {mode:'grid',source:equationSource(problem),variables:variablesFor(problem),labels:[...problem.labels],recipe:null};}
export class EditorHistory {
  private past:EditorSnapshot[]=[];private future:EditorSnapshot[]=[];private present:EditorSnapshot;private group?:string;
  constructor(value:EditorSnapshot){this.present=structuredClone(value);}
  update(value:EditorSnapshot,group?:string){if(JSON.stringify(value)===JSON.stringify(this.present))return;if(!group||group!==this.group)this.past.push(this.present);this.present=structuredClone(value);this.group=group;this.future=[];while(this.past.length>50)this.past.shift();while(JSON.stringify(this.past).length>1024*1024)this.past.shift();}
  commit(){this.group=undefined;}
  replacePresentProblem(problem:Problem){this.present={...this.present,problem:structuredClone(problem)};}
  get canUndo(){return this.past.length>0;}get canRedo(){return this.future.length>0;}
  undo(){this.commit();const value=this.past.pop();if(!value)return null;this.future.push(this.present);return structuredClone(this.present=value);}
  redo(){this.commit();const value=this.future.pop();if(!value)return null;this.past.push(this.present);return structuredClone(this.present=value);}
  persistenceSnapshot(){return {past:this.past,present:this.present,future:this.future};}
  static restore(saved:unknown,current:EditorSnapshot){const h=new EditorHistory(current);const s=saved as {past?:EditorSnapshot[];present?:EditorSnapshot;future?:EditorSnapshot[]}|null;
    const valid=(value:EditorSnapshot)=>{try{if(!value||Object.keys(value).sort().join(',')!=='input,problem')return false;parseSession(JSON.stringify({format:'matrix-inverse-web',version:7,task:'system',problem:value.problem,input:value.input,preferences:defaults,position:{stage:1,cursor:0},exploration:{operations:[]},lessonId:null,study:{name:'',notes:'',bookmarks:[],branches:[],practiceDraft:null,mistakeDrafts:{}}}));return true;}catch{return false;}};
    // Invalid persisted records never enter the editor; legacy Problem history starts fresh.
    if(s?.present&&JSON.stringify(s.present)===JSON.stringify(current)&&Array.isArray(s.past)&&Array.isArray(s.future)&&s.past.length+s.future.length<=50&&JSON.stringify(saved).length<=2*1024*1024&&[...s.past,s.present,...s.future].every(valid)){h.past=s.past;h.future=s.future;}return h;}
}
