import {useCallback,useEffect,useRef,useState} from 'react';
import {download} from './persistence';
import type {WebSession} from './contracts';
import * as repository from './recentSessions';
import type {RecentSessionEntry} from './recentSessions';

export function useRecentWorkspace(session:WebSession,protectedWork:boolean,open:(session:WebSession)=>void,onRenameActive?:(name:string)=>void){
  const [entries,setEntries]=useState<RecentSessionEntry[]>([]),[removed,setRemoved]=useState<RecentSessionEntry[]>([]);
  const [status,setStatus]=useState(''),[busy,setBusy]=useState(false);
  const identity=useRef<{id:string;revision:number}|null>(null),epoch=useRef(0),queue=useRef(Promise.resolve());
  const fingerprint=JSON.stringify(session),latest=useRef(session);latest.current=session;
  const read=useCallback(async()=>{const [saved,trash]=await Promise.all([repository.list(),repository.trash()]);setEntries(saved);setRemoved(trash);},[]);
  const refresh=useCallback(async()=>{
    try{await read();const channel=typeof BroadcastChannel==='undefined'?null:new BroadcastChannel('matrix-inverse-sessions');channel?.postMessage('changed');channel?.close();}
    catch(error){setStatus(error instanceof Error?error.message:'Workspace storage is unavailable. Download a session copy.');}
  },[read]);
  useEffect(()=>{void read().catch(error=>setStatus(String(error)));const channel=typeof BroadcastChannel==='undefined'?null:new BroadcastChannel('matrix-inverse-sessions');if(channel)channel.onmessage=()=>void read().catch(error=>setStatus(String(error)));return()=>channel?.close();},[read]);
  const saveCurrent=useCallback(async(copy:WebSession)=>{
    const current=identity.current;
    try{return await repository.save(copy,current?.id,current?.revision);}
    catch(error){if(!(error instanceof repository.RecentSessionConflictError))throw error;setStatus('Another tab changed this workspace. Both versions were preserved as separate entries.');return repository.save(copy);}
  },[]);
  useEffect(()=>{
    if(protectedWork)return;
    const captured=epoch.current;
    const timer=setTimeout(()=>{const copy=structuredClone(latest.current);
      queue.current=queue.current.then(async()=>{
        if(captured!==epoch.current)return;
        const entry=await saveCurrent(copy);
        if(captured===epoch.current)identity.current={id:entry.id,revision:entry.revision};
        await refresh();
      }).catch(error=>setStatus(error instanceof Error?error.message:'Autosave failed. Download a session copy.'));
    },800);
    return()=>clearTimeout(timer);
  },[fingerprint,protectedWork,saveCurrent,refresh]);
  // Every library mutation joins the same queue as autosave.
  const mutate=useCallback(async(action:()=>Promise<void>,message:string)=>{
    setBusy(true);
    const operation=queue.current.then(action);
    queue.current=operation.then(()=>undefined,()=>undefined);
    try{await operation;await refresh();setStatus(message);}
    catch(error){setStatus(error instanceof Error?error.message:'The workspace action failed. Your open work is preserved.');}
    finally{setBusy(false);}
  },[refresh]);
  const restore=useCallback(async(id:string,revision?:number)=>{
    epoch.current++;
    await mutate(async()=>{
      const restored=await repository.get(id,revision);
      if(!protectedWork)await saveCurrent(latest.current);
      const current=(await repository.list()).find(entry=>entry.id===id);
      identity.current=current?{id,revision:current.revision}:null;
      open(restored);
    },'Saved workspace restored. Recalculate to verify its evidence.');
  },[mutate,protectedWork,saveCurrent,open]);
  const discard=useCallback(async(id:string)=>{
    epoch.current++;
    await mutate(async()=>{await repository.remove(id);if(identity.current?.id===id)identity.current=null;},'Workspace moved to Recently removed. Restore it within 7 days.');
  },[mutate]);
  const restoreRemoved=useCallback((id:string)=>mutate(()=>repository.restoreRemoved(id),'Workspace restored to the saved library.'),[mutate]);
  const startNew=useCallback(()=>{
    epoch.current++;const previous=identity.current,copy=structuredClone(latest.current);identity.current=null;
    if(protectedWork)return;
    queue.current=queue.current.then(async()=>{
      try{await repository.save(copy,previous?.id,previous?.revision);}
      catch(error){if(!(error instanceof repository.RecentSessionConflictError))throw error;await repository.save(copy);}
      await refresh();
    }).catch(error=>setStatus(error instanceof Error?error.message:'Previous workspace could not be saved.'));
  },[protectedWork,refresh]);
  const resumeLesson=useCallback((lessonId:string)=>{const entry=entries.find(item=>item.lessonId===lessonId);if(entry)void restore(entry.id);},[entries,restore]);
  const checkpoint=useCallback(()=>mutate(async()=>{
    const copy=structuredClone(latest.current);if(copy.study)copy.study.name=copy.study.name.slice(0,65)+' — checkpoint';
    await repository.save(copy,undefined,undefined,'checkpoint');
  },'A separate checkpoint was saved. Rolling autosave keeps its own entry; library retention still applies.'),[mutate]);
  const rename=useCallback((id:string,name:string,revision:number)=>mutate(async()=>{
    const active=identity.current?.id===id,expected=active?identity.current!.revision:revision;
    const entry=await repository.rename(id,name,expected);
    if(active){identity.current={id,revision:entry.revision};onRenameActive?.(name.trim());}
  },'Workspace renamed. Earlier saved versions retain their names.'),[mutate,onRenameActive]);
  const duplicate=useCallback((id:string,revision?:number)=>mutate(async()=>{await repository.duplicate(id,revision);},'An independent copy was saved in this browser.'),[mutate]);
  const downloadSaved=useCallback((id:string,revision?:number)=>mutate(async()=>{
    const copy=await repository.get(id,revision);download(new Blob([JSON.stringify(copy,null,2)],{type:'application/json'}),'matrix-workspace.session.json');
  },'Saved workspace download started, including local notes and investigation setups.'),[mutate]);
  return {entries,removed,status,busy,refresh,restore,discard,restoreRemoved,startNew,resumeLesson,checkpoint,rename,duplicate,downloadSaved};
}
