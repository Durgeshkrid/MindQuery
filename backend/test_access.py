import sqlite3
from contextlib import closing
from uuid import uuid4
from pathlib import Path

import pytest

import main
from access.guard import AccessStore
from auth_service import AuthStore
from test_app import client


def anonymous(client):
    client.headers.pop("X-Platform-Key", None)


def make_tenant(client, name):
    tid = client.post("/v2/tenants", json={"name": name}).json()["id"]
    p = f"/v2/tenants/{tid}"
    rid = client.post(p + "/roles", json={"name": "Viewer"}).json()["id"]
    return tid, p, rid


def sign_in(client, tid, rid, admin=False):
    user = client.post(f"/v2/tenants/{tid}/users", json={
        "name": "U", "email": f"{uuid4().hex}@example.com",
        "mobile": "+9715" + str(uuid4().int)[:8], "role_ids": [rid]}).json()
    if admin:
        AccessStore(main.store).grant(tid, user["id"])
    auth = AuthStore(main.store)
    token = auth.create_session(tid, user["id"])
    auth.select_role(auth.session(token)["id"], rid)
    return {"Authorization": "Bearer " + token}


@pytest.mark.parametrize("method,path", [
    ("GET", "/v2/tenants"), ("POST", "/v2/tenants"),
    ("GET", "/v2/tenants/default/users"), ("POST", "/v2/tenants/default/users"),
    ("GET", "/v2/tenants/default/logs"), ("PUT", "/v2/tenants/default/admins/x"),
    ("PUT", "/admin/model"), ("PUT", "/v2/dynamic-settings"),
    ("POST", "/query"), ("GET", "/admin/connections"), ("GET", "/openapi.json"),
])
def test_anonymous_is_refused(client, method, path):
    anonymous(client)
    assert client.request(method, path, json={}).status_code == 401


def test_tenant_admin_and_member_scope(client):
    a, pa, ra = make_tenant(client, "A")
    b, pb, rb = make_tenant(client, "B")
    admin, member = sign_in(client, a, ra, admin=True), sign_in(client, a, ra)
    anonymous(client)
    assert client.get(pa + "/users", headers=admin).status_code == 200
    assert client.get(pb + "/users", headers=admin).status_code == 403
    assert client.get(pa + "/users", headers=member).status_code == 403
    assert client.post(pa + "/users", headers=member, json={}).status_code == 403
    assert client.put(pa + "/admins/x", headers=admin).status_code == 403
    assert client.post("/v2/tenants", headers=admin, json={"name": "C"}).status_code == 403
    assert [t["id"] for t in client.get("/v2/tenants", headers=member).json()] == [a]
    assert [r["id"] for r in client.get(pa + "/roles", headers=member).json()] == [ra]
    assert client.get(pa + "/connections", headers=member).json() == []
    assert client.get(pb + "/roles", headers=member).status_code == 403


def test_role_program_allows_limits_and_model(client):
    tid, pa, rid = make_tenant(client, "Program access")
    client.put(pa + "/roles/" + rid, json={
        "name": "Configured",
        "description": "",
        "objects": {},
        "programs": ["limits", "model"]
    })
    member = sign_in(client, tid, rid)
    anonymous(client)
    assert client.get("/admin/guardrails", headers=member).status_code == 200
    assert client.put("/admin/guardrails", headers=member, json={"max_rows": 25}).status_code == 200
    assert client.get("/admin/model", headers=member).status_code == 200


def test_inactive_tenant_loses_access(client):
    a, pa, ra = make_tenant(client, "A")
    admin = sign_in(client, a, ra, admin=True)
    client.put(pa, json={"name": "A", "status": "inactive"})
    anonymous(client)
    assert client.get(pa + "/users", headers=admin).status_code == 401


def test_sqlite_is_platform_only_and_state_database_is_blocked(client):
    a, pa, ra = make_tenant(client, "A")
    admin = sign_in(client, a, ra, admin=True)
    path = Path.cwd() / f"guard-{uuid4()}.db"
    try:
        with closing(sqlite3.connect(path)) as c:
            c.execute("create table t(x)")
        config = {"name": "n", "driver": "sqlite", "database": str(path)}
        assert client.post(pa + "/connections", json=config).status_code == 201
        state = {**config, "database": str(main.store.path)}
        assert client.post(pa + "/connections", json=state).status_code == 400
        anonymous(client)
        assert client.post(pa + "/connections", json=config, headers=admin).status_code == 403
    finally:
        path.unlink(missing_ok=True)


def test_stored_password_is_not_sent_to_a_new_host(client):
    a, pa, _ = make_tenant(client, "A")
    config = {"name": "n", "driver": "postgresql", "host": "db.internal",
              "database": "erp", "username": "u", "password": "secret"}
    cid = client.post(pa + "/connections", json=config).json()["id"]
    moved = {**config, "host": "evil.example", "password": None}
    assert client.put(pa + f"/connections/{cid}", json=moved).status_code == 400
    assert client.post(pa + f"/connections/test?connection_id={cid}", json=moved).status_code == 400
