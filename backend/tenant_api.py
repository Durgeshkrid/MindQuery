"""Tenant-scoped management and analytics endpoints."""
from datetime import datetime, timezone
from time import perf_counter
from typing import Literal
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, inspect, text
from starlette.concurrency import run_in_threadpool
from tenant_store import TenantStore, new_id, object_id
from auth_service import AuthStore
from access import guard
from access import enforce
from access import orchestrate
from access import role_scope
from tenant_reports import execute, build_report
from pipeline import similarity, select_with_model, period
from dynamic_sql import Plan, Answer, schema_context, generate_remote, local_plan

class TenantInput(BaseModel):
    name: str=Field(min_length=1,max_length=120)
    description: str=""
    status: Literal["active","inactive"]="active"
    session_timeout_minutes: int=Field(default=480,ge=1,le=43200)
    idle_timeout_minutes: int=Field(default=30,ge=1,le=43200)
    max_concurrent_sessions: int=Field(default=5,ge=1,le=100)
    remember_me_enabled: bool=False
    session_enabled: bool=True
    model_config={"str_strip_whitespace":True}

class ConnectionInput(BaseModel):
    name: str=Field(min_length=1,max_length=120)
    driver: Literal["oracle","postgresql","mysql","sqlite"]
    host: str="localhost"
    port: int|None=Field(default=None,ge=1,le=65535)
    database: str=""
    username: str=""
    password: str|None=None

class ColumnMeta(BaseModel):
    name: str
    alias: str=""
    notes: str=""
    included: bool=True
    data_type: str=""

class ObjectInput(BaseModel):
    connection_id: str
    schema_name: str|None=None
    name: str
    kind: Literal["table","view"]
    columns: list[ColumnMeta]|None=None

class RoleInput(BaseModel):
    name: str=Field(min_length=1,max_length=120)
    description: str=""
    objects: dict[str,list[str]]=Field(default_factory=dict)
    programs: list[Literal["chat","tenants","directory","connections","explorer","columns","roles","queries","logs","limits","model"]]=Field(default_factory=list)

class QueryInput(BaseModel):
    name: str=Field(min_length=1,max_length=120)
    question: str=Field(min_length=2,max_length=1000)
    description: str=""
    role_id: str
    connection_id: str
    definition: dict

class ChatInput(BaseModel):
    role_id: str
    question: str=Field(min_length=2,max_length=1000)
    query_id: str|None=None
    previous_question: str|None=Field(default=None,max_length=1000)
    previous_plan: dict|None=None

class DynamicSettings(BaseModel):
    enabled: bool=True
    max_retries: int=Field(default=1,ge=0,le=2)
    timeout_seconds: int=Field(default=30,ge=1,le=300)
    example_count: int=Field(default=3,ge=0,le=10)
    explain: bool=True

def make_router(get_store,make_connection_url):
    router=APIRouter(prefix="/v2")
    def repo(): return TenantStore(get_store())
    def tenant(tid):
        t=repo().tenant(tid)
        if not t: raise HTTPException(404,"Tenant not found.")
        return t
    def record(tid,kind,key):
        tenant(tid)
        if kind=="roles" and enforce.active(): return enforce.effective_role(tid,key)
        r=repo().get(tid,kind,key)
        if not r: raise HTTPException(404,f"{kind.title()} record not found.")
        return r

    def require_workspace_session(request: Request, tid: str, role_id: str):
        authorization = request.headers.get("authorization", "")
        if not authorization.lower().startswith("bearer "):
            raise HTTPException(401, "Workspace sign-in is required.")
        session = AuthStore(get_store()).session(authorization.split(" ", 1)[1].strip(), meaningful_activity=True)
        if not session or session["tenant_id"] != tid:
            raise HTTPException(401, "Your session has expired. Please log in again.")
        if not session.get("role_id") or role_id not in ("*",session["role_id"]):
            raise HTTPException(403, "Select an authorized workspace role before querying.")
        user = repo().get(tid, "users", session["user_id"])
        if not user or user.get("status", "active") != "active" or (role_id!="*" and role_id not in user.get("role_ids", [])):
            raise HTTPException(403, "Your user account or workspace role is no longer active.")
        enforce.open_context(get_store(),session,tid,role_id,request.url.path)
        return session
    def public_connection(c):
        from sqlalchemy.engine import make_url
        u=make_url(c["url"])
        return {"id":c["id"],"name":c["name"],"driver":u.get_backend_name(),"host":u.host or "localhost",
            "port":u.port,"database":u.query.get("service_name") or u.database or "","username":u.username or ""}
    def url_for(req,existing=None):
        return make_connection_url(req,existing)
    def check_url(url):
        engine=create_engine(url,pool_pre_ping=True)
        try:
            with engine.connect() as c:
                c.execute(text("SELECT 1 FROM DUAL" if engine.dialect.name=="oracle" else "SELECT 1"))
            return engine.dialect.name
        finally:
            engine.dispose()
    def discover(c,schema=None):
        engine=create_engine(c["url"],pool_pre_ping=True)
        try:
            ins=inspect(engine)
            try: schemas=ins.get_schema_names()
            except Exception: schemas=[]
            result=[{"id":object_id(c["id"],schema,name,kind),"connection_id":c["id"],
                     "schema_name":schema,"name":name,"kind":kind}
                    for kind,names in [("table",ins.get_table_names(schema=schema)),
                                       ("view",ins.get_view_names(schema=schema))]
                    for name in names]
            return {"schemas":schemas,"objects":result}
        finally:
            engine.dispose()

    def object_details(c,schema,name,kind):
        engine=create_engine(c["url"],pool_pre_ping=True)
        try:
            ins=inspect(engine)
            names=ins.get_table_names(schema=schema) if kind=="table" else ins.get_view_names(schema=schema)
            if name not in names: raise ValueError("Object not found")
            cols=ins.get_columns(name,schema=schema)
            fks=[]
            if kind=="table":
                try: fks=ins.get_foreign_keys(name,schema=schema)
                except Exception: pass
            return {"id":object_id(c["id"],schema,name,kind),"connection_id":c["id"],
                "schema_name":schema,"name":name,"kind":kind,
                "columns":[{"name":col["name"],"type":str(col["type"])} for col in cols],
                "foreign_keys":[{"columns":list(fk.get("constrained_columns") or []),
                    "table":fk.get("referred_table"),"target_columns":list(fk.get("referred_columns") or [])}
                    for fk in fks]}
        finally:
            engine.dispose()

    @router.get("/status")
    def status():
        return {"api_version":2,"tenant_management":True}

    @router.get("/dynamic-settings")
    def dynamic_settings():
        return get_store().get("settings","dynamic") or DynamicSettings().model_dump()
    @router.put("/dynamic-settings")
    def update_dynamic_settings(req:DynamicSettings):
        return get_store().put("settings","dynamic",req.model_dump())

    @router.get("/tenants")
    def list_tenants(): return guard.visible_tenants(repo().tenants())
    @router.post("/tenants",status_code=201)
    def create_tenant(req:TenantInput):
        data=req.model_dump()
        cfg={k:data.pop(k) for k in ("session_timeout_minutes","idle_timeout_minutes","max_concurrent_sessions","remember_me_enabled","session_enabled")}
        return repo().put_tenant(new_id(),{**data,"session_config":cfg,"active_connection_id":None})
    @router.put("/tenants/{tid}")
    def update_tenant(tid:str,req:TenantInput):
        t=tenant(tid)
        data=req.model_dump()
        cfg={k:data.pop(k) for k in ("session_timeout_minutes","idle_timeout_minutes","max_concurrent_sessions","remember_me_enabled","session_enabled")}
        return repo().put_tenant(tid,{**data,"session_config":cfg,"active_connection_id":t["active_connection_id"]})
    @router.put("/tenants/{tid}/active-connection")
    def activate(tid:str,req:dict):
        t=tenant(tid)
        cid=req.get("connection_id")
        record(tid,"connections",cid or "")
        return repo().put_tenant(tid,{k:v for k,v in {**t,"active_connection_id":cid}.items() if k!="id"})

    @router.get("/tenants/{tid}/connections")
    def connections(tid:str):
        tenant(tid)
        return guard.admin_only([public_connection(c) for c in repo().all(tid,"connections")])
    @router.post("/tenants/{tid}/connections/test")
    def test_connection(tid:str,req:ConnectionInput,connection_id:str|None=None):
        tenant(tid)
        existing=record(tid,"connections",connection_id) if connection_id else None
        start=perf_counter()
        try:
            dialect=check_url(url_for(req,existing))
            return {"connected":True,"dialect":dialect,"latency_ms":round((perf_counter()-start)*1000,2)}
        except HTTPException: raise
        except Exception:
            raise HTTPException(400,"Database connection failed. Check the connection details.")
    @router.post("/tenants/{tid}/connections",status_code=201)
    def create_connection(tid:str,req:ConnectionInput):
        tenant(tid)
        try: url=url_for(req)
        except HTTPException: raise
        return public_connection(repo().put(tid,"connections",new_id(),
            {"name":req.name,"url":url.render_as_string(hide_password=False)}))
    @router.put("/tenants/{tid}/connections/{cid}")
    def update_connection(tid:str,cid:str,req:ConnectionInput):
        old=record(tid,"connections",cid)
        url=url_for(req,old)
        saved=repo().put(tid,"connections",cid,{**old,"name":req.name,"url":url.render_as_string(hide_password=False)})
        return public_connection(saved)
    @router.get("/tenants/{tid}/connections/{cid}/discover")
    def discover_objects(tid:str,cid:str,schema_name:str|None=None):
        c=record(tid,"connections",cid)
        try: return discover(c,schema_name or None)
        except Exception: raise HTTPException(400,"Database discovery failed. Check the connection and schema.")
    @router.get("/tenants/{tid}/connections/{cid}/object-details")
    def get_object_details(tid:str,cid:str,name:str,kind:Literal["table","view"],schema_name:str|None=None):
        c=record(tid,"connections",cid)
        try: return object_details(c,schema_name or None,name,kind)
        except Exception: raise HTTPException(400,"Could not inspect this object. Check its name and schema.")
    @router.get("/tenants/{tid}/objects")
    def list_objects(tid:str,connection_id:str|None=None):
        tenant(tid)
        return guard.admin_only([o for o in repo().all(tid,"objects") if not connection_id or o["connection_id"]==connection_id])
    @router.put("/tenants/{tid}/objects")
    def save_object(tid:str,req:ObjectInput):
        c=record(tid,"connections",req.connection_id)
        try:
            found=object_details(c,req.schema_name,req.name,req.kind)
        except Exception: raise HTTPException(400,"Database object could not be found.")
        old=repo().get(tid,"objects",found["id"])
        cols=req.columns or ([ColumnMeta(**col).model_dump() for col in old["columns"]] if old else
            [ColumnMeta(name=col["name"],alias=col["name"],data_type=col["type"]).model_dump() for col in found["columns"]])
        if not {c["name"] for c in cols} <= {c["name"] for c in found["columns"]}:
            raise HTTPException(400,"Unknown column.")
        return repo().put(tid,"objects",found["id"],{**found,**{k:(old or {}).get(k,"") for k in ("description","instructions")},"schema":req.schema_name,"columns":cols})
    @router.put("/tenants/{tid}/objects/{oid}/columns")
    def update_columns(tid:str,oid:str,cols:list[ColumnMeta]):
        obj=record(tid,"objects",oid)
        if {c.name for c in cols}!={c["name"] for c in obj["columns"]}:
            raise HTTPException(400,"Provide metadata for all columns of this object.")
        return repo().put(tid,"objects",oid,{**obj,"columns":[c.model_dump() for c in cols]})
    @router.post("/tenants/{tid}/objects/{oid}/refresh")
    def refresh_object(tid:str,oid:str):
        obj=record(tid,"objects",oid)
        c=record(tid,"connections",obj["connection_id"])
        try:
            found=object_details(c,obj.get("schema"),obj["name"],obj["kind"])
        except Exception: raise HTTPException(400,"The database object could not be refreshed.")
        previous={c["name"]:c for c in obj["columns"]}
        cols=[{**previous.get(col["name"],{"name":col["name"],"alias":col["name"],"notes":"","included":False}),
               "data_type":col["type"]} for col in found["columns"]]
        return repo().put(tid,"objects",oid,{**obj,"columns":cols,"foreign_keys":found["foreign_keys"]})
    @router.delete("/tenants/{tid}/objects/{oid}")
    def remove_object(tid:str,oid:str):
        record(tid,"objects",oid)
        repo().delete(tid,"objects",oid)
        return {"deleted":True}

    @router.get("/tenants/{tid}/roles")
    def roles(tid:str):
        tenant(tid)
        return guard.visible_roles(repo().all(tid,"roles"))
    def save_role(tid,rid,req):
        tenant(tid)
        for oid,cols in req.objects.items():
            obj=record(tid,"objects",oid)
            if not set(cols)<={c["name"] for c in obj["columns"] if c["included"]}:
                raise HTTPException(400,"Choose enabled columns from the object explorer.")
        return repo().put(tid,"roles",rid,req.model_dump())
    @router.post("/tenants/{tid}/roles",status_code=201)
    def create_role(tid:str,req:RoleInput): return save_role(tid,new_id(),req)
    @router.put("/tenants/{tid}/roles/{rid}")
    def update_role(tid:str,rid:str,req:RoleInput):
        record(tid,"roles",rid)
        return save_role(tid,rid,req)


    # Tenant-scoped user directory used by passwordless workspace authentication.
    @router.get("/tenants/{tid}/users")
    def list_users(tid: str):
        tenant(tid)
        result = []
        for user in repo().all(tid, "users"):
            role_ids = user.get("role_ids", [])
            roles = [repo().get(tid, "roles", rid) for rid in role_ids]
            result.append({**user, "roles": [{"id": r["id"], "name": r["name"]} for r in roles if r]})
        return result

    @router.post("/tenants/{tid}/users", status_code=201)
    def create_user(tid: str, req: dict):
        tenant(tid)
        from auth_service import normalize_email, normalize_mobile
        name = str(req.get("name", "")).strip()
        if not name or len(name) > 160:
            raise HTTPException(422, "Enter a valid user name.")
        email = normalize_email(str(req.get("email", "")))
        mobile = normalize_mobile(str(req.get("mobile", "")))
        status = str(req.get("status", "active")).lower()
        if status not in {"active", "inactive", "blocked"}:
            raise HTTPException(422, "Invalid user status.")
        role_ids = req.get("role_ids", [])
        if not isinstance(role_ids, list) or any(not repo().get(tid, "roles", rid) for rid in role_ids):
            raise HTTPException(422, "One or more selected roles are not available for this tenant.")
        if any(u.get("email", "").lower() == email for u in repo().all(tid, "users")):
            raise HTTPException(409, "A user with this email already exists in this tenant.")
        if any(u.get("mobile") == mobile for u in repo().all(tid, "users")):
            raise HTTPException(409, "A user with this mobile number already exists in this tenant.")
        uid = new_id()
        return repo().put(tid, "users", uid, {"name": name, "email": email, "mobile": mobile,
            "status": status, "role_ids": role_ids})

    @router.put("/tenants/{tid}/users/{uid}")
    def update_user(tid: str, uid: str, req: dict):
        existing = record(tid, "users", uid)
        from auth_service import normalize_email, normalize_mobile
        name = str(req.get("name", "")).strip()
        if not name or len(name) > 160:
            raise HTTPException(422, "Enter a valid user name.")
        email = normalize_email(str(req.get("email", "")))
        mobile = normalize_mobile(str(req.get("mobile", "")))
        status = str(req.get("status", "active")).lower()
        if status not in {"active", "inactive", "blocked"}:
            raise HTTPException(422, "Invalid user status.")
        role_ids = req.get("role_ids", [])
        if not isinstance(role_ids, list) or any(not repo().get(tid, "roles", rid) for rid in role_ids):
            raise HTTPException(422, "One or more selected roles are not available for this tenant.")
        if any(u["id"] != uid and u.get("email", "").lower() == email for u in repo().all(tid, "users")):
            raise HTTPException(409, "A user with this email already exists in this tenant.")
        if any(u["id"] != uid and u.get("mobile") == mobile for u in repo().all(tid, "users")):
            raise HTTPException(409, "A user with this mobile number already exists in this tenant.")
        return repo().put(tid, "users", uid, {**existing, "name": name, "email": email,
            "mobile": mobile, "status": status, "role_ids": role_ids})

    @router.delete("/tenants/{tid}/users/{uid}")
    def delete_user(tid: str, uid: str):
        record(tid, "users", uid)
        repo().delete(tid, "users", uid)
        return {"deleted": True}

    @router.get("/tenants/{tid}/queries")
    def queries(tid:str,role_id:str|None=None):
        tenant(tid)
        return guard.visible_queries([q for q in repo().all(tid,"queries") if not role_id or q["role_id"]==role_id])
    def save_query(tid,qid,req):
        role=record(tid,"roles",req.role_id)
        connection=record(tid,"connections",req.connection_id)
        engine=None
        try:
            engine=create_engine(connection["url"],pool_pre_ping=True)
            stmt=build_report(repo(),tid,connection,role,req.model_dump(),engine,req.question)
            stmt.compile(dialect=engine.dialect)
        except ValueError as e:
            raise HTTPException(400,str(e))
        except Exception:
            raise HTTPException(400,"Report definition could not be validated against this connection.")
        finally:
            if engine: engine.dispose()
        return repo().put(tid,"queries",qid,req.model_dump())
    @router.post("/tenants/{tid}/queries",status_code=201)
    def create_query(tid:str,req:QueryInput): return save_query(tid,new_id(),req)
    @router.put("/tenants/{tid}/queries/{qid}")
    def update_query(tid:str,qid:str,req:QueryInput):
        record(tid,"queries",qid)
        return save_query(tid,qid,req)
    @router.delete("/tenants/{tid}/queries/{qid}")
    def delete_query(tid:str,qid:str):
        record(tid,"queries",qid)
        repo().delete(tid,"queries",qid)
        return {"deleted":True}

    def run(tid,q,question):
        t=tenant(tid)
        if t["status"]!="active":
            raise HTTPException(400,"This tenant is inactive.")
        if not t["active_connection_id"] or q["connection_id"]!=t["active_connection_id"]:
            raise HTTPException(400,"This query's database is not active. Activate its connection in Database Connections, then test again.")
        c=record(tid,"connections",q["connection_id"])
        role=record(tid,"roles",q["role_id"])
        try:
            limits=get_store().get("settings","limits") or {"max_rows":100}
            result=execute(repo(),tid,c,role,q,question,limits["max_rows"])
            plan=q["definition"] if q["definition"].get("type")=="builder" else None
            return {**result,"connection":c["name"],"query_id":q["id"],"plan":plan}
        except HTTPException:
            raise
        except (ValueError,KeyError) as e:
            raise HTTPException(400,str(e))
        except Exception:
            raise HTTPException(400,"Report could not run. Check the connection and selected columns.")
    @router.post("/tenants/{tid}/queries/{qid}/test")
    def test_query(tid:str,qid:str,request:Request):
        q=record(tid,"queries",qid)
        require_workspace_session(request, tid, q["role_id"])
        return run(tid,q,q["question"])
    def validate_dynamic(tid,c,role,plan,question):
        engine=create_engine(c["url"],pool_pre_ping=True)
        try:
            stmt=build_report(repo(),tid,c,role,{"definition":plan},engine,question)
            stmt.compile(dialect=engine.dialect)
        finally: engine.dispose()

    async def dynamic_query(tid,req):
        t=tenant(tid)
        if t["status"]!="active": raise HTTPException(400,"This tenant is inactive.")
        if not t["active_connection_id"]: raise HTTPException(400,"Activate a database connection first.")
        settings=dynamic_settings()
        if not settings["enabled"]: raise HTTPException(400,"Dynamic Text-to-SQL is disabled.")
        c=record(tid,"connections",t["active_connection_id"])
        role=record(tid,"roles",req.role_id)
        model=get_store().get("settings","model") or {"provider":"local"}
        start=perf_counter()
        log={"question":req.question,"role_id":req.role_id,"connection_id":c["id"],
             "model":model.get("model","local"),"mode":"dynamic",
             "timestamp":datetime.now(timezone.utc).isoformat(),"status":"error"}
        try:
            try: context=await run_in_threadpool(schema_context,repo(),tid,c,role)
            except Exception: raise HTTPException(400,"Could not load the active database schema.")
            if not context["objects"]: raise HTTPException(400,"Select objects and columns for this role first.")
            examples=sorted((q for q in repo().all(tid,"queries") if q["role_id"]==req.role_id
                and q["connection_id"]==c["id"] and q["definition"].get("type")=="builder" and enforce.permits(role,q["definition"])),
                key=lambda q:similarity(req.question,q["question"]),reverse=True)[:settings["example_count"]]
            error=None
            plan=None
            for attempt in range(settings["max_retries"]+1):
                try:
                    if model["provider"]=="local":
                        answer=local_plan(req.question,context,req.previous_plan)
                    else:
                        try:
                            answer=await generate_remote(req.question,context,
                                [{"question":q["question"],"definition":q["definition"]} for q in examples],
                                req.previous_plan or ({"question":req.previous_question} if req.previous_question else None),
                                model,error)
                        except Exception as remote_error:
                            answer=local_plan(req.question,context,req.previous_plan)
                            if not answer.plan and answer.clarification:
                                raise HTTPException(409,{"message":answer.clarification})
                            if answer.plan:
                                error=f"Remote model unavailable ({remote_error}); using local planner."
                    if answer.clarification:
                        raise HTTPException(409,{"message":answer.clarification})
                    if not answer.plan: raise ValueError("No report plan was returned.")
                    plan=answer.plan.model_dump()
                    await run_in_threadpool(validate_dynamic,tid,c,role,plan,req.question)
                    break
                except HTTPException: raise
                except Exception as exc:
                    error=str(exc) if isinstance(exc,ValueError) else "The plan could not be compiled."
                    plan=None
            if plan is None:
                raise HTTPException(422,"Could not resolve this question to the selected schema. Check the model settings or clarify the question.")
            limits=get_store().get("settings","limits") or {"max_rows":100}
            result=await run_in_threadpool(execute,repo(),tid,c,role,{"definition":plan},
                req.question,limits["max_rows"],settings["timeout_seconds"])
            log.update(status="success",sql=result["sql"],row_count=result["row_count"])
            summary=""
            if settings["explain"]:
                summary=f"Returned {result['row_count']} rows."
                if result["rows"]:
                    first=", ".join(f"{k}: {v}" for k,v in result["rows"][0].items())
                    summary+=f" First result — {first}."
            return {**result,"connection":c["name"],"plan":plan,"summary":summary,
                    "resolved_question":req.question,"latency_ms":round((perf_counter()-start)*1000,2)}
        except HTTPException: raise
        except Exception: raise HTTPException(400,"The generated report could not run. Check the connection and selected columns.")
        finally:
            log["latency_ms"]=round((perf_counter()-start)*1000,2)
            repo().put(tid,"logs",new_id(),log)

    @router.post("/tenants/{tid}/dynamic-query")
    async def dynamic_endpoint(tid:str,req:ChatInput,request:Request):
        require_workspace_session(request, tid, req.role_id)
        role_scope.check_role_topic(req.question)
        return await dynamic_query(tid,req)

    @router.post("/tenants/{tid}/chat")
    async def chat(tid:str,req:ChatInput,request:Request):
        import re
        tenant(tid)
        require_workspace_session(request, tid, req.role_id)
        role_scope.check_role_topic(req.question)
        record(tid,"roles",req.role_id)
        options=[q for q in repo().all(tid,"queries") if q["role_id"]==req.role_id
                 and q["connection_id"]==tenant(tid)["active_connection_id"]]
        exact=next((q for q in options if q["question"].strip().casefold()==req.question.strip().casefold()),None)
        if req.role_id=="*" and not req.query_id and dynamic_settings()["enabled"]:
            routed=await orchestrate.answer(get_store(),tid,req,dynamic_settings())
            if routed is not None: return routed
        if not req.query_id and not exact and dynamic_settings()["enabled"]:
            return await dynamic_query(tid,req)
        if not options: raise HTTPException(400,"No queries configured for this role and active connection.")
        effective=req.question
        if req.previous_question and re.fullmatch(
            r"\s*(last quarter|previous quarter|last month|previous month|this month|last year|this year)[?.!\s]*",
            req.question,re.I):
            base=re.sub(r"\b(last quarter|previous quarter|last month|previous month|this month|last year|this year)\b",
                        "",req.previous_question,flags=re.I)
            effective=base.strip(" ?.")+" "+req.question
        if req.query_id or exact:
            q=next((q for q in options if q["id"]==(req.query_id or exact["id"])),None)
            if not q: raise HTTPException(404,"Query not available in this workspace.")
        else:
            ranked=sorted(options,key=lambda q:similarity(effective,q["question"]),reverse=True)
            if similarity(effective,ranked[0]["question"])<0.18:
                raise HTTPException(422,"No matching saved query. Choose a suggested question.")
            q=ranked[0]
            model=get_store().get("settings","model") or {"provider":"local"}
            if model["provider"]!="local":
                try:
                    role=record(tid,"roles",req.role_id)
                    context=[{"object":o["name"],"columns":[{"alias":c.get("alias") or c["name"],
                        "notes":c.get("notes","")} for c in o["columns"]
                        if c["name"] in role["objects"][o["id"]] and c["included"]]}
                        for o in repo().all(tid,"objects") if o["id"] in role["objects"]
                        and o["connection_id"]==tenant(tid)["active_connection_id"]]
                    key=await select_with_model(effective,[x["id"] for x in options],model,
                        {x["id"]:{"question":x["question"],"description":x["description"]}
                         for x in options},context)
                    q=next(x for x in options if x["id"]==key)
                except Exception: raise HTTPException(502,"Query selection failed. Check model settings.")
        start=perf_counter()
        log={"question":req.question,"role_id":req.role_id,"query_id":q["id"],
             "timestamp":datetime.now(timezone.utc).isoformat(),"status":"error"}
        try:
            result=await run_in_threadpool(run,tid,q,effective)
            log.update(status="success",sql=result["sql"],row_count=result["row_count"])
            return {**result,"resolved_question":effective,"latency_ms":round((perf_counter()-start)*1000,2)}
        finally:
            log["latency_ms"]=round((perf_counter()-start)*1000,2)
            repo().put(tid,"logs",new_id(),log)
    @router.get("/tenants/{tid}/logs")
    def logs(tid:str):
        tenant(tid)
        return sorted(repo().all(tid,"logs"),key=lambda x:x["timestamp"],reverse=True)
    return router
