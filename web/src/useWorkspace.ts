import {destinations,isCalculator,readWorkspaceLocation} from './workspaceNavigation';
import {ensureEditable} from './investigations';
import type {InvestigationRecipe} from './investigations';
import {useValidatedInput} from './useValidatedInput';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { GeneralResult, WorkspaceTask, ApiError, Classification, InverseResult, JobStatus, Matrix, Operation, Preferences, Problem, WebSession, LearnerOperation, InputDraft } from './contracts';
import { emptyStudyRecord } from './notebook';
import type { StudyRecord } from './notebook';
import { parseEquations } from './inputApi';
import { api, delay, request, RequestError, waitJob, cancelOptionalCalculations } from './api';
import { discardRawDraft, initialPreferences, initialProblem, loadDraft, loadDraftRevisions, readRecoveryFailure, storeDraftRevision, loadHistory } from './persistence';
import type { DraftRevision } from './persistence';
import {retainedInput} from './retainedInputs';
import { EditorHistory, gridDraft, equationSource, variablesFor } from './inputDraft';
const detail=(error:unknown):ApiError=>error instanceof RequestError?error.detail:{code:'connection_failed',message:error instanceof Error?error.message:'The local service could not be reached.'};
const aborted=(error:unknown)=>error instanceof DOMException&&error.name==='AbortError';

export function useWorkspace() {
  const [draftRevisions]=useState(loadDraftRevisions);
  const [saved]=useState(()=>draftRevisions[0]?.session??loadDraft());
  const [rawRecovery,setRawRecovery]=useState(readRecoveryFailure);
  const [otherDrafts,setOtherDrafts]=useState(()=>draftRevisions.slice(1));
  const draftKey=useRef(draftRevisions[0]?.key??null);
  const [pendingRecovery,setPendingRecovery]=useState<WebSession|null>(saved);
  const destination=readWorkspaceLocation(location).destination;
  const requestedTask=isCalculator(destination)&&location.pathname===destinations[destination].path?destination:null;
  const [task,setTask]=useState<WorkspaceTask>(requestedTask??saved?.task??'inverse');
  const taskRef=useRef(task);taskRef.current=task;
  const [problem,setProblem]=useState<Problem>(saved?.problem??initialProblem);
  const [inputDraft,setInputDraft]=useState<InputDraft>(saved?.input??gridDraft(saved?.problem??initialProblem));
  const inputRef=useRef(inputDraft);inputRef.current=inputDraft;
  const [history,setHistory]=useState(()=>EditorHistory.restore(draftRevisions.length?draftRevisions[0].history:loadHistory(),{problem:saved?.problem??initialProblem,input:saved?.input??gridDraft(saved?.problem??initialProblem)}));
  const validation=useValidatedInput(task,inputDraft,problem);const validationRef=useRef(validation);validationRef.current=validation;
  const focusAppliedInput=useRef(false);
  useEffect(()=>{if(focusAppliedInput.current){document.getElementById('entry-a-0-0')?.focus();focusAppliedInput.current=false;}},[problem,inputDraft.mode]);
  const [editNotice,setEditNotice]=useState('');
  const [previousSession,setPreviousSession]=useState<WebSession|null>(null);
  const [learnerOperations,setLearnerOperations]=useState<LearnerOperation[]>(saved?.exploration?.operations??[]);
  const [branchEpoch,setBranchEpoch]=useState(0);
  const [learnerVerified,setLearnerVerified]=useState(!saved?.exploration?.operations.length);
  const [investigations,setInvestigations]=useState<InvestigationRecipe[]>(saved?.investigations??[]);
  const [study,setStudy]=useState<StudyRecord>(saved?.study??emptyStudyRecord());
  const studyRef=useRef(study);studyRef.current=study;
  const [lessonId,setLessonId]=useState<string|null>(saved?.lessonId??null);
  const [preferences,setPreferences]=useState<Preferences>(()=>initialPreferences(saved?.preferences,window.matchMedia('(prefers-color-scheme: dark)').matches));
  const [stage,setStage]=useState<1|2|3>(1);
  const [cursor,setCursor]=useState(0);
  const [generalResult,setGeneralResult]=useState<GeneralResult|null>(null);
  const [result,setResult]=useState<InverseResult|null>(null);
  const [exactInverse,setExactInverse]=useState<{jobId:string;matrix:Matrix}|null>(null);
  const [operation,setOperation]=useState<Operation|null>(null);
  const [exactOperation,setExactOperation]=useState<Operation|null>(null);
  const [renderedCursor,setRenderedCursor]=useState(0);
  const [job,setJob]=useState<JobStatus|null>(null);
  const [busy,setBusy]=useState(false);
  const [playing,setPlaying]=useState(false);
  const [animate,setAnimate]=useState(false);
  const [loading,setLoading]=useState(false);
  const [transitionProgress,setTransitionProgress]=useState(1);
  const [transitionOperationId,setTransitionOperationId]=useState<string|null>(null);
  const progressRef=useRef(1);
  const settledOperation=useRef<string|null>(null);
  const [osReduced,setOsReduced]=useState(()=>window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  const reducedMotion=preferences.motionMode==='reduced'||(preferences.motionMode!=='full'&&osReduced);
  useEffect(()=>{const media=window.matchMedia('(prefers-reduced-motion: reduce)');const update=()=>setOsReduced(media.matches);media.addEventListener('change',update);return()=>media.removeEventListener('change',update);},[]);
  const [error,setError]=useState<ApiError|null>(null);
  const [classification,setClassification]=useState<Classification|null>(null);
  const [classificationError,setClassificationError]=useState<ApiError|null>(null);
  const [classifying,setClassifying]=useState(false);
  const [checkpoint,setCheckpoint]=useState<string|null>(null);
  const [storageFailed,setStorageFailed]=useState(false);
  const generation=useRef(0), run=useRef<AbortController|null>(null), activeJob=useRef<string|null>(null);
  const currentProblem=useRef(problem), currentPreferences=useRef(preferences);
  const formatKey=useRef(''), cache=useRef(new Map<string,Operation>());
  currentProblem.current=problem;currentPreferences.current=preferences;
  const cancelling=useRef<Promise<unknown>>(Promise.resolve());
  const pendingSubmission=useRef<Promise<JobStatus>|null>(null);

  const stop=useCallback(()=>{
    run.current?.abort();run.current=null;
    const id=activeJob.current; activeJob.current=null;
    const pending=pendingSubmission.current;pendingSubmission.current=null;
    if(id||pending) {
      const previous=cancelling.current;
      cancelling.current=previous.then(()=>pending?pending.then(s=>s.id):id!).then(async key=>{
        await api.cancel(key);
        for(let i=0;i<150;i++) {const status=await api.status(key);if(!['queued','running','cancelling'].includes(status.state))return;await delay(50);}
      }).catch(()=>undefined);
    }
  },[]);

  const adoptProblem=useCallback((next:Problem)=>{
    setLearnerOperations([]);setLearnerVerified(true);setLessonId(null);setStudy(current=>({...current,bookmarks:[],branches:[],practiceDraft:null}));
    generation.current++;stop();setBusy(false);setClassifying(false);setPlaying(false);setAnimate(false);setResult(null);setGeneralResult(null);setJob(null);
    setOperation(null);setExactOperation(null);setCursor(0);setRenderedCursor(0);setCheckpoint(null);setError(null);setClassification(null);setClassificationError(null);cache.current.clear();setStage(1);
    currentProblem.current=next;setProblem(next);
    setPendingRecovery(null);progressRef.current=1;setTransitionProgress(1);
  },[stop]);

  const changeProblem=useCallback((next:Problem,options?:{group?:string;label?:string;activateGrid?:boolean})=>{
    if(options?.activateGrid)focusAppliedInput.current=true;
    const nextInput={...inputRef.current,...gridDraft(next),source:inputRef.current.source,mode:options?.activateGrid?'grid':inputRef.current.mode,...(options?.activateGrid&&inputRef.current.mode==='equations'?{equationBackup:{source:inputRef.current.source,variables:inputRef.current.variables,labels:inputRef.current.labels??currentProblem.current.labels}}:{})};history.update({problem:next,input:nextInput},options?.group);setInputDraft(nextInput);inputRef.current=nextInput;adoptProblem(next);
    setEditNotice(options?.label?`${options.label}. Undo is available.`:'');
  },[history,adoptProblem]);
  const undo=useCallback(()=>{const next=history.undo();if(next){adoptProblem(next.problem);setInputDraft(next.input);inputRef.current=next.input;setEditNotice('Previous input and entry mode restored.');}},[history,adoptProblem]);
  const redo=useCallback(()=>{const next=history.redo();if(next){adoptProblem(next.problem);setInputDraft(next.input);inputRef.current=next.input;setEditNotice('Input change reapplied.');}},[history,adoptProblem]);

  const changeInput=useCallback((patch:Partial<InputDraft>,group?:string)=>{
    const next={...inputRef.current,...patch,recipe:patch.source!==undefined||patch.variables!==undefined?null:patch.recipe??inputRef.current.recipe};history.update({problem:currentProblem.current,input:next},group);inputRef.current=next;setInputDraft(next);
    generation.current++;stop();setBusy(false);setClassifying(false);setPlaying(false);setAnimate(false);setResult(null);setGeneralResult(null);setJob(null);setOperation(null);setExactOperation(null);setClassification(null);setCursor(0);setRenderedCursor(0);setCheckpoint(null);setError(null);cache.current.clear();setStage(1);setPendingRecovery(null);
  },[history,stop]);
  const commitInput=useCallback((next:Problem)=>{if(JSON.stringify(next)!==JSON.stringify(currentProblem.current)){setLearnerOperations([]);setLearnerVerified(true);setStudy(current=>({...current,bookmarks:[],branches:[],practiceDraft:null}));}currentProblem.current=next;setProblem(next);history.replacePresentProblem(next);},[history]);
  const applyGenerated=useCallback((next:Problem,recipe:Record<string,unknown>)=>{const draft={...gridDraft(next),mode:inputRef.current.mode,recipe};history.update({problem:next,input:draft});inputRef.current=draft;setInputDraft(draft);adoptProblem(next);setEditNotice('Generated example applied. Undo restores your previous draft.');},[history,adoptProblem]);
  const switchRetainedInput=useCallback((mode:'grid'|'equations')=>{const next=retainedInput(mode,inputRef.current,currentProblem.current);history.update(next);generation.current++;stop();setResult(null);setGeneralResult(null);setClassification(null);setOperation(null);setExactOperation(null);setPlaying(false);setError(null);inputRef.current=next.input;setInputDraft(next.input);currentProblem.current=next.problem;setProblem(next.problem);setEditNotice(`Retained ${mode==='grid'?'matrix':'equation'} draft opened. The other draft is preserved.`);},[history,stop]);
  const switchInput=useCallback((mode:InputDraft['mode'],next:Problem)=>{const draft={...inputRef.current,mode,variables:variablesFor(next),labels:[...next.labels],source:mode==='equations'?equationSource(next):inputRef.current.source};history.update({problem:next,input:draft});commitInput(next);inputRef.current=draft;setInputDraft(draft);},[history,commitInput]);

  const solve=useCallback(async(restore?:WebSession['position'])=>{
    cancelOptionalCalculations();history.commit();if(!restore)setPendingRecovery(null);
    stop();const gen=++generation.current;const controller=new AbortController();run.current=controller;
    setBusy(true);setPlaying(false);setAnimate(false);setError(null);setClassification(null);setClassificationError(null);setResult(null);setGeneralResult(null);setOperation(null);setExactOperation(null);setCursor(0);setRenderedCursor(0);setCheckpoint(null);cache.current.clear();
    try {
      await cancelling.current;
      if(gen!==generation.current||controller.signal.aborted)return;
      if(taskRef.current==='system'&&inputRef.current.mode==='equations'){
        const validated=validationRef.current;
        let next:Problem;
        if(validated.state==='ready')next=validated.preview.problem;
        else if(restore)next=ensureEditable((await parseEquations(inputRef.current.source,inputRef.current.variables,gen,controller.signal,inputRef.current.labels??inputRef.current.variables)).problem);
        else throw new RequestError({code:'input_not_ready',message:validated.state==='invalid'?validated.failure.message:'Wait for input validation to finish.'});
        if(gen!==generation.current||controller.signal.aborted)return;commitInput(next);
      }
      const isGeneral=taskRef.current==='reduction'||(taskRef.current==='system'&&currentProblem.current.a.length!==currentProblem.current.a[0].length);
      if(isGeneral){
        const data={task:taskRef.current,a:currentProblem.current.a,labels:currentProblem.current.labels,generation:gen,...(taskRef.current==='system'?{b:currentProblem.current.b}:{})};
        const submission=request<JobStatus>('/api/workspace/jobs',{method:'POST',body:JSON.stringify(data)});pendingSubmission.current=submission;
        const submitted=await submission;
        if(gen!==generation.current||controller.signal.aborted){await api.cancel(submitted.id);return;}
        pendingSubmission.current=null;activeJob.current=submitted.id;setJob(submitted);
        const completed=await waitJob(submitted.id,controller.signal,s=>{if(gen===generation.current)setJob(s);});
        if(completed.state==='failed')throw new RequestError(completed.error!);
        if(completed.state==='cancelled')return;
        const prefs=currentPreferences.current;
        const value=await request<GeneralResult>(`/api/workspace/jobs/${submitted.id}/result?display=${prefs.display}&precision=${prefs.precision}`,{signal:controller.signal});
        if(gen!==generation.current)return;
        formatKey.current=`${value.jobId}:${prefs.display}:${prefs.precision}`;
        setGeneralResult(value);setCursor(Math.min(restore?.cursor??0,value.traceCount));setStage(3);setPendingRecovery(null);return;
      }
      // Let a submitted request return its ID even if the user edits immediately, so its worker can be cancelled.
      const submission=taskRef.current==='inverse'
        ?api.invert({a:currentProblem.current.a,labels:currentProblem.current.labels,generation:gen},new AbortController().signal)
        :api.solve({...currentProblem.current,generation:gen},new AbortController().signal);
      pendingSubmission.current=submission;
      const submitted=await submission;
      if(gen!==generation.current||controller.signal.aborted) {await api.cancel(submitted.id);return;}
      pendingSubmission.current=null;activeJob.current=submitted.id;setJob(submitted);
      const completed=await waitJob(submitted.id,controller.signal,s=>{if(gen===generation.current)setJob(s);});
      if(completed.state==='cancelled')return;
      if(completed.state==='failed')throw new RequestError(completed.error??{code:'calculation_failed',message:'The calculation could not finish.'});
      const prefs=currentPreferences.current;
      const verified=await api.result(submitted.id,prefs.display,prefs.precision,controller.signal);
      if(gen!==generation.current)return;
      activeJob.current=null;formatKey.current=`${verified.jobId}:${prefs.display}:${prefs.precision}`;
      if(prefs.display==='fraction'&&verified.inverse)setExactInverse({jobId:verified.jobId,matrix:verified.inverse});
      setResult(verified);setCursor(Math.min(restore?.cursor??0,verified.traceCount));
      setStage(verified.status==='invertible'&&restore?.stage===3?3:2);
      setPendingRecovery(null);
    } catch(e) {if(gen===generation.current&&!aborted(e))setError(detail(e));}
    finally {if(gen===generation.current){setBusy(false);activeJob.current=null;}}
  },[stop,history,commitInput]);

  const cancel=useCallback(()=>{generation.current++;stop();setBusy(false);setClassifying(false);setPlaying(false);setJob(null);setCheckpoint('Calculation cancelled. Your input is preserved.');},[stop]);

  const classify=useCallback(async()=>{
    cancelOptionalCalculations();
    if(!result||classifying)return;
    const gen=generation.current;const controller=new AbortController();run.current=controller;setClassifying(true);setClassificationError(null);
    try {
      await cancelling.current;
      const submission=api.classify(result.jobId,new AbortController().signal);
      pendingSubmission.current=submission;
      const submitted=await submission;
      if(gen!==generation.current||controller.signal.aborted){await api.cancel(submitted.id);return;}
      pendingSubmission.current=null;activeJob.current=submitted.id;
      const completed=await waitJob(submitted.id,controller.signal,()=>{});
      if(completed.state==='failed')throw new RequestError(completed.error!);
      if(completed.state==='succeeded') {const data=await api.classification(submitted.id,controller.signal);if(gen===generation.current)setClassification(data);}
    }catch(e){if(gen===generation.current&&!aborted(e))setClassificationError(detail(e));}
    finally{if(gen===generation.current){setClassifying(false);activeJob.current=null;}}
  },[result,classifying]);

  useEffect(()=>{
    if(!generalResult)return;
    const key=`${generalResult.jobId}:${preferences.display}:${preferences.precision}`;
    if(formatKey.current===key)return;
    const controller=new AbortController();
    request<GeneralResult>(`/api/workspace/jobs/${generalResult.jobId}/result?display=${preferences.display}&precision=${preferences.precision}`,{signal:controller.signal}).then(value=>{if(!controller.signal.aborted){formatKey.current=key;setGeneralResult(value);}}).catch(e=>{if(!controller.signal.aborted)setError(detail(e));});
    return()=>controller.abort();
  },[generalResult?.jobId,preferences.display,preferences.precision]);

  // One abortable fetch owns both presentation refresh and the visible operation.
  useEffect(()=>{
    if(!result){setLoading(false);return;}
    const controller=new AbortController();let live=true;
    const key=`${result.jobId}:${preferences.display}:${preferences.precision}`;
    const recordKey=`${key}:${cursor}`;
    setLoading(true);
    async function update(){
      try {
        let nextResult=result;
        if(formatKey.current!==key) {
          nextResult=await api.result(result!.jobId,preferences.display,preferences.precision,controller.signal);
          if(!live)return;formatKey.current=key;setResult(nextResult);cache.current.clear();
          if(preferences.display==='fraction'&&nextResult.inverse)setExactInverse({jobId:nextResult.jobId,matrix:nextResult.inverse});
        }
        let next:Operation|null=null;
        if(cursor>0) {
          next=cache.current.get(recordKey)??null;
          if(!next) {const page=await api.trace(nextResult!.jobId,cursor-1,preferences.display,preferences.precision,controller.signal);next=page.operations[0]??null;
            if(!next)throw new Error('This trace position is unavailable. Recalculate the problem.');
            if(cache.current.size>=16)cache.current.delete(cache.current.keys().next().value!);cache.current.set(recordKey,next);}
        }
        let exactNext=next;
        if(next&&preferences.display==='decimal'){
          const exactKey=`${nextResult!.jobId}:fraction:${cursor}`;
          exactNext=cache.current.get(exactKey)??null;
          if(!exactNext){const exactPage=await api.trace(nextResult!.jobId,cursor-1,'fraction',preferences.precision,controller.signal);exactNext=exactPage.operations[0]??null;if(cache.current.size>=16)cache.current.delete(cache.current.keys().next().value!);if(exactNext)cache.current.set(exactKey,exactNext);}
        }
        if(live){setOperation(next);setExactOperation(exactNext);setRenderedCursor(cursor);setLoading(false);}
      }catch(e){if(live&&!aborted(e)){setPlaying(false);setLoading(false);setError(detail(e));}}
    }
    void update();return()=>{live=false;controller.abort();};
  },[result?.jobId,cursor,preferences.display,preferences.precision]);

  useEffect(()=>{
    const value=preferences.teachingMode&&!reducedMotion&&animate&&operation?0:1;
    setTransitionOperationId(operation?.id??null);
    settledOperation.current=null;
    progressRef.current=value;setTransitionProgress(value);
  },[operation?.id,animate,preferences.teachingMode,reducedMotion]);
  useEffect(()=>{
    if(!playing||reducedMotion||!preferences.teachingMode||!animate||loading||cursor!==renderedCursor||progressRef.current>=1)return;
    let last=performance.now();
    const timer=setInterval(()=>{const now=performance.now();progressRef.current=Math.min(1,progressRef.current+(now-last)/(2200/preferences.speed));last=now;setTransitionProgress(progressRef.current);},40);
    return()=>clearInterval(timer);
  },[playing,reducedMotion,preferences.teachingMode,animate,loading,cursor,renderedCursor,preferences.speed,operation?.id]);
  useEffect(()=>{
    if(!playing||!result||loading||cursor!==renderedCursor||transitionProgress<1||(preferences.teachingMode&&animate&&transitionOperationId!==operation?.id))return;
    if(cursor>=result.traceCount){setPlaying(false);return;}
    const timer=setTimeout(()=>{
      const next=cursor+1;setAnimate(true);setCursor(next);
      const boundary=result.boundaries.find(b=>b.index===next&&(b.phase==='ref'||b.phase==='rref'));
      if(boundary&&!preferences.teachingMode){setPlaying(false);setCheckpoint(boundary.phase==='ref'?'Row echelon form (REF) reached: entries below each pivot are zero. Read the matrix, then continue when ready.':'Reduced row echelon form (RREF) reached: each pivot is 1, with zeros everywhere else in its column. Read the matrix, then continue when ready.');}
      else if(next===result.traceCount&&!preferences.teachingMode)setPlaying(false);
      if(preferences.playbackMode==='single'&&!preferences.teachingMode)setPlaying(false);
    },900/preferences.speed+preferences.readingPause*1000);
    return()=>clearTimeout(timer);
  },[playing,result,cursor,renderedCursor,loading,transitionProgress,transitionOperationId,operation?.id,animate,preferences.speed,preferences.readingPause,preferences.playbackMode,preferences.teachingMode]);

  useEffect(()=>{
    if(!playing||!preferences.teachingMode||!animate||cursor!==renderedCursor||transitionProgress!==1||transitionOperationId!==operation?.id)return;
    if(settledOperation.current===operation?.id)return;
    settledOperation.current=operation?.id??null;
    const boundary=result?.boundaries.find(b=>b.index===cursor&&(b.phase==='ref'||b.phase==='rref'));
    if(boundary)setCheckpoint(boundary.phase==='ref'?'Row echelon form (REF) reached: entries below each pivot are zero. Read the matrix, then continue when ready.':'Reduced row echelon form (RREF) reached: each pivot is 1, with zeros everywhere else in its column. Read the matrix, then continue when ready.');
    if(boundary||preferences.playbackMode==='single'||cursor===result?.traceCount)setPlaying(false);
  },[playing,preferences.teachingMode,preferences.playbackMode,animate,cursor,renderedCursor,transitionProgress,transitionOperationId,operation?.id,result]);

  const seek=useCallback((value:number)=>{setPlaying(false);setAnimate(false);setCheckpoint(null);setCursor(Math.max(0,Math.min(result?.traceCount??generalResult?.traceCount??0,value)));},[result?.traceCount,generalResult?.traceCount]);
  const changeStage=useCallback((value:1|2|3)=>{if(value>1&&!result&&!generalResult)return;if(value===3&&!generalResult&&result?.status!=='invertible')return;setPlaying(false);setAnimate(false);setStage(value);},[result,generalResult]);
  const changePreferences=useCallback((patch:Partial<Preferences>)=>{const timingOnly=Object.keys(patch).every(key=>key==='speed'||key==='readingPause');if(!timingOnly){setPlaying(false);setAnimate(false);}setPreferences(p=>({...p,...patch}));},[]);
  const session=useMemo<WebSession>(()=>({
    format:'matrix-inverse-web',version:8,investigations,task,problem,preferences,
    position:{stage,cursor},exploration:{operations:learnerOperations},lessonId,input:inputDraft,study,
  }),[investigations,task,problem,preferences,stage,cursor,learnerOperations,lessonId,inputDraft,study]);
  const serializedSession=useMemo(()=>JSON.stringify(session),[session]);
  const lastSaved=useRef<string|null>(serializedSession);
  useEffect(()=>{
    if(pendingRecovery||rawRecovery||lastSaved.current===serializedSession) return;
    const save=()=>{
      if(lastSaved.current===serializedSession) return;
      const key=storeDraftRevision(serializedSession,history.persistenceSnapshot(),draftKey.current);
      setStorageFailed(key===null);
      if(key){
        draftKey.current=key;
        lastSaved.current=serializedSession;
      }
    };
    const timer=setTimeout(save,250);
    window.addEventListener('pagehide',save);
    return()=>{
      clearTimeout(timer);
      window.removeEventListener('pagehide',save);
    };
  },[serializedSession,pendingRecovery,rawRecovery,history]);
  useEffect(()=>{const settle=()=>{setPlaying(false);setAnimate(false);progressRef.current=1;setTransitionProgress(1);};window.addEventListener('resize',settle);return()=>window.removeEventListener('resize',settle);},[]);
  useEffect(()=>{const hidden=()=>{if(document.hidden){setPlaying(false);setAnimate(false);progressRef.current=1;setTransitionProgress(1);}};document.addEventListener('visibilitychange',hidden);return()=>document.removeEventListener('visibilitychange',hidden);},[]);
  useEffect(()=>()=>{generation.current++;stop();},[stop]);
  const open=useCallback((opened:WebSession,remember=true)=>{
    setRawRecovery(readRecoveryFailure());setInvestigations(opened.investigations??[]);
    if(remember)setPreviousSession(pendingRecovery??{format:'matrix-inverse-web',version:8,investigations,task:taskRef.current,problem:currentProblem.current,preferences:currentPreferences.current,position:{stage,cursor},exploration:{operations:learnerOperations},lessonId,input:inputRef.current,study:studyRef.current});
    taskRef.current=opened.task??'system';setTask(taskRef.current);
    const restoredInput=opened.input??gridDraft(opened.problem);history.update({problem:opened.problem,input:restoredInput});adoptProblem(opened.problem);setEditNotice('Session input replaced. Undo is available.');setInputDraft(restoredInput);inputRef.current=restoredInput;currentPreferences.current=opened.preferences;setPreferences(opened.preferences);
    setLearnerOperations(opened.exploration?.operations??[]);setLearnerVerified(!opened.exploration?.operations.length);setLessonId(opened.lessonId??null);setStudy(opened.study??emptyStudyRecord());
    if(opened.position.stage>1||opened.exploration?.operations.length){setPendingRecovery(opened);void solve({...opened.position,stage:opened.position.stage===1?2:opened.position.stage});}
  },[history,adoptProblem,solve,stage,cursor,pendingRecovery,learnerOperations,lessonId,investigations]);
  function resumeOtherDraft(draft:DraftRevision){
    draftKey.current=draft.key;
    setOtherDrafts(loadDraftRevisions().filter(item=>item.key!==draft.key));
    open(draft.session,false);
    setHistory(EditorHistory.restore(draft.history,{problem:draft.session.problem,input:draft.session.input??gridDraft(draft.session.problem)}));
  }
  return {setGeneralCursor:(value:number)=>{setCursor(value);setRenderedCursor(value);},task,changeTask:(next:WorkspaceTask)=>{if(next===taskRef.current)return;taskRef.current=next;setTask(next);generation.current++;stop();setResult(null);setGeneralResult(null);setOperation(null);setExactOperation(null);setClassification(null);setPlaying(false);setBusy(false);setStage(1);setCursor(0);setRenderedCursor(0);setPendingRecovery(null);},problem,preferences,stage,cursor,renderedCursor,result,exactInverse:exactInverse?.jobId===result?.jobId?exactInverse?.matrix:undefined,generalResult,operation,exactOperation,job,busy,playing,animate,loading,transitionProgress,reducedMotion,error,classification,classificationError,classifying,checkpoint,storageFailed,saved,pendingRecovery,editNotice,previousSession,
    otherDrafts,resumeOtherDraft,investigations,setInvestigations,validation,rawRecovery,discardRawRecovery:()=>{if(rawRecovery)setStorageFailed(!discardRawDraft(rawRecovery.raw,rawRecovery.key));setRawRecovery(readRecoveryFailure());},branchEpoch,restoreBranch:(operations:LearnerOperation[])=>{setStudy(current=>({...current,practiceDraft:null}));setLearnerOperations(operations);setLearnerVerified(false);setBranchEpoch(v=>v+1);},forkFromCursor:async()=>{
      if(!result||cursor>128)return;const id=result.jobId;const gen=generation.current;const operations:LearnerOperation[]=[];
      try{for(let start=0;start<cursor;start+=32){const page=await request<{operations:Operation[]}>(`/api/inverse/jobs/${id}/trace?start=${start}&count=${Math.min(32,cursor-start)}&display=fraction`);operations.push(...page.operations.map(({kind,target,source,factor})=>({kind,target,source,factor})));}
        if(gen!==generation.current)return;setLearnerOperations(operations);setLearnerVerified(false);setBranchEpoch(v=>v+1);setEditNotice(`Learner branch starts at generated step ${cursor}. Its operations are being replayed exactly.`);
      }catch(e){setError(detail(e));}
    },study,setStudy,inputDraft,changeInput,commitInput,switchInput,switchRetainedInput,applyGenerated,learnerOperations,learnerVerified,lessonId,setLessonId,setLearnerOperations,setLearnerVerified,
    changeProblem,changePreferences,changeStage,solve,cancel,classify,seek,open,session,undo,redo,canUndo:history.canUndo,canRedo:history.canRedo,commitEdit:()=>history.commit(),
    resumeRecovery:()=>{if(pendingRecovery)open(pendingRecovery,false);},continueRecovery:()=>{
      setPendingRecovery(null);
      if(learnerOperations.length&&(pendingRecovery?.task??'system')===taskRef.current) void solve({stage:2,cursor:0});
    },
    discardRecovery:()=>{lastSaved.current=null;changeProblem(initialProblem,{label:'Recovered draft discarded'});},
    restorePreviousSession:()=>{if(previousSession)open(previousSession);},
    play:()=>{if(result&&(cursor<result.traceCount||progressRef.current<1)&&!loading){setCheckpoint(null);setPlaying(true);}},pause:()=>{setPlaying(false);if(!preferences.teachingMode)setAnimate(false);}};
}
