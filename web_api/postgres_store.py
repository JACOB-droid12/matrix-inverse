"""Postgres persistence with the same bounded, transactional store contract as SQLite."""
from contextlib import contextmanager
import os
from web_api.service_store import ServiceStore


class Record(dict):
    def __getitem__(self, key):
        return tuple(self.values())[key] if isinstance(key, int) else super().__getitem__(key)


def record_factory(cursor):
    names = [column.name for column in cursor.description] if cursor.description else []
    return lambda values: Record(zip(names, values))


class Connection:
    """Translate only the store's fixed SQL dialect; values remain parameterized."""
    def __init__(self, connection):
        self.raw = connection

    def execute(self, sql, params=()):
        sql = sql.replace('?', '%s')
        if sql.startswith('INSERT OR REPLACE INTO branches'):
            sql = sql.replace('INSERT OR REPLACE', 'INSERT') + ' ON CONFLICT(owner) DO UPDATE SET payload=excluded.payload,touched=excluded.touched'
        elif sql.startswith('INSERT OR REPLACE INTO workers'):
            sql = sql.replace('INSERT OR REPLACE', 'INSERT') + ' ON CONFLICT(id) DO UPDATE SET heartbeat=excluded.heartbeat'
        sql = sql.replace('SET count=count+1', 'SET count=rate_buckets.count+1')
        return self.raw.execute(sql, params)


class PostgresStore(ServiceStore):
    def __init__(self, url=None):
        self.url = url or os.environ['DATABASE_URL']

    @contextmanager
    def connection(self, write=False):
        import psycopg
        # Transaction-scoped locks work through Neon's transaction pooler. They
        # preserve SQLite's single-writer admission/size checks across instances.
        with psycopg.connect(self.url, connect_timeout=15, row_factory=record_factory) as raw:
            raw.execute("SET LOCAL statement_timeout = '20s'")
            raw.execute("SET LOCAL lock_timeout = '15s'")
            if write:
                raw.execute('SELECT pg_advisory_xact_lock(617238194)')
            yield Connection(raw)


def migrate(url):
    """Run explicitly against the direct connection before deploying, never per request."""
    import psycopg
    from pathlib import Path
    with psycopg.connect(url, connect_timeout=20) as db:
        db.execute('SELECT pg_advisory_xact_lock(617238194)')
        db.execute((Path(__file__).parent / 'postgres_schema.sql').read_text(encoding='utf-8'))
