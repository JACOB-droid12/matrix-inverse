import type { WebSession } from './contracts';
import {emptyStudyRecord} from './notebook';
import {gridDraft} from './inputDraft';
import { parseSession } from './persistence';

export const MAX_RECENT_SESSIONS = 20;
export const MAX_SESSION_REVISIONS = 3;
const DATABASE_NAME = 'matrix-inverse-recent-sessions';
const DATABASE_VERSION = 1;
const STORE_NAME = 'sessions';
const MAX_SESSION_BYTES = 512 * 1024;
const MAX_STORED_REVISION_CANDIDATES = 32;

export interface RecentSessionRevision {
  revision: number;
  savedAt: string;
  label: string;
  lessonId: string | null;
  persisted: boolean;
}

export interface RecentSessionEntry extends RecentSessionRevision {
  id: string;
  revisions: RecentSessionRevision[];
  kind?:'autosave'|'checkpoint';
}

export interface StoredRevision { revision: number; savedAt: string; json: string; }
export interface StoredSession { deletedAt?:string; kind?:'autosave'|'checkpoint'; id: string; label: string; updatedAt: string; revisions: StoredRevision[]; }

export class RecentSessionStorageError extends Error {
  constructor(message = 'Recent sessions could not be saved in this browser. Check that site storage is enabled and has free space, then try again or download a session copy.') {
    super(message);
    this.name = 'RecentSessionStorageError';
  }
}

export class RecentSessionConflictError extends Error {
  constructor(readonly currentRevision: number) {
    super(`This session changed in another tab. Its current revision is ${currentRevision}; refresh recent sessions before saving again.`);
    this.name = 'RecentSessionConflictError';
  }
}

export interface RecentSessionAdapter {
  readAll(): Promise<StoredSession[]>;
  update<T>(change: (current: StoredSession[]) => { next: StoredSession[]; result: T }): Promise<T>;
  readonly persisted: boolean;
}

export interface RecentSessionRepository {
  list(): Promise<RecentSessionEntry[]>;
  save(session: WebSession, id?: string, expectedRevision?: number,kind?:'autosave'|'checkpoint'): Promise<RecentSessionEntry>;
  get(id: string, revision?: number): Promise<WebSession>;
  remove(id: string): Promise<void>;
  trash():Promise<RecentSessionEntry[]>;
  restoreRemoved(id:string):Promise<void>;
}

function openDatabase(factory: IDBFactory): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    let request: IDBOpenDBRequest;
    try { request = factory.open(DATABASE_NAME, DATABASE_VERSION); }
    catch { reject(new RecentSessionStorageError()); return; }
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains(STORE_NAME)) request.result.createObjectStore(STORE_NAME, { keyPath: 'id' });
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(new RecentSessionStorageError());
    request.onblocked = () => reject(new RecentSessionStorageError('Recent sessions are waiting for another browser tab to finish a storage upgrade. Close older Matrix Inverse tabs and try again.'));
  });
}

function indexedDbAdapter(factory: IDBFactory): RecentSessionAdapter {
  return {
    persisted: true,
    async readAll() {
      const db = await openDatabase(factory);
      return new Promise<StoredSession[]>((resolve, reject) => {
        let tx: IDBTransaction;
        try { tx = db.transaction(STORE_NAME, 'readonly'); }
        catch { db.close(); reject(new RecentSessionStorageError()); return; }
        const request = tx.objectStore(STORE_NAME).getAll();
        request.onsuccess = () => resolve(request.result as StoredSession[]);
        request.onerror = () => reject(new RecentSessionStorageError());
        tx.onabort = tx.onerror = () => reject(new RecentSessionStorageError());
        tx.oncomplete = () => db.close();
      });
    },
    async update<T>(change: (current: StoredSession[]) => { next: StoredSession[]; result: T }) {
      const db = await openDatabase(factory);
      return new Promise<T>((resolve, reject) => {
        let tx: IDBTransaction;
        try { tx = db.transaction(STORE_NAME, 'readwrite'); }
        catch { db.close(); reject(new RecentSessionStorageError()); return; }
        const store = tx.objectStore(STORE_NAME);
        let result!: T;
        let failed = false;
        const request = store.getAll();
        request.onsuccess = () => {
          try {
            const changed = change(request.result as StoredSession[]);
            result = changed.result;
            store.clear();
            changed.next.forEach(record => store.put(record));
          } catch (error) { failed = true; try { tx.abort(); } catch { /* transaction already ended */ } reject(error instanceof RecentSessionConflictError ? error : new RecentSessionStorageError()); }
        };
        request.onerror = () => { failed = true; reject(new RecentSessionStorageError()); };
        tx.oncomplete = () => { db.close(); if (!failed) resolve(result); };
        tx.onabort = tx.onerror = () => { db.close(); if (!failed) reject(new RecentSessionStorageError()); };
      });
    },
  };
}

function cloneRecords(records: StoredSession[]): StoredSession[] {
  return records.map(record => ({ ...record, revisions: record.revisions.map(revision => ({ ...revision })) }));
}

/** Explicit, nonpersistent repository for tests and callers that deliberately accept memory-only storage. */
export function createMemoryRecentSessionAdapter(): RecentSessionAdapter {
  let records: StoredSession[] = [];
  return {
    persisted: false,
    async readAll() { return cloneRecords(records); },
    async update(change) {
      const changed = change(cloneRecords(records));
      records = cloneRecords(changed.next);
      return changed.result;
    },
  };
}

function makeId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  return `session-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
}

function sessionLabel(session: WebSession): string {
  if(session.study?.name.trim()&&session.study.name!=='Untitled study')return session.study.name;
  const size = session.problem.a.length;
  const names = session.problem.labels.filter(Boolean).slice(0, 3).join(', ');
  return `${size} × ${session.problem.a[0].length}${names ? ` · ${names}${session.problem.labels.length > 3 ? ', …' : ''}` : ' matrix'}`;
}

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value);

function validTimestamp(value: unknown): string | null {
  if (typeof value !== 'string' || value.length > 64) return null;
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) ? new Date(timestamp).toISOString() : null;
}

function normalizeRecord(value: unknown): StoredSession | null {
  if (!isObject(value) || typeof value.id !== 'string' || value.id.length < 1 || value.id.length > 160) return null;
  const source = Array.isArray(value.revisions) ? value.revisions : [];
  const revisions = source.slice(-MAX_STORED_REVISION_CANDIDATES).flatMap(candidate => {
    if (!isObject(candidate) || !Number.isSafeInteger(candidate.revision) || Number(candidate.revision) < 1) return [];
    const savedAt = validTimestamp(candidate.savedAt);
    if (!savedAt || typeof candidate.json !== 'string' || candidate.json.length > MAX_SESSION_BYTES) return [];
    if (new TextEncoder().encode(candidate.json).byteLength > MAX_SESSION_BYTES) return [];
    return [{ revision: Number(candidate.revision), savedAt, json: candidate.json }];
  }).sort((a, b) => b.revision - a.revision).slice(0, MAX_STORED_REVISION_CANDIDATES);
  const newestTimestamp = revisions[0]?.savedAt ?? null;
  const updatedAt = validTimestamp(value.updatedAt) ?? newestTimestamp ?? '1970-01-01T00:00:00.000Z';
  const label = typeof value.label === 'string' && value.label.trim() ? value.label.slice(0, 256) : 'Unreadable session';
  return { id: value.id, label, updatedAt, revisions, kind:value.kind==='checkpoint'?'checkpoint':'autosave', ...(typeof value.deletedAt==='string'?{deletedAt:value.deletedAt}:{}) };
}

const TRASH_TTL=7*24*60*60*1000;
function boundedRecords(records:StoredSession[]){
  const active=records.filter(item=>!item.deletedAt).sort((a,b)=>storedTimestamp(b)-storedTimestamp(a)).slice(0,MAX_RECENT_SESSIONS);
  const trash=records.filter(item=>item.deletedAt&&Date.now()-Date.parse(item.deletedAt)<TRASH_TTL).sort((a,b)=>b.deletedAt!.localeCompare(a.deletedAt!)).slice(0,10);
  return [...active,...trash];
}
function storedId(value: unknown): string | null {
  return isObject(value) && typeof value.id === 'string' ? value.id : null;
}

function storedTimestamp(value: unknown): number {
  const timestamp = validTimestamp(isObject(value) ? value.updatedAt : null);
  return timestamp ? Date.parse(timestamp) : 0;
}

function validRevisions(record: StoredSession, persisted: boolean): Array<{ meta: RecentSessionRevision; session: WebSession; stored: StoredRevision }> {
  const parsed: Array<{ meta: RecentSessionRevision; session: WebSession; stored: StoredRevision }> = [];
  for (const revision of [...record.revisions].sort((a, b) => b.revision - a.revision)) {
    try {
      const session = parseSession(revision.json);
      const lessonId = (session as WebSession & { lessonId?: unknown }).lessonId;
      parsed.push({ session, stored: revision, meta: { revision: revision.revision, savedAt: revision.savedAt, label: sessionLabel(session), lessonId: typeof lessonId === 'string' ? lessonId : null, persisted } });
    } catch { /* keep looking for the previous valid revision */ }
    if (parsed.length >= MAX_SESSION_REVISIONS) break;
  }
  return parsed;
}

function entryFor(input: unknown, persisted: boolean): RecentSessionEntry | null {
  const record = normalizeRecord(input);
  if (!record) return null;
  const valid = validRevisions(record, persisted);
  const current = valid[0]?.meta ?? {
    revision: Math.max(0, ...record.revisions.map(item => item.revision)),
    savedAt: record.updatedAt,
    label: record.label || 'Unreadable session',
    lessonId: null,
    persisted,
  };
  return { id: record.id, kind:record.kind??'autosave', ...current, revisions: valid.map(item => item.meta) };
}

export function createRecentSessionRepository(adapter?: RecentSessionAdapter): RecentSessionRepository {
  const storage = adapter ?? (typeof indexedDB === 'undefined' ? null : indexedDbAdapter(indexedDB));
  if (!storage) throw new RecentSessionStorageError('Recent sessions are unavailable because this browser does not provide IndexedDB. Enable browser storage or download a session copy.');

  return {
    async list() {
      const records = await storage.readAll();
      return records.filter(record=>!record.deletedAt).map(record => entryFor(record, storage.persisted)).filter((entry): entry is RecentSessionEntry => entry !== null).sort((a, b) => b.savedAt.localeCompare(a.savedAt)).slice(0, MAX_RECENT_SESSIONS);
    },
    async save(input, id, expectedRevision,kind) {
      let session: WebSession;
      try { session = parseSession(JSON.stringify(input)); }
      catch (error) { throw new Error(`This session cannot be saved: ${error instanceof Error ? error.message : 'invalid session data'}`); }
      const now = new Date().toISOString();
      const sessionId = id ?? makeId();
      const label = sessionLabel(session);
      const result = await storage.update(current => {
        const existingRaw = current.find(record => storedId(record) === sessionId);
        const existing = normalizeRecord(existingRaw);
        if (id && (!existingRaw||existingRaw.deletedAt)) throw new RecentSessionConflictError(0);
        const previousValid = existing ? validRevisions(existing, storage.persisted) : [];
        const latestValidRevision = previousValid[0]?.meta.revision;
        const rawRevision = Math.max(0, ...(existing?.revisions.map(item => item.revision) ?? []));
        const currentRevision = latestValidRevision ?? rawRevision;
        if (id && expectedRevision !== undefined && currentRevision !== expectedRevision) throw new RecentSessionConflictError(currentRevision);
        const record: StoredSession = {
          id: sessionId,
          kind:kind??existing?.kind??'autosave',
          label,
          updatedAt: now,
          revisions: [...previousValid.slice(0, MAX_SESSION_REVISIONS - 1).map(item => item.stored), { revision: rawRevision + 1, savedAt: now, json: JSON.stringify(session) }].sort((a, b) => a.revision - b.revision),
        };
        const next = boundedRecords([record, ...current.filter(item => storedId(item) !== sessionId)]);
        return { next, result: record };
      });
      return entryFor(result, storage.persisted)!;
    },
    async get(id, revision) {
      const record = normalizeRecord((await storage.readAll()).find(item => storedId(item) === id));
      if (!record||record.deletedAt) throw new Error('This recent session is no longer available. Refresh the list and try again.');
      const candidates = validRevisions(record, storage.persisted).filter(item => revision === undefined || item.meta.revision <= revision);
      if (!candidates.length) throw new Error('No valid saved revision remains for this session. You can discard the unreadable entry.');
      return candidates[0].session;
    },
    async trash(){
      return (await storage.readAll()).filter(item=>item.deletedAt&&Date.now()-Date.parse(item.deletedAt)<TRASH_TTL).sort((a,b)=>b.deletedAt!.localeCompare(a.deletedAt!)).slice(0,10).map(item=>entryFor(item,storage.persisted)).filter((item):item is RecentSessionEntry=>item!==null);
    },
    async restoreRemoved(id){
      await storage.update(current=>{
        const found=current.find(item=>item.id===id&&item.deletedAt&&Date.now()-Date.parse(item.deletedAt)<TRASH_TTL);
        if(!found)throw new Error('This removed workspace has expired.');
        const restored={...found,updatedAt:new Date().toISOString()};delete restored.deletedAt;
        return {next:boundedRecords([restored,...current.filter(item=>item.id!==id)]),result:undefined};
      });
    },
    async remove(id) {
      await storage.update(current => ({ next: boundedRecords(current.map(item=>item.id===id?{...item,deletedAt:new Date().toISOString()}:item)), result: undefined }));
    },
  };
}

const defaultRepository = () => createRecentSessionRepository();
export const list = (): Promise<RecentSessionEntry[]> => defaultRepository().list();
export const save = (session: WebSession, id?: string, expectedRevision?: number,kind?:'autosave'|'checkpoint'): Promise<RecentSessionEntry> => defaultRepository().save(session, id, expectedRevision,kind);
export const get = (id: string, revision?: number): Promise<WebSession> => defaultRepository().get(id, revision);
export const remove = (id: string): Promise<void> => defaultRepository().remove(id);

function namedCopy(session:WebSession,name:string):WebSession {
  const title=name.trim();if(!title||title.length>100)throw new Error('Use a workspace name between 1 and 100 characters.');
  return {...session,version:session.investigations?8:7,task:session.task??'system',exploration:session.exploration??{operations:[]},lessonId:session.lessonId??null,input:session.input??gridDraft(session.problem),study:{...(session.study??emptyStudyRecord()),name:title}};
}
export async function renameSaved(repo:RecentSessionRepository,id:string,name:string,expectedRevision:number){
  const session=await repo.get(id,expectedRevision);return repo.save(namedCopy(session,name),id,expectedRevision);
}
export async function duplicateSaved(repo:RecentSessionRepository,id:string,revision?:number){
  const session=await repo.get(id,revision);const label=sessionLabel(session);return repo.save(namedCopy(session,`${label.slice(0,85)} — copy`));
}
export const rename=(id:string,name:string,revision:number)=>renameSaved(defaultRepository(),id,name,revision);
export const duplicate=(id:string,revision?:number)=>duplicateSaved(defaultRepository(),id,revision);

export const trash=()=>defaultRepository().trash();
export const restoreRemoved=(id:string)=>defaultRepository().restoreRemoved(id);
