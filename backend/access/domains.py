"""Phase 3: domains, assignments and permission records.

These records are NOT yet used to authorize queries. Enforcement is Phase 4.
Rows with source='legacy' mirror the existing role and user screens.
"""
import json
import logging
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Literal
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from access.guard import principal
from tenant_store import TenantStore

log = logging.getLogger("querymind.access")
GENERAL = "GENERAL"

SCHEMA = """
CREATE TABLE IF NOT EXISTS ac_tenant_codes (tenant_id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS ac_domains (
  tenant_id TEXT NOT NULL, id TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '', status TEXT NOT NULL CHECK (status IN ('active','inactive')),
  connection_id TEXT, ai_instructions TEXT NOT NULL DEFAULT '', config TEXT NOT NULL DEFAULT '{}',
  PRIMARY KEY (tenant_id, id), UNIQUE (tenant_id, code));
CREATE TABLE IF NOT EXISTS ac_domain_objects (
  tenant_id TEXT NOT NULL, domain_id TEXT NOT NULL, object_id TEXT NOT NULL, source TEXT NOT NULL,
  PRIMARY KEY (tenant_id, domain_id, object_id),
  FOREIGN KEY (tenant_id, domain_id) REFERENCES ac_domains (tenant_id, id));
CREATE TABLE IF NOT EXISTS ac_user_domains (
  tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, domain_id TEXT NOT NULL, source TEXT NOT NULL,
  PRIMARY KEY (tenant_id, user_id, domain_id),
  FOREIGN KEY (tenant_id, domain_id) REFERENCES ac_domains (tenant_id, id));
CREATE TABLE IF NOT EXISTS ac_user_roles (
  tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, domain_id TEXT NOT NULL, role_id TEXT NOT NULL,
  source TEXT NOT NULL,
  PRIMARY KEY (tenant_id, user_id, domain_id, role_id),
  FOREIGN KEY (tenant_id, user_id, domain_id)
    REFERENCES ac_user_domains (tenant_id, user_id, domain_id));
CREATE TABLE IF NOT EXISTS ac_permissions (
  tenant_id TEXT NOT NULL, id TEXT NOT NULL, role_id TEXT NOT NULL, domain_id TEXT NOT NULL,
  resource_type TEXT NOT NULL, resource_id TEXT NOT NULL, action TEXT NOT NULL,
  effect TEXT NOT NULL CHECK (effect IN ('allow','deny')),
  columns_json TEXT, row_filter_json TEXT, source TEXT NOT NULL,
  PRIMARY KEY (tenant_id, id),
  FOREIGN KEY (tenant_id, domain_id) REFERENCES ac_domains (tenant_id, id));
CREATE TABLE IF NOT EXISTS ac_audit (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT, session_id TEXT,
  request_ref TEXT NOT NULL, domain_id TEXT, resource TEXT, role_ids_json TEXT,
  classification_json TEXT, decision TEXT NOT NULL, reason_code TEXT, connection_id TEXT,
  execution_status TEXT, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_ac_audit_tenant_time ON ac_audit (tenant_id, created_at);
"""


@contextmanager
def db(store):
    with store.connect() as c:
        c.execute("PRAGMA foreign_keys=ON")
        yield c


def rows(cursor):
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, r)) for r in cursor.fetchall()]


def stable_id(*parts):
    return str(uuid5(NAMESPACE_URL, json.dumps(parts)))


def sync_tenant(store, tid):
    """Rebuild legacy rows from role and user records, in one transaction."""
    repo = TenantStore(store)
    tenant = repo.tenant(tid)
    if not tenant:
        return
    roles = {r["id"]: r for r in repo.all(tid, "roles")}
    users = {u["id"]: u for u in repo.all(tid, "users")}
    objects = {o["id"]: o for o in repo.all(tid, "objects")}
    with_queries = {q.get("role_id") for q in repo.all(tid, "queries")}
    active = tenant.get("active_connection_id")
    with db(store) as c:
        did = stable_id("domain", tid, GENERAL)
        c.execute("""INSERT OR IGNORE INTO ac_domains (tenant_id,id,code,name,description,status)
                     VALUES (?,?,?,?,?,'active')""",
                  (tid, did, GENERAL, "General", "Migrated access from before domains"))
        c.execute("UPDATE ac_domains SET connection_id=? WHERE tenant_id=? AND id=?", (active, tid, did))

        c.execute("DELETE FROM ac_permissions WHERE tenant_id=? AND source='legacy'", (tid,))
        c.execute("DELETE FROM ac_domain_objects WHERE tenant_id=? AND source='legacy'", (tid,))
        c.execute("DELETE FROM ac_user_roles WHERE tenant_id=? AND source='legacy'", (tid,))

        # Drop records that point at deleted users, roles or objects.
        for table, column, known in (("ac_user_roles", "user_id", users), ("ac_user_roles", "role_id", roles),
                                     ("ac_permissions", "role_id", roles),
                                     ("ac_domain_objects", "object_id", objects)):
            for (value,) in c.execute(f"SELECT DISTINCT {column} FROM {table} WHERE tenant_id=?", (tid,)).fetchall():
                if value not in known:
                    c.execute(f"DELETE FROM {table} WHERE tenant_id=? AND {column}=?", (tid, value))
        for uid, domain_id, source in c.execute(
                "SELECT user_id,domain_id,source FROM ac_user_domains WHERE tenant_id=?", (tid,)).fetchall():
            used = c.execute("SELECT 1 FROM ac_user_roles WHERE tenant_id=? AND user_id=? AND domain_id=?",
                             (tid, uid, domain_id)).fetchone()
            if uid not in users or (source == "legacy" and not used):
                c.execute("DELETE FROM ac_user_domains WHERE tenant_id=? AND user_id=? AND domain_id=?",
                          (tid, uid, domain_id))

        for oid, obj in objects.items():
            if obj.get("connection_id") == active:
                c.execute("INSERT OR IGNORE INTO ac_domain_objects VALUES (?,?,?,'legacy')", (tid, did, oid))
        for uid, user in users.items():
            held = [r for r in user.get("role_ids", []) if r in roles]
            if held:
                c.execute("INSERT OR IGNORE INTO ac_user_domains VALUES (?,?,?,'legacy')", (tid, uid, did))
            for rid in held:
                c.execute("INSERT OR IGNORE INTO ac_user_roles VALUES (?,?,?,?,'legacy')", (tid, uid, did, rid))

        def allow(rid, kind, resource, action, columns=None):
            c.execute("""INSERT OR REPLACE INTO ac_permissions VALUES (?,?,?,?,?,?,?,'allow',?,NULL,'legacy')""",
                      (tid, stable_id("perm", tid, rid, kind, resource, action), rid, did, kind, resource,
                       action, None if columns is None else json.dumps(sorted(columns))))

        for rid, role in roles.items():
            programs = set(role.get("programs") or [])
            if not programs and (rid in with_queries or role.get("objects")):
                programs = {"chat"}
            for program in programs:
                allow(rid, "program", program, "view")
            for oid, columns in (role.get("objects") or {}).items():
                if oid in objects:
                    allow(rid, "object", oid, "execute_query", columns)


def initialize(store):
    with db(store) as c:
        for statement in SCHEMA.split(";"):
            if statement.strip():
                c.execute(statement)
    for tenant in TenantStore(store).tenants():
        sync_tenant(store, tenant["id"])


class SyncMiddleware:
    """Keep legacy rows current after a successful change under a tenant."""
    PATH = re.compile(r"^/v2/tenants/([^/]+)(?:/(roles|users|objects|queries|active-connection)(?:/.*)?)?$")

    def __init__(self, app, get_store):
        self.app, self.get_store = app, get_store

    async def __call__(self, scope, receive, send):
        match = None
        if scope["type"] == "http" and scope["method"] in ("POST", "PUT", "DELETE"):
            match = self.PATH.match(scope["path"])
        if not match:
            return await self.app(scope, receive, send)
        status = 500
        held = []

        async def capture(message):
            held.append(message)

        await self.app(scope, receive, capture)
        status = next((m["status"] for m in held if m["type"] == "http.response.start"), status)
        if status < 300:
            try:
                await run_in_threadpool(sync_tenant, self.get_store(), match.group(1))
            except Exception:
                log.exception("Permission sync failed for tenant %s", match.group(1))
        # Sync first, so the next request sees up-to-date records.
        for message in held:
            await send(message)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class DomainInput(Strict):
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,39}$")
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    status: Literal["active", "inactive"] = "active"
    connection_id: str | None = None
    ai_instructions: str = Field(default="", max_length=4000)
    config: dict = Field(default_factory=dict)  # query, access-policy and RAG settings


class ObjectList(Strict):
    object_ids: list[str]


class Assignment(Strict):
    role_ids: list[str]


class RowFilter(Strict):
    column: str
    operator: Literal["eq", "ne", "gt", "gte", "lt", "lte", "in", "is_null"]
    value: str | int | float | bool | list[str | int | float] | None = None


class PermissionInput(Strict):
    domain_id: str
    resource_type: Literal["program", "object", "query", "document"]
    resource_id: str = Field(min_length=1, max_length=200)
    action: Literal["view", "read", "create", "update", "delete", "approve", "export",
                    "execute_query", "view_reports", "access_documents", "access_ai_assistant"]
    effect: Literal["allow", "deny"]
    columns: list[str] | None = None
    row_filters: list[RowFilter] | None = None


class CodeInput(Strict):
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,39}$")


def make_router(get_store):
    router = APIRouter(prefix="/v2/tenants/{tid}", tags=["access-control"])

    def repo():
        return TenantStore(get_store())

    def need(tid, kind, key, label):
        """A record must exist inside this tenant."""
        record = repo().get(tid, kind, key)
        if not record:
            raise HTTPException(404, f"{label} not found in this tenant.")
        return record

    def need_tenant(tid):
        if not repo().tenant(tid):
            raise HTTPException(404, "Tenant not found.")

    def need_domain(c, tid, did):
        found = rows(c.execute("SELECT * FROM ac_domains WHERE tenant_id=? AND id=?", (tid, did)))
        if not found:
            raise HTTPException(404, "Domain not found in this tenant.")
        return found[0]

    def audit(c, tid, resource, domain_id=None):
        who = principal.get() or {}
        c.execute("""INSERT INTO ac_audit (id,tenant_id,user_id,request_ref,domain_id,resource,decision,
                     reason_code,created_at) VALUES (?,?,?,?,?,?,'ADMIN_CHANGE',?,?)""",
                  (str(uuid4()), tid, who.get("user_id"), str(uuid4()), domain_id, resource,
                   who.get("kind"), datetime.now(timezone.utc).isoformat()))

    def public(domain):
        return {**domain, "config": json.loads(domain["config"])}

    @router.get("/domains")
    def list_domains(tid: str):
        need_tenant(tid)
        with db(get_store()) as c:
            return [public(d) for d in rows(c.execute(
                "SELECT * FROM ac_domains WHERE tenant_id=? ORDER BY name", (tid,)))]

    def save_domain(tid, did, req, creating):
        need_tenant(tid)
        if req.connection_id:
            need(tid, "connections", req.connection_id, "Connection")
        with db(get_store()) as c:
            if not creating:
                current = need_domain(c, tid, did)
                if current["code"] == GENERAL and (req.code != GENERAL or
                                                   req.connection_id != current["connection_id"]):
                    raise HTTPException(409, "The General domain keeps its code and follows the active connection.")
            clash = c.execute("SELECT 1 FROM ac_domains WHERE tenant_id=? AND code=? AND id<>?",
                              (tid, req.code, did)).fetchone()
            if clash:
                raise HTTPException(409, "This domain code is already used in this tenant.")
            values = (req.code, req.name, req.description, req.status, req.connection_id,
                      req.ai_instructions, json.dumps(req.config), tid, did)
            if creating:
                c.execute("""INSERT INTO ac_domains (code,name,description,status,connection_id,
                             ai_instructions,config,tenant_id,id) VALUES (?,?,?,?,?,?,?,?,?)""", values)
            else:
                c.execute("""UPDATE ac_domains SET code=?,name=?,description=?,status=?,connection_id=?,
                             ai_instructions=?,config=? WHERE tenant_id=? AND id=?""", values)
            audit(c, tid, "domain:" + req.code, did)
            return public(need_domain(c, tid, did))

    @router.post("/domains", status_code=201)
    def create_domain(tid: str, req: DomainInput):
        return save_domain(tid, str(uuid4()), req, True)

    @router.put("/domains/{did}")
    def update_domain(tid: str, did: str, req: DomainInput):
        return save_domain(tid, did, req, False)

    @router.get("/domains/{did}/objects")
    def domain_objects(tid: str, did: str):
        with db(get_store()) as c:
            need_domain(c, tid, did)
            return rows(c.execute("SELECT object_id,source FROM ac_domain_objects "
                                  "WHERE tenant_id=? AND domain_id=?", (tid, did)))

    @router.put("/domains/{did}/objects")
    def set_domain_objects(tid: str, did: str, req: ObjectList):
        with db(get_store()) as c:
            domain = need_domain(c, tid, did)
        if domain["code"] == GENERAL:
            raise HTTPException(409, "General domain objects are managed automatically.")
        for oid in req.object_ids:
            obj = need(tid, "objects", oid, "Object")
            if obj.get("connection_id") != domain["connection_id"]:
                raise HTTPException(400, "Each object must belong to the domain's connection.")
        with db(get_store()) as c:
            c.execute("DELETE FROM ac_domain_objects WHERE tenant_id=? AND domain_id=?", (tid, did))
            for oid in set(req.object_ids):
                c.execute("INSERT INTO ac_domain_objects VALUES (?,?,?,'manual')", (tid, did, oid))
            audit(c, tid, "domain-objects", did)
        return {"object_ids": sorted(set(req.object_ids))}

    @router.get("/users/{uid}/access")
    def user_access(tid: str, uid: str):
        need(tid, "users", uid, "User")
        with db(get_store()) as c:
            domains = rows(c.execute("""SELECT d.id,d.code,d.name,d.status,u.source FROM ac_user_domains u
                JOIN ac_domains d ON d.tenant_id=u.tenant_id AND d.id=u.domain_id
                WHERE u.tenant_id=? AND u.user_id=?""", (tid, uid)))
            for d in domains:
                d["roles"] = rows(c.execute("SELECT role_id,source FROM ac_user_roles "
                                            "WHERE tenant_id=? AND user_id=? AND domain_id=?",
                                            (tid, uid, d["id"])))
        return domains

    @router.put("/users/{uid}/domains/{did}")
    def assign(tid: str, uid: str, did: str, req: Assignment):
        need(tid, "users", uid, "User")
        for rid in req.role_ids:
            need(tid, "roles", rid, "Role")
        with db(get_store()) as c:
            need_domain(c, tid, did)
            c.execute("INSERT OR IGNORE INTO ac_user_domains VALUES (?,?,?,'manual')", (tid, uid, did))
            c.execute("DELETE FROM ac_user_roles WHERE tenant_id=? AND user_id=? AND domain_id=? "
                      "AND source='manual'", (tid, uid, did))
            for rid in set(req.role_ids):
                c.execute("INSERT OR IGNORE INTO ac_user_roles VALUES (?,?,?,?,'manual')", (tid, uid, did, rid))
            audit(c, tid, "assignment:" + uid, did)
        return {"user_id": uid, "domain_id": did, "role_ids": sorted(set(req.role_ids))}

    @router.delete("/users/{uid}/domains/{did}")
    def unassign(tid: str, uid: str, did: str):
        with db(get_store()) as c:
            need_domain(c, tid, did)
            if c.execute("SELECT 1 FROM ac_user_roles WHERE tenant_id=? AND user_id=? AND domain_id=? "
                         "AND source='legacy'", (tid, uid, did)).fetchone():
                raise HTTPException(409, "This assignment comes from the User directory. Change it there.")
            for table in ("ac_user_roles", "ac_user_domains"):
                c.execute(f"DELETE FROM {table} WHERE tenant_id=? AND user_id=? AND domain_id=?", (tid, uid, did))
            audit(c, tid, "unassignment:" + uid, did)
        return {"deleted": True}

    @router.get("/roles/{rid}/permissions")
    def permissions(tid: str, rid: str):
        need(tid, "roles", rid, "Role")
        with db(get_store()) as c:
            found = rows(c.execute("SELECT * FROM ac_permissions WHERE tenant_id=? AND role_id=?", (tid, rid)))
        for p in found:
            p["columns"] = json.loads(p.pop("columns_json") or "null")
            p["row_filters"] = json.loads(p.pop("row_filter_json") or "null")
        return found

    @router.post("/roles/{rid}/permissions", status_code=201)
    def add_permission(tid: str, rid: str, req: PermissionInput):
        need(tid, "roles", rid, "Role")
        if req.resource_type == "object":
            obj = need(tid, "objects", req.resource_id, "Object")
            known = {col["name"] for col in obj["columns"]}
            used = set(req.columns or []) | {f.column for f in req.row_filters or []}
            if not used <= known:
                raise HTTPException(400, "Unknown column: " + ", ".join(sorted(used - known)))
            if req.columns == []:
                raise HTTPException(400, "Omit columns to mean all columns; an empty list is ambiguous.")
        elif req.columns is not None or req.row_filters is not None:
            raise HTTPException(400, "Column and row rules apply to objects only.")
        pid = str(uuid4())
        with db(get_store()) as c:
            need_domain(c, tid, req.domain_id)
            c.execute("INSERT INTO ac_permissions VALUES (?,?,?,?,?,?,?,?,?,?,'manual')",
                      (tid, pid, rid, req.domain_id, req.resource_type, req.resource_id, req.action, req.effect,
                       None if req.columns is None else json.dumps(req.columns),
                       None if req.row_filters is None else json.dumps([f.model_dump() for f in req.row_filters])))
            audit(c, tid, "permission:" + pid, req.domain_id)
        return {"id": pid}

    @router.delete("/roles/{rid}/permissions/{pid}")
    def delete_permission(tid: str, rid: str, pid: str):
        with db(get_store()) as c:
            found = c.execute("SELECT source,domain_id FROM ac_permissions WHERE tenant_id=? AND role_id=? "
                              "AND id=?", (tid, rid, pid)).fetchone()
            if not found:
                raise HTTPException(404, "Permission not found.")
            if found[0] == "legacy":
                raise HTTPException(409, "This permission comes from Workspace roles. Change it there.")
            c.execute("DELETE FROM ac_permissions WHERE tenant_id=? AND id=?", (tid, pid))
            audit(c, tid, "permission-removed:" + pid, found[1])
        return {"deleted": True}

    @router.put("/code")
    def set_code(tid: str, req: CodeInput):
        need_tenant(tid)
        if (principal.get() or {}).get("kind") != "platform":
            raise HTTPException(403, "Only the platform administrator can set tenant codes.")
        with db(get_store()) as c:
            if c.execute("SELECT 1 FROM ac_tenant_codes WHERE code=? AND tenant_id<>?", (req.code, tid)).fetchone():
                raise HTTPException(409, "This tenant code is already in use.")
            c.execute("INSERT OR REPLACE INTO ac_tenant_codes VALUES (?,?)", (tid, req.code))
            audit(c, tid, "tenant-code:" + req.code)
        return {"code": req.code}

    @router.get("/audit")
    def read_audit(tid: str, limit: int = 100):
        need_tenant(tid)
        with db(get_store()) as c:
            return rows(c.execute("SELECT * FROM ac_audit WHERE tenant_id=? ORDER BY created_at DESC LIMIT ?",
                                  (tid, max(1, min(limit, 500)))))

    return router
