from auth_service import AuthStore
import auth_service
import pytest
import main
from store import Store
from pathlib import Path
from uuid import uuid4
from fastapi.testclient import TestClient

@pytest.fixture
def client(monkeypatch):
    path=Path.cwd()/f"auth-test-state-{uuid4()}.db"
    monkeypatch.setattr(main,"store",Store(path))
    try:
        with TestClient(main.app) as c:
            yield c
    finally:
        path.unlink(missing_ok=True)


def test_email_otp_and_role_selection(client, monkeypatch):
    monkeypatch.delenv("QUERYMIND_DISABLE_EMAIL_OTP", raising=False)
    sent = {}
    def fake_send_email(destination, otp):
        sent.update(destination=destination, otp=otp)
    monkeypatch.setattr(auth_service, "send_email_sendgrid", fake_send_email)

    roles = client.get("/v2/tenants/default/roles").json()
    role = roles[0]
    updated_role = client.put(f"/v2/tenants/default/roles/{role['id']}", json={
        "name": role["name"],
        "description": role.get("description", ""),
        "objects": role.get("objects", {}),
        "programs": ["chat", "queries", "logs"]
    })
    assert updated_role.status_code == 200, updated_role.text
    user = client.post("/v2/tenants/default/users", json={
        "name": "Test User", "email": "Test.User@example.com", "mobile": "+971501234567",
        "status": "active", "role_ids": [role["id"]]
    })
    assert user.status_code == 201, user.text

    requested = client.post("/v2/auth/request-otp", json={
        "tenant_id": "default", "method": "email", "email": "test.user@example.com"
    })
    assert requested.status_code == 200, requested.text
    assert requested.json()["destination"] == "t***@example.com"
    assert sent["destination"] == "test.user@example.com"

    verified = client.post("/v2/auth/verify-otp", json={
        "challenge_id": requested.json()["challenge_id"], "otp": sent["otp"]
    })
    assert verified.status_code == 200, verified.text
    token = verified.json()["session_token"]
    assert verified.json()["roles"][0]["id"] == role["id"]
    assert verified.json()["roles"][0]["programs"] == ["chat", "queries", "logs"]

    denied = client.post("/v2/auth/select-role", json={"role_id": "not-assigned"},
                         headers={"Authorization": f"Bearer {token}"})
    assert denied.status_code == 403
    selected = client.post("/v2/auth/select-role", json={"role_id": role["id"]},
                           headers={"Authorization": f"Bearer {token}"})
    assert selected.status_code == 200
    assert selected.json()["authenticated"] is True
    assert client.get("/v2/auth/me", headers={"Authorization": f"Bearer {token}"}).json()["selected_role_id"] == role["id"]
    assert client.post("/v2/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert client.get("/v2/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_email_validation_without_otp(client, monkeypatch):
    monkeypatch.setenv("QUERYMIND_DISABLE_EMAIL_OTP", "true")
    role = client.get("/v2/tenants/default/roles").json()[0]
    client.post("/v2/tenants/default/users", json={
        "name": "Validated User", "email": "validated@example.com",
        "mobile": "+971501234599", "status": "active", "role_ids": [role["id"]]
    })

    def should_not_send(*args, **kwargs):
        raise AssertionError("SendGrid should not be called in validation-only mode")
    monkeypatch.setattr(auth_service, "send_email_sendgrid", should_not_send)

    response = client.post("/v2/auth/request-otp", json={
        "tenant_id": "default", "method": "email", "email": "validated@example.com"
    })
    assert response.status_code == 200, response.text
    assert response.json()["validated"] is True
    assert response.json()["roles"][0]["id"] == role["id"]
    assert response.json()["session_token"]


def test_invalid_contact_and_unknown_user(client):
    invalid_email = client.post("/v2/auth/request-otp", json={
        "tenant_id": "default", "method": "email", "email": "not-an-email"
    })
    assert invalid_email.status_code == 422
    invalid_mobile = client.post("/v2/auth/request-otp", json={
        "tenant_id": "default", "method": "mobile", "mobile": "0501234567"
    })
    assert invalid_mobile.status_code == 422
    unknown = client.post("/v2/auth/request-otp", json={
        "tenant_id": "default", "method": "email", "email": "missing@example.com"
    })
    assert unknown.status_code == 401


def test_sms_provider_is_configurable(client, monkeypatch):
    sent = {}
    monkeypatch.setattr(auth_service, "send_sms_configurable", lambda destination, otp: sent.update(destination=destination, otp=otp))
    role = client.get("/v2/tenants/default/roles").json()[0]
    created = client.post("/v2/tenants/default/users", json={
        "name": "SMS User", "email": "sms@example.com", "mobile": "+971501234568",
        "role_ids": [role["id"]]
    })
    assert created.status_code == 201
    response = client.post("/v2/auth/request-otp", json={
        "tenant_id": "default", "method": "mobile", "mobile": "+971501234568"
    })
    assert response.status_code == 200, response.text
    assert sent["destination"] == "+971501234568"


def test_tenant_session_policy_idle_expiry_and_concurrency(client, monkeypatch):
    import auth_service
    from datetime import timedelta
    from tenant_store import TenantStore
    sent = {}
    monkeypatch.setattr(auth_service, "send_email_sendgrid", lambda destination, otp: sent.update(otp=otp))
    role = client.get("/v2/tenants/default/roles").json()[0]
    user = client.post("/v2/tenants/default/users", json={
        "name":"Session Policy User", "email":"session-policy@example.com",
        "mobile":"+971501234580", "role_ids":[role["id"]]}).json()
    # Short, tenant-specific idle window and a single concurrent session.
    client.put("/v2/tenants/default", json={
        "name":"Default tenant", "description":"", "status":"active",
        "session_timeout_minutes":60, "idle_timeout_minutes":1,
        "max_concurrent_sessions":1, "remember_me_enabled":True, "session_enabled":True})
    auth = AuthStore(main.store)
    first = auth.create_session("default", user["id"], TenantStore(main.store).tenant("default"), True)
    first_session = auth.session(first)
    assert first_session["tenant_id"] == "default"
    assert first_session["remember_me"] == 1
    second = auth.create_session("default", user["id"], TenantStore(main.store).tenant("default"))
    assert auth.session(first) is None
    assert auth.session(second) is not None
    # Expire the idle deadline in storage and verify backend rejection/revocation.
    with main.store.connect() as conn:
        conn.execute("UPDATE auth_sessions SET idle_expires_at=? WHERE token_hash=?",
                     ((auth_service.now()-timedelta(seconds=1)).isoformat(), auth_service.token_hash(second)))
    assert auth.session(second) is None
    with main.store.connect() as conn:
        row=conn.execute("SELECT revoked_at FROM auth_sessions WHERE token_hash=?",
                         (auth_service.token_hash(second),)).fetchone()
    assert row[0] is not None


def test_session_policy_isolated_by_tenant(client):
    from tenant_store import TenantStore
    repo=TenantStore(main.store)
    a=client.post("/v2/tenants",json={"name":"Tenant A"}).json()
    b=client.post("/v2/tenants",json={"name":"Tenant B"}).json()
    # Distinct tenant settings remain attached to their own tenant records.
    for tenant, timeout in ((a,15),(b,120)):
        client.put(f"/v2/tenants/{tenant['id']}",json={
            "name":tenant["name"],"description":"","status":"active",
            "session_timeout_minutes":timeout,"idle_timeout_minutes":5,
            "max_concurrent_sessions":2,"remember_me_enabled":False,"session_enabled":True})
    assert repo.tenant(a["id"])["session_config"]["session_timeout_minutes"] == 15
    assert repo.tenant(b["id"])["session_config"]["session_timeout_minutes"] == 120


def test_absolute_expiry_cannot_be_extended_by_activity(client):
    from datetime import timedelta
    from tenant_store import TenantStore
    user = client.post("/v2/tenants/default/users", json={
        "name":"Absolute Expiry User", "email":"absolute-expiry@example.com",
        "mobile":"+971501234581", "role_ids":[]}).json()
    auth = AuthStore(main.store)
    tenant = TenantStore(main.store).tenant("default")
    raw = auth.create_session("default", user["id"], tenant)
    with main.store.connect() as conn:
        conn.execute("UPDATE auth_sessions SET absolute_expires_at=?,expires_at=? WHERE token_hash=?",
                     ((auth_service.now()-timedelta(seconds=1)).isoformat(),
                      (auth_service.now()-timedelta(seconds=1)).isoformat(),
                      auth_service.token_hash(raw)))
    assert auth.session(raw, meaningful_activity=True) is None
