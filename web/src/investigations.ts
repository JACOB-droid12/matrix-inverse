import type {Problem} from './contracts';
export type StudyTask='comparison'|'composition'|'invertibility'|'method'|'sensitivity';
export interface InvestigationRecipe {
  id:string;name:string;task:StudyTask;problem:Problem;other:string;vector:string[];
  row:number;column:number;delta:string;rhs:string;
}
export const MAX_INVESTIGATIONS=10;
export function validateRecipes(value:unknown):InvestigationRecipe[]{
  if(!Array.isArray(value)||value.length>MAX_INVESTIGATIONS)throw new Error('Keep up to 10 investigation setups.');
  const ids=new Set<string>();
  for(const item of value){
    if(!item||typeof item!=='object'||Array.isArray(item))throw new Error('Invalid investigation setup.');
    const r=item as InvestigationRecipe;
    const keys=['id','name','task','problem','other','vector','row','column','delta','rhs'];
    const text=(v:unknown,n:number)=>typeof v==='string'&&v.length<=n;
    const p=r.problem;
    if(Object.keys(r).length!==keys.length||!keys.every(k=>Object.hasOwn(r,k))||!text(r.id,100)||!r.id||ids.has(r.id)||!text(r.name,80)||!r.name.trim()||!['comparison','composition','invertibility','method','sensitivity'].includes(r.task)||!text(r.other,65536)||!text(r.rhs,65536)||!text(r.delta,256)||!Array.isArray(r.vector)||r.vector.length!==2||!r.vector.every(v=>text(v,256)))throw new Error('Invalid investigation setup.');
    if(!p||Object.keys(p).length!==3||!Array.isArray(p.a)||p.a.length<1||p.a.length>20||!Array.isArray(p.a[0])||p.a[0].length<1||p.a[0].length>20||!p.a.every(row=>Array.isArray(row)&&row.length===p.a[0].length&&row.every(v=>text(v,256)))||!Array.isArray(p.b)||p.b.length!==p.a.length||!p.b.every(v=>text(v,256))||!Array.isArray(p.labels)||p.labels.length!==p.a[0].length||!p.labels.every(v=>text(v,80)))throw new Error('Invalid investigation matrix.');
    if(!Number.isInteger(r.row)||r.row<0||r.row>=p.a.length||!Number.isInteger(r.column)||r.column<0||r.column>=p.a[0].length)throw new Error('Invalid investigation coefficient.');
    ids.add(r.id);
  }
  return value as InvestigationRecipe[];
}
export function ensureEditable(problem:Problem){
  problem={...problem,a:problem.a.map(row=>row.map(compactExactInput)),b:problem.b.map(compactExactInput)};
  if([...problem.a.flat(),...problem.b].some(v=>v.length>256))throw new Error('A computed value exceeds the editor’s 256-character limit. Download the exact evidence, or use smaller coefficients.');
  return problem;
}

// Representation-only compaction. It performs no approximate numeric arithmetic.
export function compactExactInput(value:string):string{
  if(value.length<=256)return value;
  const integer=value.match(/^(-?[1-9]\d*?)(0+)$/);
  if(integer){const candidate=integer[1]+'e'+integer[2].length;if(candidate.length<=256)return candidate;}
  const reciprocal=value.match(/^(-?\d+)\/(10+)$/);
  if(reciprocal){const candidate=reciprocal[1]+'e-'+(reciprocal[2].length-1);if(candidate.length<=256)return candidate;}
  return value;
}
