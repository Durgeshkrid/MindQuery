from test_access import anonymous, make_tenant, sign_in
from test_app import client


def test_user_sees_only_own_access(client):
    tid, p, rid = make_tenant(client, "A")
    other, po, ro = make_tenant(client, "B")
    member = sign_in(client, tid, rid)
    anonymous(client)
    body = client.get(p + "/my-access", headers=member).json()
    assert body["tenant"] == "A"
    assert body["domains"] == [{"code": "GENERAL", "name": "General", "status": "active", "roles": ["Viewer"]}]
    assert client.get(po + "/my-access", headers=member).status_code == 403
    assert client.get(p + "/my-access").status_code == 401
    assert client.get(p + "/audit", headers=member).status_code == 403
