import {useEffect,useRef,useState} from 'react';
import type {InputDraft,Problem,WorkspaceTask} from './contracts';
import {parseEquations,previewGrid} from './inputApi';
import type {InputPreview,InputApiErrorDetail} from './inputApi';
import {ensureEditable,compactExactInput} from './investigations';
import {inputFailure} from './inputValidation';

export type ValidatedInput =
  | {state:'pending';identity:string;preview:InputPreview|null;failure:null}
  | {state:'invalid';identity:string;preview:InputPreview|null;failure:InputApiErrorDetail}
  | {state:'ready';identity:string;preview:InputPreview;failure:null};

export function inputIdentity(task:WorkspaceTask,draft:InputDraft,problem:Problem){
  return JSON.stringify(task==='system'&&draft.mode==='equations'
    ?{task,mode:draft.mode,source:draft.source,variables:draft.variables,labels:draft.labels}
    :{task,mode:'grid',problem});
}
export function useValidatedInput(task:WorkspaceTask,draft:InputDraft,problem:Problem){
  const identity=inputIdentity(task,draft,problem),revision=useRef(0);
  const [attempt,setAttempt]=useState(0);
  const [value,setValue]=useState<ValidatedInput>({state:'pending',identity,preview:null,failure:null});
  useEffect(()=>{
    const controller=new AbortController(),rev=++revision.current;
    setValue(old=>({state:'pending',identity,preview:old.preview,failure:null}));
    const timer=setTimeout(()=>{
      const operation=task==='system'&&draft.mode==='equations'
        ?parseEquations(draft.source,draft.variables,rev,controller.signal,draft.labels??draft.variables)
        :previewGrid(task==='system'?problem:{...problem,b:problem.a.map(()=> '0')},rev,controller.signal);
      operation.then(preview=>{if(!controller.signal.aborted&&rev===revision.current){
        if(task!=='system'||draft.mode==='grid')preview={...preview,problem};
        else preview={...preview,problem:ensureEditable({...preview.problem,a:preview.problem.a.map(row=>row.map(compactExactInput)),b:preview.problem.b.map(compactExactInput)})};
        setValue({state:'ready',identity,preview,failure:null});
      }}).catch(error=>{if(!controller.signal.aborted&&rev===revision.current)setValue(old=>({state:'invalid',identity,preview:old.preview,failure:inputFailure(error)}));});
    },250);
    return()=>{clearTimeout(timer);controller.abort();};
  },[identity,attempt]);
  // Hide old readiness synchronously, before effect cleanup runs.
  const active:ValidatedInput=value.identity===identity?value:{state:'pending',identity,preview:value.preview,failure:null};
  return {...active,retry:()=>setAttempt(v=>v+1)};
}
