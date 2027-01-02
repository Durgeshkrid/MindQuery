"""A signed-in user's own domains and roles. Nothing about other users."""
from fastapi import APIRouter, HTTPException

from access.domains import db, rows
from access.guard import principal
from tenant_store import TenantStore


def make_router(get_store):
    router = APIRouter(prefix="/v2/tenants/{tid}", tags=["access-control"])

    @router.get("/my-access")
    def my_access(tid: str):
        who = principal.get() or {}
        if who.get("tenant_id") != tid or not who.get("user_id"):
            raise HTTPException(403, "Sign in as a user of this tenant to see your access.")
        store = get_store()
        repo = TenantStore(store)
        names = {r["id"]: r["name"] for r in repo.all(tid, "roles")}
        with db(store) as c:
            found = rows(c.execute("""SELECT d.code,d.name,d.status,r.role_id FROM ac_user_domains u
                JOIN ac_domains d ON d.tenant_id=u.tenant_id AND d.id=u.domain_id
                LEFT JOIN ac_user_roles r ON r.tenant_id=u.tenant_id AND r.domain_id=u.domain_id AND r.user_id=u.user_id
                WHERE u.tenant_id=? AND u.user_id=? ORDER BY d.name""", (tid, who["user_id"])))
        domains = {}
        for row in found:
            entry = domains.setdefault(row["code"], {"code": row["code"], "name": row["name"],
                                                     "status": row["status"], "roles": []})
            if row["role_id"] in names:
                entry["roles"].append(names[row["role_id"]])
        return {"tenant": repo.tenant(tid)["name"], "domains": list(domains.values())}

    return router
