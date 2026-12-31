import main
from access import domains
from test_access import anonymous, make_tenant, sign_in
from test_app import client


def domain_input(code, **extra):
    return {"code": code, "name": code.title(), **extra}


def add_user(client, p, rid, n):
    return client.post(p + "/users", json={"name": "N", "email": f"n{n}@example.com",
                       "mobile": f"+97150999000{n}", "role_ids": [rid]}).json()["id"]


def test_existing_access_moves_to_general_domain(client):
    tid, p, rid = make_tenant(client, "A")
    client.put(p + f"/roles/{rid}", json={"name": "Viewer", "programs": ["chat", "logs"]})
    uid = add_user(client, p, rid, 1)
    access = client.get(p + f"/users/{uid}/access").json()
    assert [d["code"] for d in access] == ["GENERAL"]
    assert access[0]["roles"] == [{"role_id": rid, "source": "legacy"}]
    perms = client.get(p + f"/roles/{rid}/permissions").json()
    assert {x["resource_id"] for x in perms} == {"chat", "logs"}
    assert client.delete(p + f"/roles/{rid}/permissions/{perms[0]['id']}").status_code == 409
    client.put(p + f"/roles/{rid}", json={"name": "Viewer", "programs": ["chat"]})
    assert len(client.get(p + f"/roles/{rid}/permissions").json()) == 1
    client.delete(p + f"/users/{uid}")
    with domains.db(main.store) as c:
        assert c.execute("SELECT COUNT(*) FROM ac_user_roles WHERE user_id=?", (uid,)).fetchone()[0] == 0


def test_multiple_domains_and_roles_survive_sync(client):
    tid, p, rid = make_tenant(client, "A")
    second = client.post(p + "/roles", json={"name": "HR Manager"}).json()["id"]
    uid = add_user(client, p, rid, 2)
    hr = client.post(p + "/domains", json=domain_input("HR")).json()["id"]
    assert client.post(p + "/domains", json=domain_input("HR")).status_code == 409
    assert client.put(p + f"/users/{uid}/domains/{hr}", json={"role_ids": [rid, second]}).status_code == 200
    deny = {"domain_id": hr, "resource_type": "program", "resource_id": "logs",
            "action": "view", "effect": "deny"}
    assert client.post(p + f"/roles/{second}/permissions", json=deny).status_code == 201
    domains.initialize(main.store)  # simulates a restart
    access = {d["code"]: d for d in client.get(p + f"/users/{uid}/access").json()}
    assert set(access) == {"GENERAL", "HR"} and len(access["HR"]["roles"]) == 2
    assert len(client.get(p + f"/roles/{second}/permissions").json()) == 1
    assert client.get(p + "/audit").json()


def test_cross_tenant_references_are_refused(client):
    a, pa, ra = make_tenant(client, "A")
    b, pb, rb = make_tenant(client, "B")
    ua = add_user(client, pa, ra, 3)
    hr_a = client.post(pa + "/domains", json=domain_input("HR")).json()["id"]
    hr_b = client.post(pb + "/domains", json=domain_input("HR")).json()["id"]
    assert client.put(pa + f"/users/{ua}/domains/{hr_b}", json={"role_ids": [ra]}).status_code == 404
    assert client.put(pa + f"/users/{ua}/domains/{hr_a}", json={"role_ids": [rb]}).status_code == 404
    assert client.put(pb + f"/users/{ua}/domains/{hr_b}", json={"role_ids": [rb]}).status_code == 404
    bad = domain_input("FIN", connection_id="not-ours")
    assert client.post(pa + "/domains", json=bad).status_code == 404


def test_only_tenant_admins_manage_domains(client):
    tid, p, rid = make_tenant(client, "A")
    admin, member = sign_in(client, tid, rid, admin=True), sign_in(client, tid, rid)
    anonymous(client)
    assert client.get(p + "/domains").status_code == 401
    assert client.get(p + "/domains", headers=member).status_code == 403
    assert client.post(p + "/domains", headers=admin, json=domain_input("HR")).status_code == 201
    assert client.put(p + "/code", headers=admin, json={"code": "ACME"}).status_code == 403
