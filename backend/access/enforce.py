"""Phase 4: authorization decisions for query execution.

Order: assignment, then explicit deny (from ANY assigned role), then explicit
allow, else deny. An allow grant is used as a unit: its columns with its rows.
"""
import json
from contextvars import ContextVar
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import and_, not_, or_, select

from access.domains import db, rows
from tenant_store import TenantStore

_context = ContextVar("querymind_access_context", default=None)
ALL_ROLES = "*"
QUERY_ACTIONS = ("execute_query",)


def active():
    return _context.get() is not None


def close():
    _context.set(None)


def _audit(ctx, decision, reason, resource):
    key = (decision, reason, resource)
    if key in ctx["logged"]:
        return
    ctx["logged"].add(key)
    with db(ctx["store"]) as c:
        c.execute("""INSERT INTO ac_audit (id,tenant_id,user_id,session_id,request_ref,resource,
                     role_ids_json,decision,reason_code,connection_id,created_at)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                  (str(uuid4()), ctx["tid"], ctx["uid"], ctx["session_id"], ctx["request_ref"], resource,
                   json.dumps(sorted(ctx["roles"])), decision, reason, ctx["connection_id"],
                   datetime.now(timezone.utc).isoformat()))


def _deny(ctx, reason, resource, message):
    _audit(ctx, "DENY", reason, resource)
    raise HTTPException(403, message)


def _assignments(store, tid, uid, held):
    """(domain, role) pairs. Legacy pairs must still be on the user record."""
    with db(store) as c:
        found = rows(c.execute("""SELECT r.domain_id,r.role_id,r.source,d.status,d.connection_id
            FROM ac_user_roles r JOIN ac_domains d ON d.tenant_id=r.tenant_id AND d.id=r.domain_id
            WHERE r.tenant_id=? AND r.user_id=?""", (tid, uid)))
    return [a for a in found if a["source"] != "legacy" or a["role_id"] in held]


def _permissions(store, tid, role_id, domain_id):
    with db(store) as c:
        return rows(c.execute("SELECT * FROM ac_permissions WHERE tenant_id=? AND role_id=? AND domain_id=?",
                              (tid, role_id, domain_id)))


def open_context(store, session, tid, role_id, path=""):
    """Build the security context from the session, then check program access."""
    close()
    repo = TenantStore(store)
    tenant, uid = repo.tenant(tid), session["user_id"]
    user = repo.get(tid, "users", uid)
    held = set((user or {}).get("role_ids", []))
    pairs = _assignments(store, tid, uid, held)
    usable = [p for p in pairs if p["status"] == "active" and (role_id == ALL_ROLES or p["role_id"] == role_id)]
    ctx = {"store": store, "tid": tid, "uid": uid, "session_id": session["id"], "role_id": role_id,
           "connection_id": tenant.get("active_connection_id"), "pairs": pairs, "usable": usable,
           "roles": {p["role_id"] for p in usable}, "request_ref": str(uuid4()), "logged": set()}
    needed = {"chat", "queries"} if path.endswith("/test") else {"chat"}
    allowed, denied = set(), set()
    for pair in {(p["domain_id"], p["role_id"]) for p in pairs}:
        mine = any((p["domain_id"], p["role_id"]) == pair for p in usable)
        for perm in _permissions(store, tid, pair[1], pair[0]):
            if perm["resource_type"] == "program" and perm["resource_id"] in needed:
                if perm["effect"] == "deny":
                    denied.add(perm["resource_id"])
                elif mine:
                    allowed.add(perm["resource_id"])
    if not (allowed - denied):
        _deny(ctx, "no_program_access", "program:chat", "Your roles do not allow queries.")
    _context.set(ctx)


def effective_role(tid, role_id, domain=None):
    """What the signed-in user may query, optionally through one domain only."""
    ctx = _context.get()
    if tid != ctx["tid"] or role_id != ctx["role_id"]:
        _deny(ctx, "role_mismatch", "role", "Select an authorized workspace role before querying.")
    repo = TenantStore(ctx["store"])
    connection_id = domain["connection_id"] if domain else ctx["connection_id"]
    objects = {o["id"]: o for o in repo.all(tid, "objects") if o["connection_id"] == connection_id}
    with db(ctx["store"]) as c:
        in_domain = {(r[0], r[1]) for r in c.execute(
            "SELECT domain_id,object_id FROM ac_domain_objects WHERE tenant_id=?", (tid,))}
    usable = {(p["domain_id"], p["role_id"]) for p in ctx["usable"]
              if p["connection_id"] == connection_id and (not domain or p["domain_id"] == domain["id"])}
    grants, banned_columns, banned_rows, banned = {}, {}, {}, set()
    for domain_id, rid in {(p["domain_id"], p["role_id"]) for p in ctx["pairs"]}:
        for perm in _permissions(ctx["store"], tid, rid, domain_id):
            oid = perm["resource_id"]
            if perm["resource_type"] != "object" or perm["action"] not in QUERY_ACTIONS or oid not in objects:
                continue
            columns = json.loads(perm["columns_json"] or "null")
            filters = json.loads(perm["row_filter_json"] or "null")
            if perm["effect"] == "deny":
                # Denies apply whichever role is selected.
                if columns is None and not filters:
                    banned.add(oid)
                if columns:
                    banned_columns.setdefault(oid, set()).update(columns)
                if filters:
                    banned_rows.setdefault(oid, []).append(filters)
            elif (domain_id, rid) in usable and (domain_id, oid) in in_domain:
                every = {c["name"] for c in objects[oid]["columns"] if c["included"]}
                grants.setdefault(oid, []).append((every if columns is None else every & set(columns), filters))
    result = {"id": role_id, "name": "effective", "objects": {}, "grants": {}, "banned_rows": banned_rows}
    for oid, found in grants.items():
        if oid in banned:
            continue
        found = [(cols - banned_columns.get(oid, set()), f) for cols, f in found]
        union = set().union(*(cols for cols, _ in found))
        if union:
            result["grants"][oid] = found
            result["objects"][oid] = sorted(union)
    return result


def current():
    return _context.get()


def used_columns(definition, found=None):
    """Every base object and column a builder plan touches, including CTEs."""
    found = {} if found is None else found

    def use(oid, column=None):
        if oid and not oid.startswith("cte:"):
            found.setdefault(oid, set())
            if column:
                found[oid].add(column)

    use(definition.get("root"))
    for f in definition.get("fields", []) + definition.get("filters", []):
        use(f["object_id"], f["column"])
    for j in definition.get("joins", []):
        use(j["left_object"], j["left_column"])
        use(j["right_object"], j["right_column"])
    for d in definition.get("derived", []):
        used_columns(d["plan"], found)
    return found


def _evaluate(role, definition):
    """Return (scoped role, None) or (None, reason)."""
    if definition.get("type") == "legacy_report":
        # Fixed reports build their own SQL, so row rules cannot be applied.
        if role["banned_rows"] or any(f for g in role["grants"].values() for _, f in g):
            return None, "row_rule_on_fixed_report"
        return {"objects": role["objects"], "row_rules": {}}, None
    scoped = {"objects": {}, "row_rules": {}}
    for oid, columns in used_columns(definition).items():
        fitting = [(cols, f) for cols, f in role["grants"].get(oid, []) if columns <= cols]
        if not fitting:
            return None, "object_or_column_not_permitted"
        any_of = None if any(not f for _, f in fitting) else [f for _, f in fitting]
        scoped["objects"][oid] = sorted(columns)
        none_of = role["banned_rows"].get(oid, [])
        if any_of or none_of:
            scoped["row_rules"][oid] = (any_of, none_of)
    return scoped, None


def permits(role, definition):
    return "grants" not in role or _evaluate(role, definition)[1] is None


def scope(role, definition):
    """Called by build_report. Stored role records (no grants) pass unchanged."""
    if "grants" not in role:
        return role
    ctx = _context.get()
    scoped, reason = _evaluate(role, definition)
    resource = "objects:" + ",".join(sorted(used_columns(definition)) or ["fixed-report"])
    if reason:
        _deny(ctx, reason, resource, "You do not have access to some of the data this question needs.")
    _audit(ctx, "ALLOW", "granted", resource)
    return scoped


def _condition(table, rule):
    column = table.c[rule["column"]]
    operator, value = rule["operator"], rule.get("value")
    if operator == "is_null":
        return column.is_(None)

    def cast(v):
        if v is None:
            raise ValueError("A row rule has no value.")
        try:
            kind = column.type.python_type
        except NotImplementedError:
            return v
        if kind in (date, datetime):
            return kind.fromisoformat(str(v))
        return kind(str(v)) if kind in (int, float, Decimal) else v

    if operator == "in":
        if not isinstance(value, list) or not value:
            raise ValueError("An 'in' row rule needs a list.")
        return column.in_([cast(v) for v in value])
    compare = {"eq": column.__eq__, "ne": column.__ne__, "gt": column.__gt__,
               "gte": column.__ge__, "lt": column.__lt__, "lte": column.__le__}
    return compare[operator](cast(value))


def secure(role, oid, table):
    """Wrap a table in a filtered subquery when row rules apply."""
    rules = role.get("row_rules", {}).get(oid)
    if not rules:
        return table
    any_of, none_of = rules
    try:
        where = []
        if any_of:
            where.append(or_(*[and_(*[_condition(table, r) for r in group]) for group in any_of]))
        where += [not_(and_(*[_condition(table, r) for r in group])) for group in none_of]
    except (KeyError, ValueError, ArithmeticError):
        raise HTTPException(403, "A row rule for this data is invalid. Contact your administrator.")
    return select(table).where(*where).subquery()
