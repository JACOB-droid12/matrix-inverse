import {validateRecipes} from './investigations';
import type { Problem, Preferences, WebSession } from './contracts';
export const initialProblem:Problem = {a:[['2','1'],['1','3']],b:['5','7'],labels:['x₁','x₂']};
export const defaults:Preferences={display:'fraction',precision:6,speed:1,readingPause:1,theme:'light',mathZoom:1,motionMode:'system',playbackMode:'continuous',teachingMode:true};
export function initialPreferences(saved:Preferences|undefined, prefersDark:boolean):Preferences {
  return saved?{...defaults,...saved}:{...defaults,theme:prefersDark?'dark':'light'};
}
const isObject=(v:unknown):v is Record<string,unknown>=>typeof v==='object' && v!==null && !Array.isArray(v);
function exactKeys(v:Record<string,unknown>,keys:string[]) {return Object.keys(v).length===keys.length && keys.every(k=>Object.hasOwn(v,k));}
export function parseSession(text:string):WebSession {
  if(new TextEncoder().encode(text).length>512*1024) throw new Error('This session exceeds the 512 KB limit.');
  const s:unknown=JSON.parse(text);
  if(!isObject(s)||!exactKeys(s,Number(s.version)>=3?(Number(s.version)>=5?['format','version','problem','preferences','position','exploration','lessonId','input','study',...(Number(s.version)>=6?['task',...(Number(s.version)>=8?['investigations']:[])]:[])]:s.version===4?['format','version','problem','preferences','position','exploration','lessonId','input']:['format','version','problem','preferences','position','exploration','lessonId']):['format','version','problem','preferences','position'])||s.format!=='matrix-inverse-web'||![1,2,3,4,5,6,7,8].includes(Number(s.version))||typeof s.version!=='number') throw new Error('Open a Matrix Inverse web session, version 1 through 8. Desktop session files use a different format.');
  if(Number(s.version)>=6&&!(s.version===6?['inverse','system']:['inverse','system','reduction']).includes(String(s.task)))throw new Error('The saved task is invalid.');
  if(s.version===8)validateRecipes(s.investigations);
  const p=s.problem, pref=s.preferences, pos=s.position;
  if(!isObject(p)||!exactKeys(p,['a','b','labels'])||!Array.isArray(p.a)||p.a.length<1||p.a.length>20) throw new Error('The saved matrix dimensions are invalid.');
  const n=p.a.length;
  const columns=Number(s.version)>=7&&Array.isArray(p.a[0])?p.a[0].length:n;
  if(columns<1||columns>20)throw new Error('The saved column count is invalid.');
  const cell=(v:unknown)=>typeof v==='string'&&v.length<=256;
  if(!p.a.every(row=>Array.isArray(row)&&row.length===columns&&row.every(cell))||!Array.isArray(p.b)||p.b.length!==n||!p.b.every(cell)||!Array.isArray(p.labels)||p.labels.length!==columns||!p.labels.every(v=>typeof v==='string'&&v.length<=80)) throw new Error('The saved matrix, vector, or labels are invalid.');
  const preferenceKeys=['display','precision','speed','readingPause','theme'];
  if(s.version!==1)preferenceKeys.push('mathZoom','motionMode','playbackMode','teachingMode');
  if(!isObject(pref)||!exactKeys(pref,preferenceKeys)||typeof pref.display!=='string'||!['fraction','decimal'].includes(pref.display)||typeof pref.theme!=='string'||!['light','dark'].includes(pref.theme)||!Number.isInteger(pref.precision)||Number(pref.precision)<1||Number(pref.precision)>15||typeof pref.speed!=='number'||!Number.isFinite(pref.speed)||pref.speed<0.35||pref.speed>3||typeof pref.readingPause!=='number'||!Number.isFinite(pref.readingPause)||pref.readingPause<0||pref.readingPause>5) throw new Error('The saved display preferences are invalid.');
  if(s.version!==1&&(typeof pref.mathZoom!=='number'||!Number.isFinite(pref.mathZoom)||pref.mathZoom<.75||pref.mathZoom>2||!(Number(s.version)>=7?['system','reduced','full']:['system','reduced']).includes(String(pref.motionMode))||typeof pref.motionMode!=='string'||!['continuous','single'].includes(String(pref.playbackMode))||typeof pref.playbackMode!=='string'||typeof pref.teachingMode!=='boolean'))throw new Error('The saved display preferences are invalid.');
  if(!isObject(pos)||!exactKeys(pos,['stage','cursor'])||![1,2,3].includes(Number(pos.stage))||typeof pos.stage!=='number'||!Number.isInteger(pos.cursor)||Number(pos.cursor)<0||Number(pos.cursor)>2000) throw new Error('The saved playback position is invalid.');
  if(Number(s.version)>=3){
    const branch=s.exploration;
    if(!isObject(branch)||!exactKeys(branch,['operations'])||!Array.isArray(branch.operations)||branch.operations.length>128)throw new Error('The saved learner history is invalid.');
    const row=(v:unknown)=>Number.isInteger(v)&&Number(v)>=0&&Number(v)<n;
    for(const op of branch.operations){
      if(!isObject(op)||!exactKeys(op,['kind','target','source','factor'])||!row(op.target)||typeof op.kind!=='string'||!['swap','scale','replace'].includes(op.kind))throw new Error('The saved learner operation is invalid.');
      if(op.kind==='scale'?(op.source!==null||typeof op.factor!=='string'||op.factor.length>256):( !row(op.source)||op.source===op.target||(op.kind==='swap'?op.factor!==null:typeof op.factor!=='string'||op.factor.length>256)))throw new Error('The saved learner operation is invalid.');
    }
    if(s.lessonId!==null&&(typeof s.lessonId!=='string'||s.lessonId.length>160))throw new Error('The saved lesson reference is invalid.');
  }
  if(Number(s.version)>=4){
    const input=s.input;
    if(isObject(input)){
      const validateProblem=(problem:unknown)=>parseSession(JSON.stringify({format:s.format,version:7,task:s.task??'system',problem,preferences:pref,position:pos,lessonId:null,exploration:{operations:[]},input:{mode:'grid',source:'',variables:(problem as Problem).labels.map((_,i)=>`x${i+1}`),recipe:null},study:{name:'',notes:'',bookmarks:[],branches:[],practiceDraft:null,mistakeDrafts:{}}}));
      if(input.gridBackup!==undefined)validateProblem(input.gridBackup);
      if(input.equationBackup!==undefined){const eq=input.equationBackup;if(!isObject(eq)||!exactKeys(eq,['source','variables','labels'])||typeof eq.source!=='string'||eq.source.length>65536||!Array.isArray(eq.variables)||eq.variables.length<1||eq.variables.length>20||!eq.variables.every(t=>typeof t==='string'&&/^(x|y|z|x(?:[1-9]|1\d|20))$/.test(t))||new Set(eq.variables).size!==eq.variables.length||!Array.isArray(eq.labels)||eq.labels.length!==eq.variables.length||!eq.labels.every(t=>typeof t==='string'&&t.length<=80))throw new Error('The retained equation draft is invalid.');}
    }
    if(!isObject(input)||!(exactKeys(input,['mode','source','variables','recipe',...(input.gridBackup!==undefined?['gridBackup']:[]),...(input.equationBackup!==undefined?['equationBackup']:[])])||exactKeys(input,['mode','source','variables','labels','recipe',...(input.gridBackup!==undefined?['gridBackup']:[]),...(input.equationBackup!==undefined?['equationBackup']:[])]))||typeof input.mode!=='string'||!['grid','equations'].includes(input.mode)||typeof input.source!=='string'||input.source.length>65536||!Array.isArray(input.variables)||input.variables.length<1||input.variables.length>20||!input.variables.every(t=>typeof t==='string'&&/^(x|y|z|x(?:[1-9]|1\d|20))$/.test(t))||new Set(input.variables).size!==input.variables.length||(input.recipe!==null&&(!isObject(input.recipe)||JSON.stringify(input.recipe).length>4096)))throw new Error('The saved input draft is invalid.');
  }
  if(Number(s.version)>=5){
    const study=s.study;
    if(!isObject(study)||!exactKeys(study,['name','notes','bookmarks','branches','practiceDraft','mistakeDrafts'])||typeof study.name!=='string'||study.name.length>100||typeof study.notes!=='string'||study.notes.length>5000||!Array.isArray(study.bookmarks)||study.bookmarks.length>100||!Array.isArray(study.branches)||study.branches.length>20)throw new Error('The saved notebook is invalid.');
    const practice=study.practiceDraft;
    if(practice!==null){if(!isObject(practice)||!exactKeys(practice,['operation','answers'])||!Array.isArray(practice.answers)||practice.answers.length<1||practice.answers.length>2||!practice.answers.every(row=>Array.isArray(row)&&row.length===2*n&&row.every(cell)))throw new Error('The saved practice draft is invalid.');
      parseSession(JSON.stringify({format:s.format,version:7,task:s.task??'system',problem:p,preferences:pref,position:pos,lessonId:null,exploration:{operations:[practice.operation]},input:{mode:'grid',source:'',variables:(p.labels as string[]).map((_,i)=>`x${i+1}`),recipe:null},study:{name:'',notes:'',bookmarks:[],branches:[],practiceDraft:null,mistakeDrafts:{}}}));
    }
    const mistakes=study.mistakeDrafts;
    if(!isObject(mistakes)||Object.keys(mistakes).length>20)throw new Error('The saved mistake drafts are invalid.');
    for(const [key,draft] of Object.entries(mistakes)){if(key.length>100||!isObject(draft)||!exactKeys(draft,['row','column','value'])||!cell(draft.value)||(draft.row!==null&&(!Number.isInteger(draft.row)||Number(draft.row)<0||Number(draft.row)>19))||(draft.column!==null&&(!Number.isInteger(draft.column)||Number(draft.column)<0||Number(draft.column)>39)))throw new Error('The saved mistake draft is invalid.');}
    const ids=new Set<string>();const id=(v:unknown)=>{if(typeof v!=='string'||!v||v.length>100||ids.has(v))return false;ids.add(v);return true;};
    for(const mark of study.bookmarks){if(!isObject(mark)||!exactKeys(mark,['id','cursor','note'])||!id(mark.id)||!Number.isInteger(mark.cursor)||Number(mark.cursor)<0||Number(mark.cursor)>2000||typeof mark.note!=='string'||mark.note.length>1000)throw new Error('The saved bookmark is invalid.');}
    for(const branch of study.branches){if(!isObject(branch)||!exactKeys(branch,['id','name','operations','origin'])||!id(branch.id)||typeof branch.name!=='string'||!branch.name.trim()||branch.name.length>80||!Number.isInteger(branch.origin)||Number(branch.origin)<0||Number(branch.origin)>2000)throw new Error('The saved branch is invalid.');
      parseSession(JSON.stringify({format:s.format,version:7,task:s.task??'system',problem:p,preferences:pref,position:pos,lessonId:null,exploration:{operations:branch.operations},input:{mode:'grid',source:'',variables:(p.labels as string[]).map((_,i)=>`x${i+1}`),recipe:null},study:{name:'',notes:'',bookmarks:[],branches:[],practiceDraft:null,mistakeDrafts:{}}}));
    }
  }
  if(Number(s.version)>=4&&isObject(s.input)&&s.input.labels!==undefined&&(!Array.isArray(s.input.labels)||s.input.labels.length!==(s.input.variables as unknown[]).length||!s.input.labels.every(v=>typeof v==='string'&&v.length<=80)))throw new Error('The saved variable mapping is invalid.');
  return {...s,version:Number(s.version)>=3?s.version:2,preferences:{...defaults,teachingMode:s.version===1?false:defaults.teachingMode,...pref}} as unknown as WebSession;
}
const storageKey='matrix-inverse-web-v1';
export function loadDraft():WebSession|null {try {const text=localStorage.getItem(storageKey);return text?parseSession(text):null;}catch{return null;}}
export function storeDraft(session:WebSession):boolean {try{const text=JSON.stringify(session);parseSession(text);localStorage.setItem(storageKey,text);return true;}catch{return false;}}
export function readRecoveryFailure():{error:string;raw:string;key:string}|null {
  try {
    const keys=[storageKey,...Object.keys(localStorage).filter(key=>key.startsWith(revisionPrefix))];
    for(const key of keys){
      const raw=localStorage.getItem(key);
      if(raw===null) continue;
      try {
        if(key===storageKey) parseSession(raw);
        else parseDraftRevision(key,raw);
      } catch(error) {
        return {key,raw,error:error instanceof Error?error.message:'The saved draft could not be read.'};
      }
    }
    return null;
  } catch {return null;}
}
export function discardRawDraft(raw:string,key=storageKey):boolean {
  try {
    if(localStorage.getItem(key)===raw) localStorage.removeItem(key);
    return true;
  } catch {return false;}
}
export function loadHistory():unknown {try{return JSON.parse(localStorage.getItem('matrix-inverse-history-v1')??'null');}catch{return null;}}

const revisionPrefix='matrix-inverse-draft:';
export interface DraftRevision {
  key:string;
  updatedAt:number;
  session:WebSession;
  history:unknown;
}

function parseDraftRevision(key:string,raw:string):DraftRevision {
  const record:unknown=JSON.parse(raw);
  if(!isObject(record)||typeof record.updatedAt!=='number'||!Number.isFinite(record.updatedAt)||typeof record.session!=='string'){
    throw new Error('The saved draft revision is invalid.');
  }
  return {key,updatedAt:record.updatedAt,session:parseSession(record.session),history:record.history};
}

export function loadDraftRevisions():DraftRevision[] {
  try {
    const revisions:DraftRevision[]=[];
    for(const key of Object.keys(localStorage)) {
      if(!key.startsWith(revisionPrefix)) continue;
      try {
        revisions.push(parseDraftRevision(key,localStorage.getItem(key)??'null'));
      } catch {
        // An unreadable revision must not hide the other saved drafts.
      }
    }
    return revisions.sort((a,b)=>b.updatedAt-a.updatedAt||b.key.localeCompare(a.key));
  } catch {return [];}
}

export function storeDraftRevision(session:string,history:unknown,previousKey:string|null):string|null {
  try {
    parseSession(session);
    // Publish under a new key before retiring the exact revision this tab edited.
    // Concurrent writers based on the same revision publish distinct successors.
    const key=revisionPrefix+crypto.randomUUID();
    localStorage.setItem(key,JSON.stringify({session,history,updatedAt:Date.now()}));
    if(previousKey) localStorage.removeItem(previousKey);
    return key;
  } catch {return null;}
}

export function download(data:Blob,filename:string) {const url=URL.createObjectURL(data);const a=document.createElement('a');a.href=url;a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
