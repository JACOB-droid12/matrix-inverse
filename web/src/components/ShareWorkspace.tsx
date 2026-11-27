import {useCallback,useEffect,useRef,useState} from 'react';
import type {GeneralResult,InverseResult,Operation,Problem,WorkspaceTask} from '../contracts';
import type {useWorkspace} from '../useWorkspace';
import {request} from '../api';
import {MathValue} from './MathText';
import {MatrixView} from './MatrixView';
import {WhyInverse} from './WhyInverse';
import {CopyInverse,InverseChecks} from './InverseWorkspace';
import {forgetOwnedLink,isOwnedLinkStorageKey,loadOwnedLinks,rememberOwnedLink} from '../shareStorage';
import type {OwnedLink} from '../shareStorage';
import './ShareWorkspace.css';

export interface SharedSnapshot {schema:1|2;general?:GeneralResult;engineVersion:string;task:WorkspaceTask;problem:Problem;result:InverseResult|null;operation:Operation|null;cursor:number;expiresAt:number;}
interface CreatedLink {id:string;revokeToken:string;expiresAt:number;}

export function ShareWorkspace({workspace:w}:{workspace:ReturnType<typeof useWorkspace>}){
  const [expanded,setExpanded]=useState(false),[includeStep,setIncludeStep]=useState(false),[busy,setBusy]=useState(false),[notice,setNotice]=useState(''),[links,setLinks]=useState<OwnedLink[]>(loadOwnedLinks);
  const unsaved=useRef<OwnedLink[]>([]);
  const revokedHere=useRef(new Set<string>());
  const refreshLinks=useCallback(()=>{
    setLinks([...unsaved.current,...loadOwnedLinks()].filter(link=>!revokedHere.current.has(link.id)));
  },[]);
  useEffect(()=>{
    function onStorage(event:StorageEvent){
      if(isOwnedLinkStorageKey(event.key)) refreshLinks();
    }
    window.addEventListener('storage',onStorage);
    refreshLinks();
    return()=>window.removeEventListener('storage',onStorage);
  },[refreshLinks]);
  async function create(){
    setBusy(true);
    setNotice('');
    try {
      if(w.validation.state!=='ready') throw new Error('Validate the current input before sharing.');
      const active=w.validation.preview.problem;
      const problem=w.task!=='system'?{a:active.a,labels:active.labels}:active;
      const result=await request<CreatedLink>('/api/shares',{method:'POST',body:JSON.stringify({
        task:w.task,problem,
        ...(includeStep&&(w.result||w.generalResult)?{jobId:w.result?.jobId??w.generalResult!.jobId,cursor:w.result?w.renderedCursor:w.cursor}:{})
      })});
      const link={...result,url:new URL(`/s/${result.id}`,location.origin).href};
      try {
        rememberOwnedLink(link);
        setNotice('Link created. Its revocation key is saved in this browser.');
      } catch {
        unsaved.current=[link,...unsaved.current];
        setNotice('Link created, but this browser could not save its revocation key. Keep the key below if you need to revoke it later.');
      }
      refreshLinks();
    } catch(e) {
      setNotice(e instanceof Error?e.message:'Could not create a link.');
    } finally {setBusy(false);}
  }
  async function revoke(link:OwnedLink){
    setBusy(true);
    try {
      await request(`/api/shares/${link.id}`,{method:'DELETE',body:JSON.stringify({token:link.revokeToken})});
      unsaved.current=unsaved.current.filter(item=>item.id!==link.id);
      try {
        forgetOwnedLink(link);
        setNotice('The link is revoked.');
      } catch {
        revokedHere.current.add(link.id);
        setNotice('The link is revoked. This browser could not remove the saved entry.');
      }
      refreshLinks();
    } catch(e) {
      setNotice(e instanceof Error?e.message:'Could not revoke this link.');
    } finally {setBusy(false);}
  }
  return <details className="share-workspace" open={expanded} onToggle={e=>setExpanded(e.currentTarget.open)}><summary>Share this workspace</summary>{expanded&&<div className="share-body"><p>Create an unlisted link to a fixed copy. Anyone with the link can read it. It expires after 30 days. Your notes, saved history and other drafts are excluded.</p><label><input type="checkbox" checked={includeStep} disabled={!(w.result||w.generalResult)||w.busy} onChange={e=>setIncludeStep(e.target.checked)}/> Include the calculated result and displayed step {w.result?w.renderedCursor:w.cursor}</label><p className="share-preview">Included: {w.task==='system'?'A, B and variable labels':'matrix A and column labels'}{includeStep&&(w.result||w.generalResult)?`, verified result and recorded step ${w.result?w.renderedCursor:w.cursor}`:''}. Later edits will not change this copy.</p><button className="button button-secondary" onClick={()=>void create()} disabled={busy||w.busy||w.validation.state!=='ready'||Boolean(w.pendingRecovery||w.rawRecovery)}>{busy?'Working…':'Create share link'}</button>{notice&&<p role="status">{notice}</p>}{links.length>0&&<details open><summary>Links created in this browser</summary><ul className="owned-links">{links.map(link=><li key={link.id}><label>Share link<input aria-label={`Share link ${link.id}`} value={link.url} readOnly onFocus={e=>e.currentTarget.select()}/></label><p>Expires {new Date(link.expiresAt*1000).toLocaleDateString()}</p><button className="nav-action" disabled={busy} onClick={()=>void revoke(link)}>Revoke link</button><details><summary>Save revocation key</summary><p>Keep this key separately from the public link. It permits revoking this snapshot.</p><input aria-label="Revocation key" value={link.revokeToken} readOnly onFocus={e=>e.currentTarget.select()}/></details></li>)}</ul></details>}</div>}</details>;
}

export function SharedPage(){
  const [data,setData]=useState<SharedSnapshot|null>(null),[error,setError]=useState('');const key=location.pathname.split('/')[2];
  useEffect(()=>{const controller=new AbortController();document.title='Shared matrix workspace · Matrix Inverse';request<SharedSnapshot>(`/api/shares/${encodeURIComponent(key)}`,{signal:controller.signal}).then(setData).catch(e=>{if(!controller.signal.aborted)setError(e instanceof Error?e.message:'This link could not be opened.');});return()=>controller.abort();},[key]);
  return <div className="shared-shell">
  <header className="shared-header"><div>
    <a className="wordmark" href="/"><span className="brand-mark" aria-hidden="true">[ I ]</span> Matrix Inverse</a>
    <span className="shared-readonly">Shared snapshot</span>
    {data&&<a className="button button-primary" href={'/?copy='+encodeURIComponent(key)}>Open an editable copy</a>}
  </div></header>
  <main className="shared-page"><h1>Shared matrix workspace</h1>{error?<p role="alert">{error}</p>:!data?<p role="status">Opening shared workspace…</p>:<><p className="shared-expiry">Read-only. This is an immutable {data.task==='inverse'?'inverse':data.task==='reduction'?'row reduction':'system'} snapshot. It expires {new Date(data.expiresAt*1000).toLocaleDateString()}.</p><div className="shared-math-layout"><div className="shared-workbench"><div className="shared-matrices"><MatrixView matrix={data.problem.a} label="Original matrix A" animate={false}/>{data.result?.inverse&&<MatrixView matrix={data.result.inverse} label="Inverse A⁻¹" animate={false}/>}</div>{data.task==='system'&&<p>Original B: {data.problem.b.map((v,i)=><span key={i}><MathValue value={v}/>{i<data.problem.b.length-1?', ':''}</span>)}</p>}{data.result?.solution&&<p>Solution: {data.result.solution.map((v,i)=><span key={i}>{data.problem.labels[i]} = <MathValue value={v}/>{i<data.result!.solution!.length-1?'; ':''}</span>)}</p>}{data.result?.status==='singular'&&<p>This matrix has no inverse. {data.result.failureReason}</p>}{data.result&&<><h2>Recorded step {data.cursor}</h2><MatrixView matrix={data.operation?.after??data.result.initial} label="Augmented matrix [A | I]" split={data.result.size} operation={data.operation} animate={false}/></>}{data.general&&<><h2>Shared exact result</h2><p>Rank(A): {data.general.rank}. Pivot columns: {data.general.pivotColumns.map(c=>c+1).join(', ')||'none'}. Free columns: {data.general.freeColumns.map(c=>c+1).join(', ')||'none'}.</p><MatrixView matrix={data.general.final} label="Reduced row echelon form" animate={false} split={data.task==='system'?data.general.columns:undefined}/>{data.general.particular&&<p>Particular solution: ({data.general.particular.join(', ')}).</p>}{data.general.contradiction&&<p>Contradiction: {data.general.contradiction}.</p>}{data.general.basis.map((v,i)=><p key={i}>Nullspace v{i+1}: ({v.join(', ')}); Av{i+1} = 0, verified exactly.</p>)}{data.operation&&<MatrixView matrix={data.operation.after} operation={data.operation} label="Shared recorded operation" animate={false}/>}</>}{!data.general&&data.task!=='reduction'&&<WhyInverse operation={data.operation}/>}</div><aside className="shared-copy-info">
    <h2>About this copy</h2>
    <p>Later edits do not change this snapshot. Open your own copy to explore the steps.</p>
    {data.result?.inverse&&<>
      <CopyInverse matrix={data.result.inverse}/>
      <InverseChecks result={data.result}/>
    </>}
  </aside></div>
  <p className="shared-privacy">Private notes and study history are excluded.</p></>}</main></div>;
}
