"""Run with python -m web_api.worker; one calculation slot per process."""
import argparse
import json
import multiprocessing
import pickle
import secrets
import signal
import time
from web_api.service_store import ServiceStore
from web_api.jobs import Jobs

def run(store,once=False):
    import os
    os.environ.setdefault('MATRIX_WORKER_MEMORY_MB','512')
    stopping=False
    worker_id=secrets.token_hex(16)
    def stop(*_):
        nonlocal stopping
        stopping=True
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    while not stopping:
        now=time.time();lease=secrets.token_hex(16)
        with store.connection(True) as db:
            store.cleanup(db)
            db.execute('INSERT OR REPLACE INTO workers VALUES(?,?)',(worker_id,now))
            db.execute("UPDATE jobs SET state='failed',error=?,touched=? WHERE state IN ('running','cancelling') AND deadline<?",(json.dumps({'code':'worker_lost','message':'The calculation worker stopped. Recalculate your input.'}),now,now))
            db.execute("UPDATE jobs SET state='failed',error=?,touched=? WHERE state='queued' AND created<?",(json.dumps({'code':'queue_timeout','message':'No worker became available. Please retry later.'}),now,now-300))
            row=db.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY created LIMIT 1").fetchone()
            if row:db.execute("UPDATE jobs SET state='running',phase='starting',lease=?,deadline=?,touched=? WHERE id=?",(lease,now+15,now,row['id']))
        if not row:
            if once:return
            time.sleep(.25);continue
        manager=Jobs()
        try:
            job=manager.start(json.loads(row['problem']),row['kind'],row['parent'])
            while job.state in ('running','cancelling'):
                with store.connection(True) as db:
                    db.execute('INSERT OR REPLACE INTO workers VALUES(?,?)',(worker_id,time.time()))
                    state=db.execute('SELECT cancel,lease,state FROM jobs WHERE id=?',(row['id'],)).fetchone()
                    if stopping or not state or state['lease']!=lease or state['cancel'] or state['state'] not in ('running','cancelling'):manager.cancel(job)
                    db.execute("UPDATE jobs SET phase=?,deadline=?,touched=? WHERE id=? AND lease=? AND state IN ('running','cancelling')",(job.phase,time.time()+15,time.time(),row['id'],lease))
                time.sleep(.1)
            with store.connection(True) as db:
                state=db.execute('SELECT cancel FROM jobs WHERE id=?',(row['id'],)).fetchone()
                cancelled=not state or state['cancel']
                used=db.execute('SELECT coalesce(sum(length(result)),0) FROM jobs').fetchone()[0]
                raw=pickle.dumps(job.result,protocol=5) if job.result and not cancelled else None
                if raw and used+len(raw)>256*1024*1024:
                    job.state='failed';job.error={'code':'storage_limit','message':'Result storage is full. Retry later.'};raw=None
                db.execute("UPDATE jobs SET state=?,phase=?,error=?,result=?,touched=? WHERE id=? AND lease=? AND state IN ('running','cancelling')",('cancelled' if cancelled else job.state,job.phase,json.dumps(job.error) if job.error else None,raw,time.time(),row['id'],lease))
        except Exception:
            with store.connection(True) as db:db.execute("UPDATE jobs SET state='failed',error=?,touched=? WHERE id=? AND lease=?",(json.dumps({'code':'worker_failed','message':'The calculation could not complete. Try again.'}),time.time(),row['id'],lease))
        finally:manager.close()
        if once:return

if __name__=='__main__':
    multiprocessing.freeze_support()
    parser=argparse.ArgumentParser();parser.add_argument('--once',action='store_true');args=parser.parse_args()
    run(ServiceStore(),args.once)
