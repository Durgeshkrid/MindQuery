"""Phase 8: cases not covered by the earlier test files."""
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest

import auth_service
import main
from access.guard import PUBLIC
from test_access import anonymous, make_tenant, sign_in
from test_app import client
from test_orchestrate import ask, world

EXPECTED_PUBLIC = {
    ("GET", "/health"), ("GET", "/v2/status"),
    ("POST", "/v2/auth/request-otp"), ("POST", "/v2/auth/verify-otp"),
    ("POST", "/v2/auth/select-role"), ("GET", "/v2/auth/me"), ("POST", "/v2/auth/logout"),
    ("GET", "/v2/products"), ("GET", "/v2/public-settings"), ("POST", "/v2/assistant"),
}


def test_public_routes_do_not_grow_unnoticed():
    assert PUBLIC == EXPECTED_PUBLIC


def test_every_other_route_refuses_anonymous_calls(client):
    anonymous(client)
    checked, open_routes = 0, []
    for path, operations in main.app.openapi()["paths"].items():
        url = path
        while "{" in url:
            url = url[:url.index("{")] + "x" + url[url.index("}") + 1:]
        for method in (m.upper() for m in operations):
            if (method, path) in PUBLIC:
                continue
            checked += 1
            status = client.request(method, url, json={}).status_code
            if status != 401:
                open_routes.append((method, path, status))
    assert checked > 20
    assert not open_routes, open_routes


def test_same_role_name_means_different_access_per_tenant(client):
    a, pa, _ = make_tenant(client, "A")
    b, pb, _ = make_tenant(client, "B")
    first = client.post(pa + "/roles", json={"name": "HR Manager", "programs": ["chat", "logs"]}).json()["id"]
    second = client.post(pb + "/roles", json={"name": "HR Manager", "programs": ["chat"]}).json()["id"]
    resources = lambda p, rid: {x["resource_id"] for x in client.get(p + f"/roles/{rid}/permissions").json()}
    assert resources(pa, first) == {"chat", "logs"}
    assert resources(pb, second) == {"chat"}
    assert client.get(pb + f"/roles/{first}/permissions").status_code == 404


def test_ambiguous_question_asks_for_clarification(client):
    tid, p, _ = make_tenant(client, "Q")
    rid = client.post(p + "/roles", json={"name": "R", "programs": ["chat"]}).json()["id"]
    domains = [client.post(p + "/domains", json={"code": code, "name": name, "description": "ledger"}).json()["id"]
               for code, name in (("ALPHA", "Alpha"), ("BETA", "Beta"))]
    headers = sign_in(client, tid, rid)
    [user] = client.get(p + "/users").json()
    for did in domains:
        client.put(p + f"/users/{user['id']}/domains/{did}", json={"role_ids": [rid]})
    response = client.post(p + "/chat", json={"role_id": "*", "question": "Show ledger"}, headers=headers)
    assert response.status_code == 409, response.text
    assert "Alpha" in response.json()["detail"]["message"]


def test_refuse_policy_blocks_a_partly_permitted_question(world):
    client, p, _, user = world
    headers = user("HR")
    warehouse = next(d for d in client.get(p + "/domains", headers={}).json() if d["code"] == "WH")
    body = {k: warehouse[k] for k in ("code", "name", "description", "status", "connection_id", "ai_instructions")}
    body["config"] = {"partial_access": "refuse"}
    assert client.put(p + f"/domains/{warehouse['id']}", json=body).status_code == 200
    assert ask(client, p, headers).status_code == 403


@pytest.fixture
def chat(client):
    path = Path.cwd() / f"security-{uuid4()}.db"
    with closing(sqlite3.connect(path)) as c:
        c.executescript("CREATE TABLE invoices (id INTEGER PRIMARY KEY, region TEXT);"
                        "INSERT INTO invoices VALUES (1,'West');")
    tid = client.post("/v2/tenants", json={"name": "S"}).json()["id"]
    p = f"/v2/tenants/{tid}"
    cid = client.post(p + "/connections", json={"name": "c", "driver": "sqlite", "database": str(path)}).json()["id"]
    client.put(p + "/active-connection", json={"connection_id": cid})
    oid = client.put(p + "/objects", json={"connection_id": cid, "name": "invoices", "kind": "table"}).json()["id"]
    roles, queries = [], []
    for name in ("First", "Second"):
        rid = client.post(p + "/roles", json={"name": name, "programs": ["chat"],
                          "objects": {oid: ["region"]}}).json()["id"]
        made = client.post(p + "/queries", json={"name": name, "question": f"{name} regions", "role_id": rid,
            "connection_id": cid, "definition": {"type": "builder", "root": oid,
                                                 "fields": [{"object_id": oid, "column": "region"}]}})
        assert made.status_code == 201, made.text
        roles.append(rid)
        queries.append(made.json()["id"])
    headers = sign_in(client, tid, roles[0])
    body = {"role_id": roles[0], "question": "First regions"}
    assert client.post(p + "/chat", json=body, headers=headers).status_code == 200
    yield client, p, headers, body, roles, queries
    path.unlink(missing_ok=True)


def test_changed_ids_do_not_widen_access(chat):
    client, p, headers, body, roles, queries = chat
    not_held = {**body, "role_id": roles[1]}
    assert client.post(p + "/chat", json=not_held, headers=headers).status_code == 403
    other_query = {**body, "query_id": queries[1]}
    assert client.post(p + "/chat", json=other_query, headers=headers).status_code == 404
    elsewhere = client.post("/v2/tenants", json={"name": "Other"}).json()["id"]
    assert client.post(f"/v2/tenants/{elsewhere}/chat", json=body, headers=headers).status_code == 403


def test_expired_session_cannot_query(chat):
    client, p, headers, body, *_ = chat
    token = headers["Authorization"].split()[1]
    with main.store.connect() as c:
        c.execute("UPDATE auth_sessions SET idle_expires_at=? WHERE token_hash=?",
                  ((auth_service.now() - timedelta(seconds=1)).isoformat(), auth_service.token_hash(token)))
    assert client.post(p + "/chat", json=body, headers=headers).status_code == 401


def test_deactivated_tenant_loses_chat_and_session(chat):
    client, p, headers, body, *_ = chat
    assert client.put(p, json={"name": "S", "status": "inactive"}).status_code == 200
    assert client.post(p + "/chat", json=body, headers=headers).status_code == 401
    assert client.get("/v2/auth/me", headers=headers).status_code == 401
