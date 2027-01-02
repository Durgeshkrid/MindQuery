"""Deny-by-default HTTP access guard (Phase 2a).

Anything not listed here needs the platform key, or, for tenant-scoped paths,
an administrator of that same tenant.
"""
import hmac
import logging
import os
import re
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException
from sqlalchemy.engine import make_url
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from auth_service import AuthStore
from tenant_store import TenantStore

log = logging.getLogger("querymind.access")
principal = ContextVar("querymind_principal", default=None)

PUBLIC = {
    ("GET", "/health"), ("GET", "/v2/status"),
    ("POST", "/v2/auth/request-otp"), ("POST", "/v2/auth/verify-otp"),
    ("POST", "/v2/auth/select-role"), ("GET", "/v2/auth/me"), ("POST", "/v2/auth/logout"),
    ("GET", "/v2/products"), ("GET", "/v2/public-settings"), ("POST", "/v2/assistant"),
}
TENANT = re.compile(r"^/v2/tenants/([^/]+)(/.*)?$")
SESSION_PATH = re.compile(r"^/(chat|dynamic-query|queries/[^/]+/test)$")
MEMBER_READ = re.compile(r"^/(connections|objects|roles|queries|my-access)$")


class AccessStore:
    def __init__(self, store):
        self.store = store

    def initialize(self):
        with self.store.connect() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS ac_tenant_admins (
                tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
                PRIMARY KEY (tenant_id, user_id))""")

    def is_admin(self, tid, uid):
        with self.store.connect() as c:
            return c.execute("SELECT 1 FROM ac_tenant_admins WHERE tenant_id=? AND user_id=?",
                             (tid, uid)).fetchone() is not None

    def grant(self, tid, uid):
        if not TenantStore(self.store).get(tid, "users", uid):
            raise HTTPException(404, "User not found in this tenant.")
        with self.store.connect() as c:
            c.execute("INSERT OR IGNORE INTO ac_tenant_admins VALUES (?,?)", (tid, uid))

    def revoke(self, tid, uid):
        with self.store.connect() as c:
            c.execute("DELETE FROM ac_tenant_admins WHERE tenant_id=? AND user_id=?", (tid, uid))


def has_platform_key(headers):
    expected = os.getenv("QUERYMIND_PLATFORM_ADMIN_KEY", "")
    supplied = headers.get("x-platform-key", "")
    return len(expected) >= 32 and hmac.compare_digest(expected.encode(), supplied.encode("latin-1"))


def session_principal(store, headers):
    """Identity from the bearer token only. Never from path, query or body."""
    value = headers.get("authorization", "")
    if not value.lower().startswith("bearer "):
        return None
    session = AuthStore(store).session(value.split(" ", 1)[1].strip())
    if not session:
        return None
    repo = TenantStore(store)
    tid, uid = session["tenant_id"], session["user_id"]
    tenant, user = repo.tenant(tid), repo.get(tid, "users", uid)
    if not tenant or tenant.get("status") != "active":
        return None
    if not user or user.get("status", "active") != "active":
        return None
    selected_role = repo.get(tid, "roles", session.get("role_id")) if session.get("role_id") else None
    programs = set(selected_role.get("programs", [])) if selected_role else set()
    return {"kind": "admin" if AccessStore(store).is_admin(tid, uid) else "member",
            "tenant_id": tid, "user_id": uid, "role_ids": set(user.get("role_ids", [])),
            "programs": programs}


def decide(store, method, path, headers):
    """Return (status, principal). Status 200 means continue."""
    if (method, path) in PUBLIC:
        return 200, None
    match = TENANT.match(path)
    tid, rest = (match.group(1), match.group(2) or "") if match else (None, "")

    # Query execution always needs a signed-in user of this tenant.
    if match and method == "POST" and SESSION_PATH.match(rest):
        who = session_principal(store, headers)
        if not who:
            return 401, None
        return (200, who) if who["tenant_id"] == tid else (403, who)

    if has_platform_key(headers):
        return 200, {"kind": "platform"}
    who = session_principal(store, headers)
    if not who:
        return 401, None
    if method == "GET" and path == "/v2/tenants":
        return 200, who
    program_routes = {
        "/admin/guardrails": "limits",
        "/admin/model": "model",
        "/admin/config": "model",
    }
    if path in program_routes and program_routes[path] in who.get("programs", set()):
        return 200, who
    if not match or who["tenant_id"] != tid or rest.startswith("/admins"):
        return 403, who
    if method == "GET" and MEMBER_READ.match(rest):
        return 200, who
    return (200, who) if who["kind"] == "admin" else (403, who)


class AccessGuard:
    def __init__(self, app, get_store):
        self.app, self.get_store = app, get_store

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return  # No websocket routes exist; refuse anything else.
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        status, who = await run_in_threadpool(
            decide, self.get_store(), scope["method"], scope["path"], headers)
        if status != 200:
            log.warning("denied status=%s method=%s path=%r tenant=%s user=%s at=%s", status,
                        scope["method"], scope["path"], (who or {}).get("tenant_id"),
                        (who or {}).get("user_id"), datetime.now(timezone.utc).isoformat())
            detail = "Authentication required." if status == 401 else "You do not have access to this resource."
            return await JSONResponse({"detail": detail}, status)(scope, receive, send)
        token = principal.set(who)
        try:
            await self.app(scope, receive, send)
        finally:
            principal.reset(token)


def _kind():
    return (principal.get() or {}).get("kind")


def admin_only(items):
    return items if _kind() in ("platform", "admin") else []


def visible_tenants(tenants):
    who, kind = principal.get(), _kind()
    if kind == "platform":
        return tenants
    if not who:
        return []
    own = [t for t in tenants if t["id"] == who["tenant_id"]]
    if kind == "admin":
        return own
    keys = ("id", "name", "status", "active_connection_id")
    return [{k: t.get(k) for k in keys} for t in own]


def visible_roles(roles):
    if _kind() in ("platform", "admin"):
        return roles
    allowed = (principal.get() or {}).get("role_ids", set())
    return [r for r in roles if r["id"] in allowed]


def visible_queries(queries):
    if _kind() in ("platform", "admin"):
        return queries
    allowed = (principal.get() or {}).get("role_ids", set())
    return [q for q in queries if q.get("role_id") in allowed]


def is_state_database(path, state_path):
    for suffix in ("", "-wal", "-shm", "-journal"):
        protected = str(state_path) + suffix
        try:
            if os.path.samefile(path, protected):
                return True
        except OSError:
            pass
        if Path(path).resolve() == Path(protected).resolve():
            return True
    return False


def require_sqlite_allowed(path, state_path):
    if _kind() != "platform":
        raise HTTPException(403, "Only the platform administrator can configure SQLite connections.")
    if path and is_state_database(path, state_path):
        raise HTTPException(400, "The application state database cannot be used as a connection.")


def require_same_target(req, existing):
    """A stored password is only reused for the server it was saved for."""
    old = make_url(existing["url"])
    default = {"postgresql": 5432, "mysql": 3306, "oracle": 1521}[req.driver]
    before = (old.get_backend_name(), (old.host or "").lower(), old.port or default, old.username)
    after = (req.driver, req.host.lower(), req.port or default, req.username)
    if before != after:
        raise HTTPException(400, "Enter the password again when the server, port, type or username changes.")


def make_admin_router(get_store):
    router = APIRouter(prefix="/v2/tenants/{tid}/admins")

    @router.put("/{uid}")
    def grant(tid: str, uid: str):
        AccessStore(get_store()).grant(tid, uid)
        return {"admin": True}

    @router.delete("/{uid}")
    def revoke(tid: str, uid: str):
        AccessStore(get_store()).revoke(tid, uid)
        return {"admin": False}

    return router
