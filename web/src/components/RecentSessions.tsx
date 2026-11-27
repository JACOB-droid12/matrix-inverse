import {useState} from 'react';
import type { RecentSessionEntry } from '../recentSessions';
import './RecentSessions.css';

export interface RecentSessionsProps {
  entries: RecentSessionEntry[];
  onRestore: (id: string, revision?: number) => void;
  onDiscard: (id: string) => void;
  onRefresh: () => void;
  onCheckpoint?: () => void;
  onRename?:(id:string,name:string,revision:number)=>void;
  onDuplicate?:(id:string,revision?:number)=>void;
  onDownload?:(id:string,revision?:number)=>void;
  removed?:RecentSessionEntry[];
  onRestoreRemoved?:(id:string)=>void;
  busy?: boolean;
  status?: string;
}

function savedLabel(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Saved time unavailable' : date.toLocaleString();
}

export function RecentSessions({ entries, onRestore, onDiscard, onRefresh, onCheckpoint, onRename,onDuplicate,onDownload,removed=[],onRestoreRemoved,busy = false, status }: RecentSessionsProps) {
  const [query,setQuery]=useState(''),[sort,setSort]=useState('newest'),[editing,setEditing]=useState<string|null>(null),[name,setName]=useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const filtered=entries.filter(entry=>entry.label.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())).sort((a,b)=>sort==='name'?a.label.localeCompare(b.label):b.savedAt.localeCompare(a.savedAt));
  const selected = filtered.find(entry => entry.id === selectedId) ?? filtered[0];
  return <section className="recent-sessions" aria-labelledby="recent-sessions-heading">
    <div className="recent-sessions-heading">
      <div><h2 id="recent-sessions-heading">Saved workspaces</h2><p>Saved work you can reopen. Activities are resumable; no mastery or grading is recorded.</p></div>
      <div className="saved-library-actions">
        {onCheckpoint && <button type="button" className="button button-primary" onClick={onCheckpoint} disabled={busy}>Save checkpoint</button>}
        <button type="button" className="recent-sessions-button" onClick={onRefresh} disabled={busy}>Refresh</button>
      </div>
    </div>
    {status && <p className="recent-sessions-status" role="status">{status}</p>}
    <div className="saved-library-controls"><label>Search saved workspaces<input aria-label="Search saved workspaces" value={query} onChange={e=>setQuery(e.target.value)} maxLength={100}/></label><label>Sort<select aria-label="Sort saved workspaces" value={sort} onChange={e=>setSort(e.target.value)}><option value="newest">Most recently saved</option><option value="name">Name</option></select></label></div>
    {entries.length>0&&filtered.length===0&&<p role="status">No saved workspace matches this search.</p>}
    {!entries.length && <p className="recent-sessions-empty">No recent sessions yet. Work saved in this browser will appear here. Use Save session to keep a downloaded copy.</p>}
    {selected && <div className="saved-library-layout">
      <div className="saved-library-table-scroll" role="region" aria-label="Saved workspace list" tabIndex={0}>
        <table className="saved-library-table">
          <thead><tr><th scope="col">Workspace</th><th scope="col">Save type</th><th scope="col">Saved</th></tr></thead>
          <tbody>{filtered.map(entry => <tr key={entry.id} className={entry.id === selected.id ? 'is-selected' : undefined}>
            <th scope="row"><button type="button" aria-pressed={entry.id === selected.id} onClick={() => setSelectedId(entry.id)}>{entry.label}</button></th>
            <td>{entry.kind==='checkpoint'?'Checkpoint':'Autosave'}</td><td>{savedLabel(entry.savedAt)}</td>
          </tr>)}</tbody>
        </table>
      </div>
      {[selected].map(entry => <aside className="recent-session" key={entry.id} data-session-id={entry.id} aria-label="Selected workspace">
        <div className="recent-session-main">
          <h3>{entry.label}</h3>
          <span>{entry.kind==='checkpoint'?'Checkpoint':'Rolling autosave'} · {savedLabel(entry.savedAt)} · saved version {entry.revision}</span>
          <span className={entry.persisted ? 'recent-session-storage' : 'recent-session-storage is-memory'}>{entry.persisted ? 'Saved in this browser' : 'Kept only while this page is open'}</span>
        </div>
        <div className="recent-session-actions">
          {onRename&&<button className="recent-sessions-button" disabled={busy||!entry.revisions.length} onClick={()=>{setEditing(entry.id);setName(entry.label.slice(0,100));}}>Rename workspace</button>}
          {onDuplicate&&<button className="recent-sessions-button" disabled={busy||!entry.revisions.length} onClick={()=>onDuplicate(entry.id,entry.revision)}>Duplicate workspace</button>}
          {onDownload&&<button className="recent-sessions-button" disabled={busy||!entry.revisions.length} onClick={()=>onDownload(entry.id,entry.revision)}>Download saved workspace</button>}
          {editing===entry.id&&<form className="saved-rename" onSubmit={e=>{e.preventDefault();if(name.trim()&&name.trim().length<=100){onRename?.(entry.id,name,entry.revision);setEditing(null);}}}><label>Workspace name<input aria-label="Workspace name" value={name} onChange={e=>setName(e.target.value)} maxLength={100} required/></label><button className="recent-sessions-button" disabled={busy||!name.trim()}>Save name</button><button type="button" className="recent-sessions-button" onClick={()=>setEditing(null)}>Cancel rename</button></form>}
          {entry.revisions.length > 0 && <div className="recent-session-revisions" aria-label={`Restore a saved version of ${entry.label}`}>
            {entry.revisions.map((revision, index) => <button type="button" key={revision.revision} className="recent-sessions-button" onClick={() => onRestore(entry.id, revision.revision)} disabled={busy} aria-label={`${index === 0 ? 'Restore latest version' : `Restore version ${revision.revision}`}, saved ${savedLabel(revision.savedAt)}`}>
              {index === 0 ? 'Restore latest version' : `Restore version ${revision.revision}`}
            </button>)}
          </div>}
          <button type="button" className="recent-sessions-button recent-sessions-discard" onClick={() => onDiscard(entry.id)} disabled={busy} aria-label={`Remove saved session ${entry.label}`}>Remove saved session</button>
        </div>
        {!entry.revisions.length && <p className="recent-session-unreadable">No valid saved version could be read. You can remove this saved session.</p>}
      </aside>)}
    </div>}
    <p className="recent-sessions-removal-note">Removed workspaces can be restored for 7 days. Recently removed keeps up to 10 entries; download a copy for a lasting archive. Your open workspace stays unchanged.</p>
    <p>Keep up to 20 recent workspaces and 3 saved versions of each. Older entries can be replaced as new work is saved; download a copy for a lasting archive.</p>
    {removed.length>0&&<details><summary>Recently removed ({removed.length})</summary><p>Up to 10 removed workspaces, retained for 7 days.</p><ul>{removed.map(entry=><li key={entry.id}>{entry.label} <button className="recent-sessions-button" disabled={busy} onClick={()=>onRestoreRemoved?.(entry.id)}>Restore removed workspace</button></li>)}</ul></details>}
  </section>;
}
