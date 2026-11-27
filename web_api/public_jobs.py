"""Durable admission and ownership; workers run outside the API process."""
from dataclasses import dataclass
import json
import pickle
import secrets
import time
from web_api.service_store import visitor

@dataclass
class StoredJob:
    id:str
    problem:dict
    kind:str
    state:str
    phase:str
    parent_job_id:str|None=None
    error:dict|None=None
    result:object=None
    def status(self):
        return {'id':self.id,'generation':self.problem['generation'],'state':self.state,'phase':self.phase,'error':self.error}

def from_row(row):
    return StoredJob(row['id'],json.loads(row['problem']),row['kind'],row['state'],row['phase'],row['parent'],json.loads(row['error']) if row['error'] else None,pickle.loads(row['result']) if row['result'] else None)

class PublicJobs:
    def __init__(self,store):self.store=store
    def start(self,problem,kind='inverse',parent_job_id=None,idempotency_key=None):
        now=time.time();owner=visitor.get()
        with self.store.connection(True) as db:
            self.store.cleanup(db)
            # Worker death is recoverable without accepting a late result.
            db.execute("UPDATE jobs SET state='failed',phase='stopped',error=?,touched=? WHERE state IN ('running','cancelling') AND deadline<?",(json.dumps({'code':'worker_lost','message':'The worker stopped. Recalculate your saved input.'}),now,now))
            if idempotency_key:
                row=db.execute('SELECT * FROM jobs WHERE owner=? AND idem=?',(owner,idempotency_key)).fetchone()
                if row:
                    if json.loads(row['problem'])!=problem:raise RuntimeError('This submission key belongs to different input.')
                    return from_row(row)
            if db.execute("SELECT count(*) FROM jobs WHERE owner=? AND state IN ('queued','running','cancelling')",(owner,)).fetchone()[0]:raise RuntimeError('Your calculation is already queued or running. Cancel it or wait.')
            if db.execute('SELECT count(*) FROM jobs WHERE owner=? AND created>?',(owner,now-60)).fetchone()[0]>=20:raise RuntimeError('Calculation rate limit reached. Try again in a minute.')
            if db.execute("SELECT count(*) FROM jobs WHERE state IN ('queued','running','cancelling')").fetchone()[0]>=32:raise RuntimeError('The calculation queue is full. Please try again shortly.')
            key=secrets.token_hex(16)
            db.execute('INSERT INTO jobs(id,owner,problem,kind,parent,state,phase,created,touched,idem) VALUES(?,?,?,?,?,?,?,?,?,?)',(key,owner,json.dumps(problem),kind,parent_job_id,'queued','waiting for a worker',now,now,idempotency_key))
            return StoredJob(key,problem,kind,'queued','waiting for a worker',parent_job_id)
    def get(self,key):
        with self.store.connection() as db:
            row=db.execute('SELECT * FROM jobs WHERE id=? AND owner=? AND touched>?',(key,visitor.get(),time.time()-3600)).fetchone()
            return from_row(row) if row else None
    def cancel(self,job):
        with self.store.connection(True) as db:
            db.execute("UPDATE jobs SET cancel=1,state=CASE WHEN state='queued' THEN 'cancelled' ELSE 'cancelling' END,touched=? WHERE id=? AND owner=? AND state IN ('queued','running','cancelling')",(time.time(),job.id,visitor.get()))
        return self.get(job.id).status()
    def close(self):pass
