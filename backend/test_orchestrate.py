"""End to end: two domains on two databases, through /chat."""
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest

import main
from access import domains, orchestrate
from test_access import sign_in
from test_app import client

QUESTION = "Total salary and total stock quantity"


@pytest.fixture
def world(client):
    paths = []
    tid = client.post("/v2/tenants", json={"name": "M"}).json()["id"]
    p = f"/v2/tenants/{tid}"

    def database(script, table):
        path = Path.cwd() / f"multi-{uuid4()}.db"
        paths.append(path)
        with closing(sqlite3.connect(path)) as c:
            c.executescript(script)
        cid = client.post(p + "/connections", json={"name": table, "driver": "sqlite",
                                                    "database": str(path)}).json()["id"]
        oid = client.put(p + "/objects", json={"connection_id": cid, "name": table, "kind": "table"}).json()["id"]
        return cid, oid

    hr = database("CREATE TABLE employees (id INTEGER PRIMARY KEY, salary INTEGER);"
                  "INSERT INTO employees VALUES (1,10),(2,20);", "employees")
    wh = database("CREATE TABLE stock (id INTEGER PRIMARY KEY, quantity INTEGER);"
                  "INSERT INTO stock VALUES (1,5),(2,7);", "stock")
    client.put(p + "/active-connection", json={"connection_id": hr[0]})
    rid = client.post(p + "/roles", json={"name": "Analyst", "programs": ["chat"]}).json()["id"]
    ids = {}
    for code, name, description, (cid, oid) in (("HR", "Human Resources", "salary payroll", hr),
                                               ("WH", "Warehouse", "stock quantity", wh)):
        did = client.post(p + "/domains", json={"code": code, "name": name, "description": description,
                                                "connection_id": cid}).json()["id"]
        client.put(p + f"/domains/{did}/objects", json={"object_ids": [oid]})
        client.post(p + f"/roles/{rid}/permissions", json={"domain_id": did, "resource_type": "object",
                    "resource_id": oid, "action": "execute_query", "effect": "allow"})
        ids[code] = did

    def user(*codes):
        headers = sign_in(client, tid, rid)
        [account] = client.get(p + "/users").json()
        for code in codes:
            done = client.put(p + f"/users/{account['id']}/domains/{ids[code]}", json={"role_ids": [rid]})
            assert done.status_code == 200, done.text
        return headers

    yield client, p, tid, user
    for path in paths:
        path.unlink(missing_ok=True)


def ask(client, p, headers, question=QUESTION):
    return client.post(p + "/chat", json={"role_id": "*", "question": question}, headers=headers)


def test_both_domains_run_on_their_own_database(world):
    client, p, _, user = world
    response = ask(client, p, user("HR", "WH"))
    assert response.status_code == 200, response.text
    found = {s["domain"]: list(s["rows"][0].values())[0] for s in response.json()["sections"]}
    assert found == {"HR": 30, "WH": 12}


def test_unassigned_domain_is_left_out(world):
    client, p, _, user = world
    response = ask(client, p, user("HR"))
    assert response.status_code == 200, response.text
    assert [s["domain"] for s in response.json()["sections"]] == ["HR"]
    assert "Warehouse" in response.json()["left_out"][0]
    assert "stock" not in response.json()["sql"]


def test_no_assignment_is_refused(world):
    client, p, _, user = world
    assert ask(client, p, user()).status_code == 403


def test_shared_wording_asks_for_clarification(client):
    result = {"domains": [{"code": "A", "confidence": 0.4}]}
    found = [{"code": "A", "name": "Alpha", "config": {}}]
    confident, unsure = orchestrate.select(result, found)
    assert not confident and len(unsure) == 1
