import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import main
from dynamic_sql import schema_context
from tenant_store import TenantStore
from test_app import client


def test_table_notes_are_saved_kept_and_given_to_the_planner(client):
    path = Path.cwd() / f"notes-{uuid4()}.db"
    try:
        with closing(sqlite3.connect(path)) as c:
            c.execute("CREATE TABLE inv (id INTEGER PRIMARY KEY, amount NUMERIC)")
        tid = client.post("/v2/tenants", json={"name": "N"}).json()["id"]
        p = f"/v2/tenants/{tid}"
        cid = client.post(p + "/connections", json={"name": "n", "driver": "sqlite",
                                                    "database": str(path)}).json()["id"]
        select = {"connection_id": cid, "name": "inv", "kind": "table"}
        oid = client.put(p + "/objects", json=select).json()["id"]
        notes = {"description": "Supplier invoices", "instructions": "One row per invoice."}
        assert client.put(p + f"/objects/{oid}/notes", json=notes).status_code == 200
        assert client.put(p + "/objects", json=select).json()["instructions"] == notes["instructions"]
        repo = TenantStore(main.store)
        context = schema_context(repo, tid, repo.get(tid, "connections", cid),
                                 {"objects": {oid: ["id", "amount"]}})
        assert context["objects"][0]["description"] == notes["description"]
        assert client.put(p + "/objects/missing/notes", json=notes).status_code == 404
    finally:
        path.unlink(missing_ok=True)
