"""Local application metadata and query history."""
import json
import sqlite3
from access import vault
from pathlib import Path
from contextlib import contextmanager

class Store:
    def __init__(self, path):
        self.path = str(path)
        with self.connect() as c:
            c.execute("create table if not exists entries (kind text, id text, data text, primary key(kind,id))")
            c.execute("create table if not exists logs (id text primary key, data text)")

    @contextmanager
    def connect(self):
        conn=sqlite3.connect(self.path, timeout=15)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def get(self, kind, key):
        with self.connect() as c:
            row=c.execute("select data from entries where kind=? and id=?",(kind,key)).fetchone()
        return vault.open_record(kind,json.loads(row[0])) if row else None

    def put(self, kind, key, data):
        with self.connect() as c:
            c.execute("insert or replace into entries values (?,?,?)",(kind,key,json.dumps(vault.seal(kind,data),default=str)))
        return data

    def all(self, kind):
        with self.connect() as c:
            rows=c.execute("select id,data from entries where kind=? order by id",(kind,)).fetchall()
        return [{"id":k,**vault.open_record(kind,json.loads(v))} for k,v in rows]

    def delete(self, kind, key):
        with self.connect() as c:
            return c.execute("delete from entries where kind=? and id=?",(kind,key)).rowcount

    def log(self, data):
        with self.connect() as c:
            c.execute("insert into logs values (?,?)",(data["id"],json.dumps(data,default=str)))

    def logs(self, limit=200):
        with self.connect() as c:
            rows=c.execute("select data from logs order by rowid desc limit ?",(limit,)).fetchall()
        return [json.loads(r[0]) for r in rows]
