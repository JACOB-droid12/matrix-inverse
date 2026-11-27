import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import type { CSSProperties } from 'react';
import { gsap } from 'gsap';
import { useGSAP } from '@gsap/react';
import { useWorkspace } from './useWorkspace';
import { download, parseSession } from './persistence';
import { MatrixView } from './components/MatrixView';
import { InputWorkspace } from './components/InputWorkspace';
import { MathText } from './components/MathText';
import { StageRail } from './components/StageRail';
import { PlaybackControls } from './components/PlaybackControls';
import { ResultPanel } from './components/ResultPanel';
import { Explanation } from './components/Explanation';
import { WorkspacePreferences } from './components/WorkspacePreferences';
import { RowWorking } from './components/RowWorking';
import { OperationHistory } from './components/OperationHistory';
import { ClassificationWorking } from './components/ClassificationWorking';
import { ExportActions } from './components/ExportActions';
import { LearningModes } from './components/LearningModes';
import type { LearningMode } from './components/LearningModes';
import { ExplorationPanel } from './components/ExplorationPanel';
const LessonLibrary=lazy(()=>import('./components/LessonLibrary').then(module=>({default:module.LessonLibrary})));
const GeometryLab=lazy(()=>import('./components/GeometryLab').then(module=>({default:module.GeometryLab})));
import {DeferredDetails,ToolVisibility} from './components/DeferredDetails';
import {WorkspaceNavigation, CompactNavigation} from './components/WorkspaceNavigation';
import {destinations, isCalculator, readWorkspaceLocation, workspaceHref} from './workspaceNavigation';
import type {Destination, WorkspaceLocation} from './workspaceNavigation';
import type {WebSession, WorkspaceTask} from './contracts';
import {GeneralAnswer,SingularEvidence,CandidateChecker} from './components/GeneralWorkspace';
import {InverseEditor,InverseAnswer} from './components/InverseWorkspace';
import {WhyInverse} from './components/WhyInverse';
import {InverseExamplePicker,InverseSetup,IdentityChecklist,OperationTeaching} from './components/InverseTeaching';
import {InverseMistakes} from './components/InverseMistakes';
import {editableShare} from './sharedSession';
import {request} from './api';
import type {SharedSnapshot} from './components/ShareWorkspace';
import {ShareWorkspace} from './components/ShareWorkspace';
const TransformationLab=lazy(()=>import('./components/TransformationLab'));
const RoadmapLab=lazy(()=>import('./components/RoadmapLab'));
import { PresentationTools } from './components/PresentationTools';
import { LearnerNotebook } from './components/LearnerNotebook';
const MistakeExercises=lazy(()=>import('./components/MistakeExercises').then(module=>({default:module.MistakeExercises})));
import {MathGlossary} from './components/MathGlossary';
import { ActiveLesson } from './components/ActiveLesson';
import { RecentSessions } from './components/RecentSessions';
import {learnerWorkingText} from './notebook';
import { useRecentWorkspace } from './useRecentWorkspace';
gsap.registerPlugin(useGSAP);

const learningTabs = [
  ['lessons', 'Lessons'],
  ['terms', 'Mathematical terms'],
  ['candidate', 'Check an inverse'],
  ['mistakes', 'Repair a mistake'],
  ['graphs', 'Graphs & what-if'],
] as const;

type LearningTab = typeof learningTabs[number][0];

const pageDescriptions: Record<Destination, string> = {
  inverse: 'Start with a square matrix. Follow each exact row operation.',
  system: 'Write your equations, follow the reduction, and check the solution.',
  reduction: 'Reduce a matrix to find its pivots, rank, and nullspace.',
  understand: 'See what a matrix does to space and how its inverse undoes it.',
  investigations: 'Compare matrices and see what changes when you vary the input.',
  learning: 'Work through an example, try a challenge, or look up a term.',
  study: 'Keep notes, revisit steps, and reopen your saved work.',
};

export function App() {
  const w=useWorkspace();const root=useRef<HTMLDivElement>(null);const input=useRef<HTMLInputElement>(null);
  const [page, setPage] = useState(() => readWorkspaceLocation(location));
  const [visited, setVisited] = useState(() => new Set<Destination>([page.destination]));
  const [learningTab, setLearningTab] = useState<LearningTab>('lessons');
  const [visitedLearning, setVisitedLearning] = useState(() => new Set<LearningTab>(['lessons']));
  const [notice, setNotice] = useState('');
  const [learningMode, setLearningMode] = useState<LearningMode>('watch');
  const [guidance, setGuidance] = useState(true);
  const [split,setSplit]=useState(false);const [focus,setFocus]=useState(false);const [presenting,setPresenting]=useState(false);
  const activeProblem = w.validation.state === 'ready' ? w.validation.preview.problem : w.problem;
  const inputLocked = w.validation.state !== 'ready';
  const recovery = Boolean(w.pendingRecovery || w.rawRecovery);
  const busy = w.busy || w.classifying;
  const calculator = isCalculator(page.destination);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const pendingFocus = useRef<'heading' | 'matrix' | null>(null);
  const destinationDisabled = (destination: Destination) =>
    isCalculator(destination) && destination !== w.task && (busy || recovery);

  function showPage(next: WorkspaceLocation, historyMode: 'push' | 'replace' | 'none', focusTarget: 'heading' | 'matrix' | null = 'heading') {
    const href = workspaceHref(next);
    if (href !== location.pathname + location.search) {
      if (historyMode === 'push') history.pushState(null, '', href);
      if (historyMode === 'replace') history.replaceState(null, '', href);
    }
    pendingFocus.current = focusTarget;
    setVisited(previous => previous.has(next.destination) ? previous : new Set([...previous, next.destination]));
    setPage(next);
  }

  function navigate(next: WorkspaceLocation, historyMode: 'push' | 'none' = 'push') {
    if (destinationDisabled(next.destination)) {
      if (historyMode === 'none') history.replaceState(null, '', workspaceHref(page));
      return;
    }
    if (page.destination === next.destination && page.studyTab === next.studyTab) return;
    w.pause();
    setFocus(false);
    if (isCalculator(next.destination) && next.destination !== w.task) w.changeTask(next.destination);
    showPage(next, historyMode);
  }

  function openWorkspace(session: WebSession, historyMode: 'push' | 'replace' = 'push') {
    w.open(session);
    showPage({ destination: session.task ?? 'system', studyTab: 'notebook' }, historyMode);
  }

  function showRecoveredCalculator(session:WebSession) {
    const destination=session.task??'system';
    if(calculator&&page.destination!==destination) showPage({destination,studyTab:'notebook'},'replace');
  }

  const recent = useRecentWorkspace(w.session, recovery, openWorkspace, name => w.setStudy(current => ({...current,name})));
  const navigation = {
    current: page,
    onNavigate: navigate,
    disabled: destinationDisabled,
  };

  useEffect(() => {
    const onPopState = () => navigate(readWorkspaceLocation(location), 'none');
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  });

  useEffect(() => {
    if (recovery || new URLSearchParams(location.search).has('copy')) return;
    if (isCalculator(page.destination) && page.destination !== w.task) {
      showPage({ ...page, destination: w.task }, 'replace', null);
    }
  }, [recovery, page, w.task]);

  const importCopy = useRef(new URLSearchParams(location.search).get('copy'));
  useEffect(() => {
    const key = importCopy.current;
    if (!key || recovery) return;
    const controller = new AbortController();
    request<SharedSnapshot>(`/api/shares/${encodeURIComponent(key)}`, { signal: controller.signal }).then(snapshot => {
      if (controller.signal.aborted) return;
      importCopy.current = null;
      recent.startNew();
      openWorkspace(editableShare(snapshot), 'replace');
      setNotice('An editable copy is open. Your previous session is available to restore.');
    }).catch(error => {
      if (!controller.signal.aborted) {
        importCopy.current = null;
        history.replaceState(null, '', workspaceHref(page));
        setNotice(error instanceof Error ? error.message : 'Could not copy this workspace.');
      }
    });
    return () => controller.abort();
  }, [recovery]);

  useEffect(() => {
    const target = pendingFocus.current;
    pendingFocus.current = null;
    if (!target) return;
    if (target === 'matrix') {
      const entry = root.current?.querySelector<HTMLElement>('[data-entry="a-0-0"], #entry-a-0-0');
      if (entry) { entry.focus(); return; }
    }
    headingRef.current?.focus();
    window.scrollTo(0, 0);
  }, [page]);

  function chooseMode(mode: LearningMode) { w.pause(); setLearningMode(mode); }
  function chooseStage(stage: 1 | 2 | 3) { w.pause(); setLearningMode('watch'); w.changeStage(stage); }
  function chooseCalculator(destination: WorkspaceTask) { navigate({ destination, studyTab: 'notebook' }); }
  function returnToCalculator() { showPage({ destination: w.task, studyTab: 'notebook' }, 'push'); }
  function applyStudyMatrix(problem: typeof activeProblem, label: string) {
    w.changeProblem(problem, { label, activateGrid: true });
    w.commitEdit();
    showPage({ destination: w.task, studyTab: 'notebook' }, 'push', 'matrix');
  }
  useEffect(() => { setLearningMode('watch'); }, [w.result?.jobId]);
  useEffect(() => { document.title = `${destinations[page.destination].label} · Matrix Inverse`; }, [page.destination]);
  useEffect(()=>{document.documentElement.dataset.theme=w.preferences.theme;},[w.preferences.theme]);
  useEffect(()=>{document.documentElement.dataset.reducedMotion=String(w.reducedMotion);},[w.reducedMotion]);
  useGSAP(()=>{
    if(w.reducedMotion || !calculator)return;
    const media=gsap.matchMedia();
    media.add('(prefers-reduced-motion: no-preference)',()=>{
      gsap.fromTo('.stage-content',{opacity:.85,y:4},{opacity:1,y:0,duration:.2,ease:'power2.out'});
    });
    return()=>media.revert();
  },{scope:root,dependencies:[w.stage,w.reducedMotion,learningMode,calculator],revertOnUpdate:true});
  const previousStage=useRef(w.stage);
  useEffect(()=>{
    if(previousStage.current===w.stage)return;
    const heading=root.current?.querySelector<HTMLElement>('.stage-content h2');
    if(heading && calculator){
      heading.tabIndex=-1;
      heading.focus({preventScroll:true});
      if(w.task==='inverse'&&w.stage===2){
        root.current?.querySelector<HTMLElement>('.workspace-toolbar')?.scrollIntoView({block:'start',behavior:'instant'});
      }
    }
    previousStage.current=w.stage;
  },[w.stage,w.task,calculator]);
  const teaching=Boolean(w.preferences.teachingMode&&w.animate&&w.operation&&!w.reducedMotion);
  const matrix=teaching&&w.transitionProgress<.45?w.operation!.before:w.operation?.after??w.result?.initial??[];
  const motion=w.animate&&!w.reducedMotion&&(!teaching||w.transitionProgress>=.45)&&(!teaching||w.playing);
  async function openFile(file:File|undefined){
    if(!file)return;
    try{if(file.size>512*1024)throw new Error('This session exceeds the 512 KB limit.');const session=parseSession(await file.text());recent.startNew();openWorkspace(session);setNotice('Session opened. Use Edit history to undo input changes, or Restore previous session to return to your previous work.');}
    catch(e){setNotice(e instanceof Error?e.message:'This file could not be opened.');}
    if(input.current)input.current.value='';
  }
  useEffect(()=>{
    const keyboard=(event:KeyboardEvent)=>{
      const target=event.target as HTMLElement|null;
      if(!calculator || target?.closest('input,textarea,select,button,a,dialog,[contenteditable="true"]'))return;
      if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='z'){event.preventDefault();event.shiftKey?w.redo():w.undo();return;}
      if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='y'){event.preventDefault();w.redo();return;}
      if(learningMode!=='watch'||w.stage!==2||!w.result||event.ctrlKey||event.metaKey||event.altKey||event.repeat)return;
      if(event.code==='Space'){event.preventDefault();w.playing?w.pause():w.play();}
      if(event.key==='ArrowLeft'){event.preventDefault();w.seek(w.cursor-1);}
      if(event.key==='ArrowRight'){event.preventDefault();w.seek(w.cursor+1);}
    };
    window.addEventListener('keydown',keyboard);return()=>window.removeEventListener('keydown',keyboard);
  },[w,learningMode,calculator]);
  return <div className={`app-shell${focus?' is-focus-workspace':''}`} ref={root} data-reduced-motion={w.reducedMotion} style={{'--math-zoom':w.preferences.mathZoom??1} as CSSProperties}>
    <a className="skip-link" href="#workspace">Skip to workspace</a>
    <div className="workspace-frame">
    <header className="app-nav">
      <CompactNavigation {...navigation}/>
      <a className="wordmark workspace-wordmark" href="#workspace"><span className="brand-mark" aria-hidden="true">[ I ]</span> Matrix Inverse</a>
      <nav aria-label="Workspace actions">
      <button className="nav-action" disabled={busy || recovery} onClick={()=>input.current?.click()}>Open session</button>
      <button className="nav-action" onClick={()=>{download(new Blob([JSON.stringify(w.pendingRecovery??w.session,null,2)],{type:'application/json'}),'matrix-inverse.session.json');setNotice('Session copy download started. Keep the downloaded file to preserve your work.');}}>Save session</button>
      <WorkspacePreferences preferences={w.preferences} onChange={w.changePreferences}>
        <label><span><strong>Number display</strong><small>Calculations stay exact.</small></span><select aria-label="Display" value={w.preferences.display} onChange={e=>w.changePreferences({display:e.target.value as 'fraction'|'decimal'})}><option value="fraction">Fractions</option><option value="decimal">Decimals</option></select></label>
        {w.preferences.display==='decimal'&&<label><span><strong>Significant digits</strong></span><select aria-label="Significant digits" value={w.preferences.precision} onChange={e=>w.changePreferences({precision:Number(e.target.value)})}>{Array.from({length:15},(_,i)=><option key={i} value={i+1}>{i+1}</option>)}</select></label>}
        <label><span><strong>Matrix blocks</strong><small>Show A and I as separate blocks.</small></span><input aria-label="Separate matrix blocks" type="checkbox" checked={split} onChange={e=>setSplit(e.target.checked)}/></label>
        <div className="view-action-row"><button className="nav-action" aria-pressed={focus} onClick={()=>setFocus(v=>!v)}>{focus?'Exit focus view':'Focus on the matrix'}</button><button className="theme-switch" aria-label={`Switch to ${w.preferences.theme==='light'?'dark':'light'} theme`} onClick={()=>w.changePreferences({theme:w.preferences.theme==='light'?'dark':'light'})}>{w.preferences.theme==='light'?'Dark':'Light'}</button><PresentationTools active={presenting} onChange={active=>{setPresenting(active);if(active){const details=root.current?.querySelector<HTMLDetailsElement>('.workspace-preferences');if(details)details.open=false;}else{requestAnimationFrame(()=>root.current?.querySelector<HTMLElement>('.workspace-preferences>summary')?.focus());}}} onPause={w.pause}/></div>
      </WorkspacePreferences>
    </nav><input ref={input} type="file" accept=".json,application/json" hidden onChange={e=>void openFile(e.target.files?.[0])}/></header>
    <WorkspaceNavigation {...navigation}/>
    <main id="workspace" tabIndex={-1}>
      <header className="workspace-page-header">
        <h1 ref={headingRef} tabIndex={-1}>{destinations[calculator && recovery ? w.task : page.destination].label}</h1>
        {!calculator&&<p>{pageDescriptions[page.destination]}</p>}
      </header>
      {w.rawRecovery&&<div className="recovery-banner"><span>Your saved draft could not be opened: {w.rawRecovery.error} Download a copy before discarding it. It will stay protected until you choose.</span><button onClick={()=>download(new Blob([w.rawRecovery!.raw],{type:'application/json'}),'matrix-inverse-recovered-raw.json')}>Download protected draft</button><button onClick={w.discardRawRecovery}>Discard protected draft</button></div>}{w.pendingRecovery&&<div className="recovery-banner"><span>Your previous input is restored. Resume returns to your saved step. Continue keeps the input without returning to that step. Your saved session stays protected until you choose.</span><button onClick={()=>{if(w.pendingRecovery){w.resumeRecovery();showRecoveredCalculator(w.pendingRecovery);}}} disabled={w.busy}>Resume saved session</button><button onClick={w.continueRecovery}>Continue with restored input</button><button onClick={w.discardRecovery}>Discard draft and load example</button></div>}
      {w.pendingRecovery&&w.otherDrafts.length>0&&<div className="replacement-recovery" aria-label="Other saved drafts">
        <span>Other drafts saved by this browser</span>
        <ul>{w.otherDrafts.map(draft=><li key={draft.key}>
          <span>{draft.session.study?.name||destinations[draft.session.task??'system'].label} · {new Date(draft.updatedAt).toLocaleString()}</span>{' '}
          <button className="nav-action" disabled={busy} onClick={()=>{w.resumeOtherDraft(draft);showRecoveredCalculator(draft.session);}}>Resume other saved draft</button>
        </li>)}</ul>
      </div>}
      {w.previousSession&&<div className="replacement-recovery"><span>A previous session is available.</span><button className="nav-action" disabled={busy || recovery} onClick={()=>{w.restorePreviousSession();showPage({destination:w.previousSession?.task??'system',studyTab:'notebook'},'push');}}>Restore previous session</button></div>}
      {notice&&(!calculator||w.task==='inverse'||!(learningMode==='watch'&&w.result&&(w.stage===3||(w.stage===2&&w.result.status==='singular'))))&&<p className="notice" role="status">{notice}</p>}
      {w.storageFailed&&<p className="notice" role="status">Your draft or edit history could not be saved in this browser. Choose Save session to download a copy of your work.</p>}
      {!calculator && <div className="active-problem-strip">
        <div><strong>Current workspace</strong><span>{destinations[w.task].label} · {activeProblem.a.length} × {activeProblem.a[0].length}{inputLocked ? ' · Input needs checking' : ''}</span></div>
        <button className="button button-secondary" onClick={returnToCalculator}>Back to workspace</button>
      </div>}
      {busy && <div className="workspace-job">
        <span role="status">{w.classifying ? 'Checking the original equations…' : w.job?.state === 'queued' ? 'Waiting for a calculation worker…' : 'Calculating exactly…'}</span>
        <button className="button button-secondary" onClick={w.cancel}>Cancel current job</button>
      </div>}
      <div hidden={!calculator} className="calculator-page"><ToolVisibility.Provider value={calculator}>
      <div className="workspace-toolbar" hidden={w.task==='reduction'||Boolean(w.generalResult)||w.problem.a.length!==w.problem.a[0].length}>{!w.generalResult&&w.task!=='reduction'&&w.problem.a.length===w.problem.a[0].length&&<StageRail inverseOnly={w.task==='inverse'} stage={w.stage} onChange={chooseStage} hasResult={Boolean(w.result)} canSolve={w.result?.status==='invertible'} singular={w.result?.status==='singular'}/>}{w.result&&w.stage!==1&&<LearningModes mode={learningMode} onChange={chooseMode} disabled={w.busy||w.classifying}/>}</div>
      {w.preferences.display==='decimal'&&<p className="display-note">Decimal values may be rounded. Computation and verification use exact fractions.</p>}
      <ActiveLesson lessonId={w.lessonId}/>{!w.learnerVerified&&w.learnerOperations.length>0&&<p className="notice" role="status">Your saved row operations still need checking. Your input and notes continue saving. Choose Explore to retry the check or discard those operations.</p>}
      <div className="stage-content" id="activity-workspace" role={w.result&&w.stage!==1?'tabpanel':undefined} aria-labelledby={w.result&&w.stage!==1?`mode-${learningMode}`:undefined}>
        {w.stage===1&&w.task==='inverse'&&<div className="inverse-entry-layout">
          <InverseEditor task={w.task} onTask={chooseCalculator} problem={w.problem} onChange={w.changeProblem}
            onCommit={w.commitEdit} onSolve={()=>void w.solve()} onCancel={w.cancel}
            busy={w.busy} locked={w.busy||recovery} error={w.error}
            actions={<InverseExamplePicker disabled={w.busy||recovery} onExample={problem=>{
              w.commitEdit();
              w.changeProblem(problem,{label:'Inverse example loaded',activateGrid:true});
              w.commitEdit();
            }}/>}/>
          <InverseSetup problem={w.problem}/>
        </div>}
        {w.stage===1&&w.task==='reduction'&&<InverseEditor task={w.task} onTask={chooseCalculator} problem={w.problem} onChange={w.changeProblem} onCommit={w.commitEdit} onSolve={()=>void w.solve()} onCancel={w.cancel} busy={w.busy} locked={w.busy||Boolean(w.pendingRecovery||w.rawRecovery)} error={w.error}/>}
        {w.stage===1&&w.task==='system'&&<div className="input-workspace"><InputWorkspace workspace={w} methodGuide={<details className="method-guide"><summary>How the inverse method works</summary><div className="method-guide-body"><div className="method-equations"><MathText tex="AX=B"/><MathText tex={'[A\\mid I] \\longrightarrow [I\\mid A^{-1}]'}/><MathText tex="X=A^{-1}B"/></div><p>Apply each row operation to both blocks. The identity matrix I has 1s on its diagonal and 0s elsewhere. When A becomes I, the right block is A⁻¹. Multiply A⁻¹ by B, then check the solution in the original equations.</p><p>If A cannot become I, it has no inverse. You can still check whether the original equations have solutions.</p></div></details>} tools={<div className="input-support"><details className="problem-edit-history"><summary>Edit history</summary><div className="problem-history-actions"><button className="button button-secondary" onClick={w.undo} disabled={!w.canUndo||Boolean(w.pendingRecovery)}>Undo problem change</button><button className="button button-secondary" onClick={w.redo} disabled={!w.canRedo||Boolean(w.pendingRecovery)}>Redo problem change</button>{w.editNotice&&<span role="status">{w.editNotice}</span>}</div></details></div>}/></div>}
        {w.stage===1&&<div className="problem-history-actions"><button className="nav-action" disabled={!w.canUndo||w.busy||Boolean(w.pendingRecovery||w.rawRecovery)} onClick={w.undo}>Undo edit</button><button className="nav-action" disabled={!w.canRedo||w.busy||Boolean(w.pendingRecovery||w.rawRecovery)} onClick={w.redo}>Redo edit</button>{w.editNotice&&<p role="status">{w.editNotice}</p>}</div>}
        {w.generalResult&&w.stage!==1&&<GeneralAnswer initialCursor={w.cursor} onPosition={w.setGeneralCursor} result={w.generalResult} reducedMotion={w.reducedMotion} speed={w.preferences.speed} onEdit={()=>w.changeStage(1)}/>}
        {learningMode==='watch'&&w.stage===2&&w.result&&<>
          {w.result.status==='singular'&&w.task==='inverse'&&<InverseAnswer result={w.result} reducedMotion={w.reducedMotion} onReview={()=>chooseStage(2)} onSystem={()=>chooseCalculator('system')}/>}{w.result.status==='singular'&&w.task==='system'&&<ResultPanel result={w.result} classification={w.classification} onClassify={()=>void w.classify()} classifying={w.classifying} classificationError={w.classificationError?.message} display={w.preferences.display} actions={<><div id="result-actions"/>{notice&&<p className="action-notice" role="status">{notice}</p>}</>}/>}
          {w.classification&&w.classification.kind!=='unique'&&<details className="classification-lesson"><summary>Show how the solution check was done</summary><ClassificationWorking classification={{...w.classification,labels:w.result.labels}}/></details>}
          <div className="trace-heading"><h2 tabIndex={-1}>{w.result.status==='singular'?'See why reduction stops':'Turn A into the identity.'}</h2><button className="nav-action" aria-expanded={guidance&&!focus} aria-controls="watch-guidance" onClick={()=>setGuidance(v=>!v)}>{guidance&&!focus?'Hide guidance':'Show guidance'}</button></div>
          <div className={`study-workspace${guidance&&!focus?'':' is-math-only'}`}><div className="matrix-workspace" aria-busy={w.loading}>
            <div className="trace-meta visually-hidden">{w.result.status==='singular'?'[ A | I ]: A cannot become I':'[ A | I ] → [ I | A⁻¹ ]'}</div>
            {teaching&&<p className="teaching-status" data-progress={w.transitionProgress.toFixed(3)}>{w.transitionProgress<.2?'Inspect the starting matrix':w.transitionProgress<.45?'Identify the rows and exact factor':w.transitionProgress<.85?'Show the recorded result':'Review the completed operation'}{!w.playing&&w.transitionProgress<1?' — paused':''}</p>}
            {split?<div className="matrix-blocks"><MatrixView matrix={matrix.map(row=>row.slice(0,w.result!.size))} label={w.result.status==='singular'?'Coefficient block A':'Coefficient block A → I'} operation={w.operation} exactOperation={w.exactOperation} animate={motion} speed={w.preferences.speed} reducedMotion={w.reducedMotion} paused={Boolean(w.preferences.teachingMode&&!w.playing&&w.animate)}/><MatrixView matrix={matrix.map(row=>row.slice(w.result!.size))} label={w.result.status==='singular'?'Attached identity block':'Identity block I → A⁻¹'} columnOffset={w.result.size} operation={w.operation} exactOperation={w.exactOperation} animate={motion} speed={w.preferences.speed} reducedMotion={w.reducedMotion} paused={Boolean(w.preferences.teachingMode&&!w.playing&&w.animate)}/></div>:<MatrixView matrix={matrix} label="Full augmented matrix [A | I]" split={w.result.size} operation={w.operation} exactOperation={w.exactOperation} animate={motion} speed={w.preferences.speed} reducedMotion={w.reducedMotion} paused={Boolean(w.preferences.teachingMode&&!w.playing&&w.animate)}/>}
            <PlaybackControls cursor={w.cursor} renderedCursor={w.renderedCursor} total={w.result.traceCount} playing={w.playing} onPlay={w.play} onPause={w.pause} onSeek={w.seek} speed={w.preferences.speed} onSpeed={v=>w.changePreferences({speed:v})} readingPause={w.preferences.readingPause} onReadingPause={v=>w.changePreferences({readingPause:v})} loading={w.loading} onReplay={()=>w.seek(0)} onEnd={()=>w.seek(w.result!.traceCount)} canResume={w.transitionProgress<1}/>
            {w.checkpoint&&<p className="checkpoint" role="status">{w.checkpoint}</p>}
            {w.task==='inverse'&&w.result.status==='invertible'&&w.cursor<w.result.traceCount&&<button className="button button-secondary solution-action" onClick={()=>chooseStage(3)}>Skip to answer</button>}
            {w.cursor===w.result.traceCount&&w.result.status==='invertible'&&<button className="button button-primary solution-action" onClick={()=>w.changeStage(3)}>{w.task==='inverse'?'View inverse result':'Continue to X = A⁻¹B'}</button>}
          </div><div id="watch-guidance" hidden={!guidance||focus}><Explanation operation={w.operation} cursor={w.renderedCursor} result={w.result}/>{w.task==='inverse'&&<><OperationTeaching operation={w.exactOperation}/><IdentityChecklist size={w.result.size} matrix={w.exactOperation?(teaching&&w.transitionProgress<.45?w.exactOperation.before:w.exactOperation.after):w.problem.a}/></>}</div></div>
          {w.operation&&<DeferredDetails className="trace-comparison" title="Compare before and after" key={w.operation.id}>
            <div className="reduction-comparison">
              <MatrixView matrix={w.operation.before} split={w.result.size} label="Before the operation" animate={false}/>
              <MatrixView matrix={w.operation.after} split={w.result.size} label="After the operation" animate={false}/>
            </div>
            {w.exactOperation&&<details className="row-working-disclosure">
              <summary>Show exact row arithmetic</summary>
              <RowWorking operation={w.exactOperation}/>
            </details>}
          </DeferredDetails>}
          <details className="trace-working-details"><summary>Working details</summary>
          <details className="operation-history-disclosure"><summary>Browse operation history and checkpoints</summary><OperationHistory result={w.result} cursor={w.renderedCursor} onSeek={w.seek}/></details></details>
        </>}
        {learningMode==='watch'&&w.stage===3&&w.result&&w.task==='inverse'&&<InverseAnswer result={w.result} exactInverse={w.exactInverse} reducedMotion={w.reducedMotion} onReview={()=>chooseStage(2)} onSystem={()=>chooseCalculator('system')}/>}
        {learningMode==='watch'&&w.stage===3&&w.result&&w.task==='system'&&<ResultPanel result={w.result} exactInverse={w.exactInverse} classification={w.classification} onClassify={()=>void w.classify()} classifying={w.classifying} display={w.preferences.display} actions={<><div id="result-actions"/>{notice&&<p className="action-notice" role="status">{notice}</p>}</>}/>}
        {w.result&&w.stage!==1&&<div hidden={learningMode==='watch'} className="learner-workspace"><ExplorationPanel key={`${w.result.jobId}:${w.branchEpoch}`} jobId={w.result.jobId} activity={learningMode==='practice'?'practice':'explore'} active={calculator&&learningMode!=='watch'} onActivityChange={chooseMode} initialOperations={w.learnerOperations} onChange={w.setLearnerOperations} savedPractice={w.study.practiceDraft} onPracticeDraft={practiceDraft=>w.setStudy(current=>({...current,practiceDraft}))} onValidationChange={w.setLearnerVerified} disabled={w.busy||w.classifying}/></div>}
      </div>
      {w.result?.status==='singular'&&<SingularEvidence problem={w.problem} disabled={w.busy} reducedMotion={w.reducedMotion}/>}
      {w.task!=='reduction'&&<WhyInverse operation={w.exactOperation}/>}
      {w.error&&w.stage!==1&&<div className="notice" role="alert"><p>{w.error.message}</p><button className="button button-secondary" onClick={()=>void w.solve({stage:w.stage,cursor:w.cursor})}>Recalculate this problem</button><button className="nav-action" onClick={()=>w.changeStage(1)}>Edit input</button></div>}
      <div id="workspace-actions" className="workspace-actions-host"/>
      {w.result&&<ExportActions targetId={learningMode==='watch'&&(w.stage===3||(w.stage===2&&w.result.status==='singular'))?'result-actions':'workspace-actions'} hideAnswer={w.task==='inverse'&&w.stage===3&&learningMode==='watch'&&Boolean(w.result.inverse)} showAnswer={learningMode==='watch'&&(w.stage===3||Boolean(w.classification))} learnerText={learnerWorkingText(w.problem,w.study,w.learnerOperations,w.learnerVerified,{includeNotes:true,includeBookmarks:true})} jobId={w.result.jobId} classificationJobId={w.classification?.jobId} classifying={w.classifying} preferences={w.preferences} onNotice={setNotice} onEdit={()=>w.changeStage(1)} stage={w.stage}/>}
      <ShareWorkspace workspace={w}/>
      </ToolVisibility.Provider></div>
      {visited.has('understand')&&<div hidden={page.destination!=='understand'} className="destination-content">
        <ToolVisibility.Provider value={page.destination==='understand'}>
          <Suspense fallback={<p role="status">Opening the transformation view…</p>}>
            {inputLocked ? <p className="notice">Validate your current input to explore its transformation.</p> :
              <TransformationLab matrix={activeProblem.a} reducedMotion={w.reducedMotion}/>}
          </Suspense>
          <WhyInverse operation={inputLocked?null:w.exactOperation}/>
        </ToolVisibility.Provider>
      </div>}
      {visited.has('investigations')&&<div hidden={page.destination!=='investigations'} className="destination-content">
        <ToolVisibility.Provider value={page.destination==='investigations'}>
          <Suspense fallback={<p role="status">Opening matrix investigations…</p>}>
            <RoadmapLab recipes={w.investigations}
              onRecipes={recipes=>{parseSession(JSON.stringify({...w.session,investigations:recipes}));w.setInvestigations(recipes);}}
              inputIdentity={w.validation.identity}
              inputStatus={w.validation.state==='ready'?'Input ready':w.validation.state==='pending'?'Validating current input…':w.validation.failure.message}
              onRecord={text=>{if(w.study.notes.length+text.length+2>5000)return false;w.setStudy(current=>({...current,notes:current.notes?current.notes+'\n\n'+text:text}));return true;}}
              problem={activeProblem} disabled={busy||inputLocked||recovery} reducedMotion={w.reducedMotion}
              onApply={(problem, restoring)=>{if(restoring){w.changeProblem(problem,{label:'Investigation setup restored',activateGrid:true});w.commitEdit();}else applyStudyMatrix(problem,'Investigation matrix applied');}}/>
          </Suspense>
        </ToolVisibility.Provider>
      </div>}
      {visited.has('learning')&&<div hidden={page.destination!=='learning'} className="destination-content">
        <nav className="destination-tabs" aria-label="Learning tools">
          {learningTabs.map(([key,label])=><button key={key} aria-current={learningTab===key?'true':undefined}
            onClick={()=>{setLearningTab(key);setVisitedLearning(previous=>new Set([...previous,key]));}}>{label}</button>)}
        </nav>
        <Suspense fallback={<p role="status">Opening learning tool…</p>}>
          <div hidden={learningTab!=='lessons'}>
            <LessonLibrary disabled={busy||recovery||recent.busy} onStart={lesson=>{
              recent.startNew();
              openWorkspace({format:'matrix-inverse-web',version:3,problem:lesson.problem,preferences:w.preferences,position:{stage:1,cursor:0},exploration:{operations:[]},lessonId:lesson.id});
              setNotice(`${lesson.title} loaded. Work at your own pace; this activity is not graded.`);
            }} onResume={lesson=>recent.resumeLesson(lesson.id)} resumeLessonIds={recent.entries.flatMap(entry=>entry.lessonId?[entry.lessonId]:[])}/>
          </div>
          {visitedLearning.has('terms')&&<div hidden={learningTab!=='terms'}><MathGlossary/></div>}
          {visitedLearning.has('candidate')&&<div hidden={learningTab!=='candidate'}>
            <CandidateChecker problem={activeProblem} inputIdentity={w.validation.identity} disabled={inputLocked||busy||recovery||page.destination!=='learning'||learningTab!=='candidate'} reducedMotion={w.reducedMotion}/>
          </div>}
          {visitedLearning.has('mistakes')&&<div hidden={learningTab!=='mistakes'}>
            <MistakeExercises initialDrafts={w.study.mistakeDrafts} onDraftsChange={mistakeDrafts=>w.setStudy(current=>({...current,mistakeDrafts}))}/>
            {w.task==='inverse'&&<InverseMistakes/>}
          </div>}
          {visitedLearning.has('graphs')&&<div hidden={learningTab!=='graphs'}>
            <ToolVisibility.Provider value={page.destination==='learning'&&learningTab==='graphs'}>
              <GeometryLab validInput={!inputLocked} problem={activeProblem} disabled={inputLocked||busy||recovery} onApply={problem=>applyStudyMatrix(problem,'What-if system applied')}/>
            </ToolVisibility.Provider>
          </div>}
        </Suspense>
      </div>}
      {visited.has('study')&&<div hidden={page.destination!=='study'} className="destination-content">
        <nav className="destination-tabs" aria-label="Study views">
          <button aria-current={page.studyTab==='notebook'?'page':undefined} onClick={()=>navigate({destination:'study',studyTab:'notebook'})}>Notebook</button>
          <button aria-current={page.studyTab==='saved'?'page':undefined} onClick={()=>navigate({destination:'study',studyTab:'saved'})}>Saved workspaces</button>
        </nav>
        <div hidden={page.studyTab!=='notebook'}>
          <LearnerNotebook study={w.study} disabled={recovery} onChange={w.setStudy} cursor={w.renderedCursor} branchCursor={w.learnerOperations.length} operations={w.learnerOperations} verified={w.learnerVerified} problem={w.problem}
            onSeek={!busy&&(w.result||w.generalResult)?cursor=>{chooseStage(2);if(w.generalResult)w.setGeneralCursor(cursor);else w.seek(cursor);returnToCalculator();}:undefined}
            onRestoreBranch={!busy&&!recovery&&w.result?operations=>{w.pause();w.restoreBranch(operations);setLearningMode('explore');returnToCalculator();}:undefined}
            onForkGenerated={!busy&&!recovery&&w.result?()=>{w.pause();void w.forkFromCursor();setLearningMode('explore');returnToCalculator();}:undefined}
            onCheckpoint={!recovery&&!busy&&!recent.busy?()=>void recent.checkpoint():undefined}/>
        </div>
        <div hidden={page.studyTab!=='saved'}>
          <RecentSessions removed={recent.removed} onRestoreRemoved={id=>void recent.restoreRemoved(id)} entries={recent.entries}
            onRestore={(id,revision)=>void recent.restore(id,revision)} onDiscard={id=>void recent.discard(id)} onRefresh={()=>void recent.refresh()}
            onRename={(id,name,revision)=>void recent.rename(id,name,revision)} onDuplicate={(id,revision)=>void recent.duplicate(id,revision)}
            onDownload={(id,revision)=>void recent.downloadSaved(id,revision)} busy={recent.busy||busy||recovery} status={recent.status}
            onCheckpoint={()=>void recent.checkpoint()}/>
        </div>
      </div>}
      {recent.status&&!(page.destination==='study'&&page.studyTab==='saved')&&<p className="notice" role="status">{recent.status}</p>}
    </main><footer className="app-footer"><span>Matrix Inverse</span><details><summary>How your work is stored</summary><p>Drafts and notes are saved in this browser. Entered numbers and equations are sent to the server for validation and calculation. Creating a share link stores only the selected snapshot for 30 days. Anyone with that link can read it; keep its revocation key to remove access.</p></details></footer>
    </div>
  </div>;
}
