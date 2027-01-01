"""Keep an answer inside the selected role.

A question that uses another role's vocabulary is refused when that role reads
tables the selected role cannot. A role's vocabulary is its name, description
and table names, so admins tune it in the Workspace roles screen.
"""
from fastapi import HTTPException

from access import enforce
from dynamic_sql import words
from tenant_store import TenantStore

NOISE = {"account", "accounts", "role", "user", "team", "officer", "manager", "clerk", "staff", "module",
         "data", "detail", "finance", "id", "name", "and", "with", "or", "view", "viewer", "access"}


def _terms(*values):
    return words(" ".join(str(v or "") for v in values)) - NOISE


def check_role_topic(question):
    ctx = enforce.current()
    if not ctx:
        raise HTTPException(403, "This request is not authorized.")
    repo = TenantStore(ctx["store"])
    objects = {o["id"]: o for o in repo.all(ctx["tid"], "objects")}
    roles = repo.all(ctx["tid"], "roles")
    current = [r for r in roles if r["id"] in ctx["roles"]]
    readable = {oid for r in current for oid in r.get("objects", {})}
    mine = set()
    for role in current:
        mine |= _terms(role.get("name"), role.get("description"))
        for oid in role.get("objects", {}):
            obj = objects.get(oid, {})
            mine |= _terms(obj.get("name"), *[c.get("alias") or c["name"] for c in obj.get("columns", [])])
    asked = _terms(question)
    outside = []
    for role in roles:
        extra = set(role.get("objects", {})) - readable
        if role["id"] in ctx["roles"] or not extra:
            continue
        theirs = _terms(role.get("name"), role.get("description"),
                        *[objects.get(oid, {}).get("name") for oid in extra])
        if asked & (theirs - mine):
            outside.append(role["name"])
    if not outside:
        return
    enforce._audit(ctx, "DENY", "outside_role", "roles:" + ",".join(sorted(outside)))
    selected = ", ".join(sorted(r["name"] for r in current)) or "current"
    raise HTTPException(403, f"This question is outside your {selected} role. "
                             f"It relates to: {', '.join(sorted(outside))}.")
