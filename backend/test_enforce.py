import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine

import main
from access import domains, enforce
from auth_service import AuthStore
from tenant_reports import build_report
from tenant_store import TenantStore
from test_app import client


@pytest.fixture
def world(client):
    enforce.close()
    path = Path.cwd() / f"enforce-{uuid4()}.db"
    with closing(sqlite3.connect(path)) as c:
        c.executescript("""CREATE TABLE staff (id INTEGER PRIMARY KEY, name TEXT, dept TEXT, salary INTEGER);
            INSERT INTO staff VALUES (1,'A','HR',10),(2,'B','IT',20),(3,'C','OPS',30);""")
    repo, tid = TenantStore(main.store), uuid4().hex
    repo.put_tenant(tid, {"name": "T", "status": "active", "active_connection_id": "c1"})
    repo.put(tid, "connections", "c1", {"name": "erp", "url": f"sqlite:///{path}"})
    repo.put(tid, "objects", "o1", {"connection_id": "c1", "name": "staff", "kind": "table", "schema": None,
             "columns": [{"name": n, "included": True} for n in ("id", "name", "dept", "salary")]})
    for rid in ("r1", "r2"):
        repo.put(tid, "roles", rid, {"name": rid, "programs": ["chat"], "objects": {}})
    repo.put(tid, "users", "u1", {"name": "U", "status": "active", "role_ids": ["r1", "r2"]})
    domains.sync_tenant(main.store, tid)
    engine = create_engine(f"sqlite:///{path}")

    def grant(rid, columns=None, rows=None, effect="allow"):
        import json
        did = domains.stable_id("domain", tid, "GENERAL")
        with domains.db(main.store) as c:
            c.execute("INSERT INTO ac_permissions VALUES (?,?,?,?,'object','o1','execute_query',?,?,?,'manual')",
                      (tid, uuid4().hex, rid, did, effect, None if columns is None else json.dumps(columns),
                       None if rows is None else json.dumps(rows)))

    def run(columns, role="*"):
        auth = AuthStore(main.store)
        token = auth.create_session(tid, "u1")
        auth.select_role(auth.session(token)["id"], "r1")
        enforce.open_context(main.store, auth.session(token), tid, role)
        definition = {"type": "builder", "root": "o1",
                      "fields": [{"object_id": "o1", "column": n, "alias": n} for n in columns]}
        stmt = build_report(repo, tid, {"id": "c1"}, enforce.effective_role(tid, role),
                            {"definition": definition}, engine)
        with engine.connect() as conn:
            return sorted(tuple(r) for r in conn.execute(stmt))

    yield grant, run, tid
    enforce.close()
    engine.dispose()
    path.unlink(missing_ok=True)


def dept(value):
    return [{"column": "dept", "operator": "eq", "value": value}]


def refused(run, *args, **kwargs):
    with pytest.raises(HTTPException) as error:
        run(*args, **kwargs)
    assert error.value.status_code == 403


def test_default_deny(world):
    grant, run, _ = world
    refused(run, ["name"])


def test_row_and_column_rules(world):
    grant, run, _ = world
    grant("r1", ["name", "dept"], dept("HR"))
    assert run(["name"]) == [("A",)]
    refused(run, ["salary"])


def test_roles_do_not_merge_into_wider_access(world):
    grant, run, _ = world
    grant("r1", ["name", "salary"], dept("HR"))
    grant("r2", ["name"])
    assert run(["name"]) == [("A",), ("B",), ("C",)]
    assert run(["name", "salary"]) == [("A", 10)]


def test_filtered_grants_combine_rows(world):
    grant, run, _ = world
    grant("r1", ["name"], dept("HR"))
    grant("r2", ["name"], dept("IT"))
    assert run(["name"]) == [("A",), ("B",)]
    assert run(["name"], role="r1") == [("A",)]


def test_deny_wins_even_when_another_role_is_selected(world):
    grant, run, _ = world
    grant("r1")
    grant("r2", ["salary"], effect="deny")
    grant("r2", rows=dept("OPS"), effect="deny")
    assert run(["name"], role="r1") == [("A",), ("B",)]
    refused(run, ["salary"], role="r1")


def test_bad_row_rule_fails_closed_and_is_audited(world):
    grant, run, tid = world
    grant("r1", rows=[{"column": "missing", "operator": "eq", "value": "x"}])
    refused(run, ["name"])
    with domains.db(main.store) as c:
        assert c.execute("SELECT COUNT(*) FROM ac_audit WHERE tenant_id=? AND session_id IS NOT NULL",
                         (tid,)).fetchone()[0] >= 1
