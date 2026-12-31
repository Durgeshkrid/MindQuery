"""End to end through /chat with the real application."""
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from test_access import sign_in
from test_app import client


def test_chat_applies_rules(client):
    path = Path.cwd() / f"enforce-api-{uuid4()}.db"
    try:
        with closing(sqlite3.connect(path)) as c:
            c.executescript("""CREATE TABLE invoices (id INTEGER PRIMARY KEY, region TEXT, amount NUMERIC);
                INSERT INTO invoices VALUES (1,'West',100),(2,'East',25);""")
        tid = client.post("/v2/tenants", json={"name": "E"}).json()["id"]
        p = f"/v2/tenants/{tid}"
        cid = client.post(p + "/connections", json={"name": "ERP", "driver": "sqlite",
                                                    "database": str(path)}).json()["id"]
        client.put(p + "/active-connection", json={"connection_id": cid})
        oid = client.put(p + "/objects", json={"connection_id": cid, "name": "invoices",
                                               "kind": "table"}).json()["id"]
        rid = client.post(p + "/roles", json={"name": "F", "programs": ["chat"],
                          "objects": {oid: ["region", "amount"]}}).json()["id"]
        query = {"name": "q", "question": "Amounts by region", "role_id": rid, "connection_id": cid,
                 "definition": {"type": "builder", "root": oid, "fields": [
                     {"object_id": oid, "column": "region", "alias": "region"},
                     {"object_id": oid, "column": "amount", "alias": "amount"}], "order_by": "region"}}
        assert client.post(p + "/queries", json=query).status_code == 201
        headers = sign_in(client, tid, rid)
        ask = {"role_id": rid, "question": query["question"]}
        first = client.post(p + "/chat", json=ask, headers=headers)
        assert first.status_code == 200, first.text
        assert len(first.json()["rows"]) == 2
        domain = client.get(p + "/domains").json()[0]["id"]
        deny = {"domain_id": domain, "resource_type": "object", "resource_id": oid, "action": "execute_query",
                "effect": "deny", "row_filters": [{"column": "region", "operator": "eq", "value": "East"}]}
        assert client.post(p + f"/roles/{rid}/permissions", json=deny).status_code == 201
        second = client.post(p + "/chat", json=ask, headers=headers)
        assert second.status_code == 200, second.text
        assert [r["region"] for r in second.json()["rows"]] == ["West"]
        assert client.post(p + "/chat", json={**ask, "role_id": "*", "question": "Total amount by region"},
                           headers=headers).status_code == 200
        block = {**deny, "row_filters": None, "columns": ["amount"]}
        assert client.post(p + f"/roles/{rid}/permissions", json=block).status_code == 201
        assert client.post(p + "/chat", json=ask, headers=headers).status_code == 403
    finally:
        path.unlink(missing_ok=True)
