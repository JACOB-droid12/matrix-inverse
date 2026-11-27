"""Private operator commands: aggregate state and consistent SQLite backups."""
import argparse
import json
from pathlib import Path
import sqlite3
import time
from web_api.service_store import ServiceStore

def backup(store,target):
    target=Path(target)
    if target.exists():raise ValueError('Choose a new backup file; existing files are never overwritten.')
    with store.connection() as source,sqlite3.connect(target) as dest:source.backup(dest)
    return str(target)

def stats(store):
    with store.connection() as db:
        return {'jobs':{row['state']:row['n'] for row in db.execute('SELECT state,count(*) n FROM jobs GROUP BY state')},
            'workersReady':db.execute('SELECT count(*) FROM workers WHERE heartbeat>?',(time.time()-30,)).fetchone()[0],
            'shares':db.execute('SELECT count(*) FROM shares WHERE expires>?',(time.time(),)).fetchone()[0],
            'resultBytes':db.execute('SELECT coalesce(sum(length(result)),0) FROM jobs').fetchone()[0],
            'shareBytes':db.execute('SELECT coalesce(sum(length(payload)),0) FROM shares').fetchone()[0]}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['stats','backup']);parser.add_argument('target',nargs='?');args=parser.parse_args();store=ServiceStore()
    if args.command=='backup' and not args.target:parser.error('backup needs a new output file')
    print(json.dumps(stats(store) if args.command=='stats' else {'backup':backup(store,args.target)}))
