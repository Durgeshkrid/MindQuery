"""Table-level description and query instructions for a selected object."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from tenant_store import TenantStore


class TableNotes(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    description: str = Field(default="", max_length=1000)
    instructions: str = Field(default="", max_length=4000)


def make_router(get_store):
    router = APIRouter(prefix="/v2/tenants/{tid}", tags=["metadata"])

    @router.put("/objects/{oid}/notes")
    def save(tid: str, oid: str, req: TableNotes):
        repo = TenantStore(get_store())
        record = repo.get(tid, "objects", oid)
        if not record:
            raise HTTPException(404, "Object not found in this tenant.")
        return repo.put(tid, "objects", oid, {**record, **req.model_dump()})

    return router
