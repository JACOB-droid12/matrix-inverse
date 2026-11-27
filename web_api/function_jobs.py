"""Request-bound execution with durable ownership, cancellation and fenced results.

Submission only queues work. The first status request claims that owned job and
waits for its bounded child; no work depends on post-response process lifetime.
Concurrent polls see running state, and a separate cancellation request can stop it.
"""
import json
import os
import pickle
import secrets
import subprocess
import sys
import time
from web_api.public_jobs import PublicJobs
from web_api.service_store import visitor


class FunctionJobs(PublicJobs):
    def start(self, *args, **kwargs):
        with self.store.connection(True) as db:
            db.execute("UPDATE jobs SET state='failed',phase='stopped',error=?,touched=? WHERE state='queued' AND created<?", (json.dumps({'code':'queue_timeout','message':'This submission expired. Recalculate your input.'}),time.time(),time.time()-300))
        return super().start(*args, **kwargs)

    def get(self, key):
        job = super().get(key)
        if job and job.state in ('running','cancelling'):
            with self.store.connection(True) as db:
                db.execute("UPDATE jobs SET state='failed',phase='stopped',error=?,touched=? WHERE id=? AND owner=? AND state IN ('running','cancelling') AND deadline<?", (json.dumps({'code':'worker_lost','message':'The calculation stopped. Recalculate your input.'}),time.time(),key,visitor.get(),time.time()))
            job = super().get(key)
        return job

    def run(self, job):
        if job.state != 'queued':
            return job
        lease = secrets.token_hex(16)
        now = time.time()
        with self.store.connection(True) as db:
            claimed = db.execute("UPDATE jobs SET state='running',phase='exact calculation',lease=?,deadline=?,touched=? WHERE id=? AND owner=? AND state='queued' AND cancel=0", (lease, now+150, now, job.id, visitor.get())).rowcount
        if not claimed:
            return self.get(job.id)
        state, error, result = 'failed', {'code':'worker_failed','message':'The calculation could not complete. Please retry.'}, None
        child = None
        try:
            # Children never receive database credentials or the cookie secret.
            env = {k:v for k,v in os.environ.items() if k in ('PATH','SYSTEMROOT','WINDIR','TEMP','TMP','HOME','LANG','LD_LIBRARY_PATH','PYTHONPATH')}
            env.update(PYTHONIOENCODING='utf-8', MATRIX_WORKER_MEMORY_MB='512')
            child = subprocess.Popen([sys.executable, '-m', 'web_api.function_worker'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
            payload = json.dumps({'problem':job.problem,'kind':job.kind}).encode('utf-8')
            started = time.monotonic()
            while True:
                try:
                    raw, _ = child.communicate(input=payload, timeout=.5)
                    message, value = pickle.loads(raw) if raw else ('error', error)
                    state = {'result':'succeeded','cancelled':'cancelled'}.get(message, 'failed')
                    result = value if state == 'succeeded' else None
                    error = value if message == 'error' else None
                    break
                except subprocess.TimeoutExpired:
                    payload = None
                    with self.store.connection() as db:
                        row = db.execute('SELECT cancel,lease,state FROM jobs WHERE id=? AND owner=?', (job.id, visitor.get())).fetchone()
                    if not row or row['cancel'] or row['lease'] != lease or row['state'] not in ('running','cancelling'):
                        state, error = 'cancelled', None
                        break
                    if time.monotonic()-started > 120:
                        error = {'code':'resource_limit','message':'The calculation exceeded the two-minute limit. Try a smaller system.'}
                        break
        except Exception:
            # Do not expose driver, subprocess or credential details to visitors.
            pass
        finally:
            if child:
                if child.poll() is None:
                    child.kill()
                child.communicate()
        with self.store.connection(True) as db:
            row = db.execute('SELECT cancel FROM jobs WHERE id=? AND owner=? AND lease=?', (job.id,visitor.get(),lease)).fetchone()
            if row and row['cancel']:
                state, error, result = 'cancelled', None, None
            raw = pickle.dumps(result, protocol=5) if result is not None else None
            used = db.execute('SELECT coalesce(sum(length(result)),0) FROM jobs').fetchone()[0]
            if raw and used+len(raw) > 128*1024*1024:
                state, raw, error = 'failed', None, {'code':'storage_limit','message':'Result storage is full. Please retry later.'}
            db.execute("UPDATE jobs SET state=?,phase=?,error=?,result=?,touched=? WHERE id=? AND owner=? AND lease=? AND state IN ('running','cancelling')", (state,'complete' if state=='succeeded' else 'stopped',json.dumps(error) if error else None,raw,time.time(),job.id,visitor.get(),lease))
        return self.get(job.id)
