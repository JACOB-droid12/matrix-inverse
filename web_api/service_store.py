"""Transactional shared storage for a single-host public deployment.

SQLite WAL supports multiple API processes and independent worker processes on
one persistent volume. This intentionally does not claim multi-host support.
Binary objects are created only by trusted server code, never deserialized from
request bodies. Deploy the data directory writable only by the service account.
"""
import contextvars
import hashlib
import json
import os
from pathlib import Path
import pickle
import secrets
import sqlite3
import time
from contextlib import contextmanager

visitor=contextvars.ContextVar('matrix_visitor',default='local')

class ServiceStore:
    def __init__(self,path=None):
        self.path=str(path or os.environ.get('MATRIX_DATA_PATH',Path(__file__).resolve().parents[1]/'output'/'service.sqlite3'))
        Path(self.path).parent.mkdir(parents=True,exist_ok=True)
        with self.connection() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, owner TEXT NOT NULL, problem TEXT NOT NULL, kind TEXT NOT NULL, parent TEXT, state TEXT NOT NULL, phase TEXT NOT NULL, error TEXT, result BLOB, created REAL NOT NULL, touched REAL NOT NULL, cancel INTEGER DEFAULT 0, lease TEXT, deadline REAL, idem TEXT);
            CREATE INDEX IF NOT EXISTS jobs_owner ON jobs(owner,created);
            CREATE UNIQUE INDEX IF NOT EXISTS jobs_idem ON jobs(owner,idem) WHERE idem IS NOT NULL;
            CREATE TABLE IF NOT EXISTS branches(owner TEXT PRIMARY KEY, payload BLOB NOT NULL, touched REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS shares(id TEXT PRIMARY KEY, revoke TEXT NOT NULL, payload TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL, owner TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS shares_expiry ON shares(expires);
            CREATE TABLE IF NOT EXISTS workers(id TEXT PRIMARY KEY, heartbeat REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS rate_buckets(key TEXT PRIMARY KEY, count INTEGER NOT NULL, expires REAL NOT NULL);
            ''')

    @contextmanager
    def connection(self,write=False):
        db=sqlite3.connect(self.path,timeout=15,isolation_level=None)
        db.row_factory=sqlite3.Row
        try:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('PRAGMA busy_timeout=15000')
            if write:db.execute('BEGIN IMMEDIATE')
            yield db
            if write:db.commit()
        except BaseException:
            if write:db.rollback()
            raise
        finally:db.close()

    def cleanup(self,db):
        now=time.time()
        db.execute('DELETE FROM shares WHERE expires<?',(now,))
        db.execute("DELETE FROM jobs WHERE state NOT IN ('queued','running','cancelling') AND touched<?",(now-3600,))
        db.execute('DELETE FROM branches WHERE touched<?',(now-3600,))
        db.execute('DELETE FROM rate_buckets WHERE expires<?',(now,))
        db.execute('DELETE FROM workers WHERE heartbeat<?',(now-300,))

    def admit_network(self,key):
        now=time.time();bucket=key+':'+str(int(now//60))
        with self.connection(True) as db:
            db.execute('DELETE FROM rate_buckets WHERE expires<?',(now,))
            db.execute('INSERT INTO rate_buckets VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET count=count+1',(bucket,now+120))
            return db.execute('SELECT count FROM rate_buckets WHERE key=?',(bucket,)).fetchone()[0]<=240

    def share(self,payload):
        raw=json.dumps(payload,ensure_ascii=False,separators=(',',':'))
        if len(raw.encode())>4*1024*1024:raise ValueError('This explanation is too large to share. Share the problem only.')
        owner=visitor.get();now=time.time();key=secrets.token_urlsafe(24);revoke=secrets.token_urlsafe(32)
        with self.connection(True) as db:
            self.cleanup(db)
            if db.execute('SELECT count(*) FROM shares WHERE owner=? AND created>?',(owner,now-3600)).fetchone()[0]>=20:raise ValueError('You have created many links recently. Try again in an hour.')
            if db.execute('SELECT count(*) FROM shares').fetchone()[0]>=10000:raise ValueError('Shared storage is full. Please try later.')
            if db.execute('SELECT coalesce(sum(length(payload)),0) FROM shares').fetchone()[0]+len(raw.encode())>256*1024*1024:raise ValueError('Shared storage is full. Please try later.')
            expires=now+30*86400
            db.execute('INSERT INTO shares VALUES(?,?,?,?,?,?)',(key,hashlib.sha256(revoke.encode()).hexdigest(),raw,now,expires,owner))
        return {'id':key,'revokeToken':revoke,'expiresAt':expires}

    def read_share(self,key):
        with self.connection() as db:
            row=db.execute('SELECT payload,expires FROM shares WHERE id=? AND expires>?',(key,time.time())).fetchone()
            return None if row is None else {**json.loads(row['payload']),'expiresAt':row['expires']}

    def revoke(self,key,secret):
        with self.connection(True) as db:
            return db.execute('DELETE FROM shares WHERE id=? AND revoke=?',(key,hashlib.sha256(secret.encode()).hexdigest())).rowcount>0

class SharedExplorations:
    """Serialize branch mutations under one SQLite transaction, per visitor."""
    def __init__(self,store):self.store=store
    def __getattr__(self,name):
        if name.startswith('_'):raise AttributeError(name)
        def call(*args,**kwargs):
            from web_api.exploration import Explorations
            with self.store.connection(True) as db:
                row=db.execute('SELECT payload FROM branches WHERE owner=?',(visitor.get(),)).fetchone()
                registry=Explorations()
                if row:registry._branches=pickle.loads(row['payload'])
                result=getattr(registry,name)(*args,**kwargs)
                raw=pickle.dumps(registry._branches,protocol=5)
                if len(raw)>16*1024*1024:raise ValueError('Learner storage limit reached.')
                used=db.execute('SELECT coalesce(sum(length(payload)),0) FROM branches WHERE owner<>?',(visitor.get(),)).fetchone()[0]
                if used+len(raw)>64*1024*1024:raise ValueError('Learner storage is full. Save your work and try later.')
                db.execute('INSERT OR REPLACE INTO branches VALUES(?,?,?)',(visitor.get(),raw,time.time()))
                return result
        return call
