"""QueryMind API. Run from the backend directory with uvicorn main:app."""
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
import csv
import io
import json
import os
from pathlib import Path
import time
import uuid
from typing import Literal
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL, make_url
from pipeline import EXAMPLES, classify, period, select_with_model
from reports import Reports, REPORTS, DEPENDENCIES
from seed_db import ROOT, DEFAULT_URL, seed
from store import Store
from tenant_store import TenantStore
from tenant_api import make_router
from auth_service import AuthStore, make_auth_router
from access import guard
from access import domains as access_domains

def load_mapping(profile=None):
    if profile is None:
        saved=store.get("settings","profile")
        profile=saved["name"] if saved else "demo"
    connection=store.get("connections",profile)
    if connection:
        mapping=connection["mapping"]
    else:
        paths=json.loads(os.getenv("ERP_PROFILE_MAPPINGS","{}"))
        path=paths.get(profile,os.getenv("ERP_MAPPING",str(ROOT/"config"/"erp.json")))
        mapping=json.loads(Path(path).read_text(encoding="utf-8"))
    views=store.get("role_views",profile)
    if views:
        mapping["roles"]=views
    return mapping

def profiles():
    # Each profile names an environment variable containing its SQLAlchemy URL.
    result={"demo":DEFAULT_URL}
    for name, variable in json.loads(os.getenv("ERP_PROFILES","{}")).items():
        if os.getenv(variable):
            result[name]=os.environ[variable]
    for connection in store.all("connections"):
        result[connection["id"]]=connection["url"]
    return result

engines=[]

@lru_cache(maxsize=16)
def database(profile):
    urls=profiles()
    if profile not in urls:
        raise ValueError("Unknown database profile")
    engine=create_engine(urls[profile],pool_pre_ping=True)
    engines.append(engine)
    return engine,Reports(engine,load_mapping(profile))

store=Store(os.getenv("QUERYMIND_STATE",str(ROOT/"querymind-state.db")))
DEFAULT_MODEL={"provider":"local","model":"local","temperature":0,"max_tokens":2048,"ollama_url":"http://localhost:11434"}

@asynccontextmanager
async def lifespan(app):
    active=store.get("settings","profile")
    if not os.getenv("ERP_DISABLE_SEED") and (not active or active["name"]=="demo"):
        seed()
    if not store.get("settings","model"):
        store.put("settings","model",DEFAULT_MODEL)
    if not store.get("settings","limits"):
        store.put("settings","limits",{"max_rows":100})
    if not store.get("settings","profile"):
        store.put("settings","profile",{"name":"demo"})
    if not store.get("settings","initialized"):
        for report,questions in EXAMPLES.items():
            for q in questions:
                store.put("examples",str(uuid.uuid4()),{"question":q,"report":report,"query_type":REPORTS[report][1]})
        store.put("settings","initialized",{"done":True})
    TenantStore(store).initialize(profiles,load_mapping)
    AuthStore(store).initialize()
    guard.AccessStore(store).initialize()
    access_domains.initialize(store)
    yield
    for engine in engines:
        engine.dispose()
    engines.clear()
    database.cache_clear()

app=FastAPI(title="QueryMind ERP Analytics",version="1.0.0",lifespan=lifespan)
app.add_middleware(guard.AccessGuard,get_store=lambda: store)

class Question(BaseModel):
    question: str=Field(min_length=2,max_length=1000)
    role: str="Sales"
    previous_question: str|None=Field(default=None,max_length=1000)

class Example(BaseModel):
    question: str=Field(min_length=2,max_length=1000)
    report: str

class Limits(BaseModel):
    max_rows: int=Field(default=100,ge=1,le=1000)

class ModelConfig(BaseModel):
    provider: Literal["local","openai","anthropic","ollama"]
    model: str=Field(min_length=1,max_length=150)
    temperature: float=Field(ge=0,le=1,default=0)
    max_tokens: int=Field(ge=32,le=4096,default=256)
    ollama_url: str="http://localhost:11434"

class Profile(BaseModel):
    name: str

class Description(BaseModel):
    description: str=Field(default="",max_length=1000)
    sensitive: bool=False

class RoleViews(BaseModel):
    roles: dict[str,list[str]]

class ConnectionConfig(BaseModel):
    driver: Literal["sqlite","postgresql","mysql","oracle"]
    host: str="localhost"
    port: int|None=Field(default=None,ge=1,le=65535)
    database: str=""
    username: str=""
    password: str|None=None
    schema_name: str|None=None
    mapping: dict|None=None
    activate: bool=True

def connection_url(req:ConnectionConfig, existing=None):
    if req.driver=="sqlite":
        guard.require_sqlite_allowed(req.database,store.path)
        if not req.database or not Path(req.database).is_file():
            raise HTTPException(400,"Choose an existing SQLite database file.")
        return URL.create("sqlite",database=req.database)
    drivers={"postgresql":"postgresql+psycopg","mysql":"mysql+pymysql","oracle":"oracle+oracledb"}
    if not req.database or not req.username or not req.host:
        raise HTTPException(400,"Host, database or service, and username are required.")
    password=req.password
    if password is None and existing:
        guard.require_same_target(req,existing)
        password=make_url(existing["url"]).password
    if req.driver=="oracle":
        return URL.create(drivers[req.driver],username=req.username,password=password,host=req.host,
                          port=req.port or 1521,query={"service_name":req.database})
    return URL.create(drivers[req.driver],username=req.username,password=password,host=req.host,
                      port=req.port or (5432 if req.driver=="postgresql" else 3306),database=req.database)

def inspect_connection(url,schema_name=None):
    engine=create_engine(url,pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM DUAL" if engine.dialect.name=="oracle" else "SELECT 1"))
        inspector=inspect(engine)
        tables=inspector.get_table_names(schema=schema_name)
        return {"dialect":engine.dialect.name,"tables":[
            {"name":t,"columns":[c["name"] for c in inspector.get_columns(t,schema=schema_name)]}
            for t in tables]}
    finally:
        engine.dispose()

def value(v):
    if isinstance(v,Decimal): return float(v)
    if isinstance(v,datetime): return v.isoformat()
    return v

def current_db():
    return database(store.get("settings","profile")["name"])

def execute_report(profile,report,start,end,limit):
    engine,reports=database(profile)
    stmt=reports.statement(report,start,end,limit)
    sql=str(stmt.compile(dialect=engine.dialect,compile_kwargs={"literal_binds":True}))
    with engine.connect() as conn:
        result=conn.execute(stmt)
        columns=list(result.keys())
        rows=[{k:value(v) for k,v in row._mapping.items()} for row in result]
    return sql,columns,rows,reports.link(report)

def available(role,profile=None):
    roles=load_mapping(profile)["roles"]
    if role not in roles:
        raise HTTPException(400,"Unknown workspace role")
    return [r for r in roles[role] if r in supported(profile)]

def supported(profile=None):
    entities=set(load_mapping(profile)["entities"])
    return [r for r in REPORTS if set(DEPENDENCIES[r]) <= entities]

@app.get("/health")
def health():
    return {"status":"ok"}

@app.get("/workspace")
def workspace():
    m=load_mapping()
    return {"name":m["name"],"roles":m["roles"],"reports":{k:REPORTS[k][0] for k in supported()},
            "suggestions":{role:[EXAMPLES[r][0] for r in reports if r in EXAMPLES][:4]
                           for role,reports in m["roles"].items()},
            "profile":store.get("settings","profile")["name"]}

@app.post("/query")
async def query(req:Question):
    began=time.perf_counter()
    profile=store.get("settings","profile")["name"]
    allowed=available(req.role,profile)
    import re
    effective=req.question
    if req.previous_question and re.fullmatch(
        r"\s*(?:last quarter|previous quarter|last month|previous month|this month|last year|this year)[?.!\s]*",
        req.question,re.I):
        base=re.sub(r"\b(last quarter|previous quarter|last month|previous month|this month|last year|this year)\b",
                    "",req.previous_question,flags=re.I)
        effective=base.strip(" ?.")+" "+req.question
    if re.fullmatch(r"\s*(?:show |what is |what was )?(?:total )?revenue[?.!\s]*",effective,re.I):
        choices=[EXAMPLES[r][0] for r in allowed if r in ("product_revenue","customer_revenue","monthly_revenue")]
        if len(choices)>1:
            raise HTTPException(409,{"message":"Which revenue breakdown would you like?","options":choices})
    match=classify(effective,store.all("examples"),allowed)
    entry={"id":str(uuid.uuid4()),"timestamp":datetime.now(timezone.utc).isoformat(),
           "question":req.question,"role":req.role,"profile":profile,"status":"error","sql":"","row_count":0}
    try:
        if not match["report"]:
            raise HTTPException(422,"No matching report in this workspace. Try a suggested question.")
        try:
            report=await select_with_model(effective,allowed if store.get("settings","model")["provider"]!="local"
                                           else [match["report"]],store.get("settings","model"))
        except Exception:
            raise HTTPException(502,"Report selection failed. Check the model configuration.")
        start,end=period(effective)
        limit=store.get("settings","limits")["max_rows"]
        top=re.search(r"\btop\s+(\d+)\b",effective,re.I)
        if top:
            limit=min(limit,max(1,int(top.group(1))))
        sql,columns,rows,link=await run_in_threadpool(execute_report,profile,report,start,end,limit)
        entry["sql"]=sql
        summary=f"{REPORTS[report][0]} returned {len(rows)} row{'s' if len(rows)!=1 else ''}."
        if rows:
            summary+=f" First result: {', '.join(f'{k} {v}' for k,v in rows[0].items())}."
        entry.update(status="success",row_count=len(rows))
        return {"report":report,"profile":profile,"resolved_question":effective,"query_type":REPORTS[report][1],"schema_link":link,"sql":entry["sql"],
                "columns":columns,"rows":rows,"row_count":len(rows),"summary":summary,
                "latency_ms":round((time.perf_counter()-began)*1000,2)}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(500,"The report could not be completed. Check the ERP mapping and connection.")
    finally:
        entry["latency_ms"]=round((time.perf_counter()-began)*1000,2)
        store.log(entry)

@app.get("/admin/schema")
def schema():
    engine,reports=current_db()
    inspector=inspect(engine)
    result=[]
    for entity,spec in load_mapping()["entities"].items():
        cols=inspector.get_columns(spec["table"],schema=spec.get("schema"))
        for col in cols:
            key=f"{entity}.{col['name']}"
            result.append({"id":key,"entity":entity,"table":spec["table"],"column":col["name"],
                "type":str(col["type"]),**(store.get("descriptions",key) or {"description":"","sensitive":False})})
    return result

@app.put("/admin/schema/{key}")
def describe(key:str, req:Description):
    if key not in {r["id"] for r in schema()}:
        raise HTTPException(404,"Column not found")
    return store.put("descriptions",key,req.model_dump())

@app.get("/admin/examples")
def examples():
    engine,reports=current_db()
    return [{**e,"sql":str(reports.statement(e["report"]).compile(
                dialect=engine.dialect,compile_kwargs={"literal_binds":True}))}
            for e in store.all("examples") if e["report"] in supported()]

def check_report(report):
    if report not in supported(): raise HTTPException(400,"Unknown or unavailable report")

@app.post("/admin/examples",status_code=201)
def add_example(req:Example):
    check_report(req.report)
    key=str(uuid.uuid4())
    data={**req.model_dump(),"query_type":REPORTS[req.report][1]}
    store.put("examples",key,data)
    return {"id":key,**data}

@app.put("/admin/examples/{key}")
def edit_example(key:str,req:Example):
    if not store.get("examples",key): raise HTTPException(404,"Example not found")
    check_report(req.report)
    data={**req.model_dump(),"query_type":REPORTS[req.report][1]}
    store.put("examples",key,data)
    return {"id":key,**data}

@app.delete("/admin/examples/{key}")
def delete_example(key:str):
    if not store.delete("examples",key): raise HTTPException(404,"Example not found")
    return {"deleted":True}

@app.get("/admin/logs")
def logs(status:str|None=None,limit:int=Query(200,ge=1,le=5000)):
    rows=store.logs(limit)
    return [r for r in rows if not status or r["status"]==status]

@app.get("/admin/logs/export")
def export_logs():
    out=io.StringIO()
    writer=csv.DictWriter(out,fieldnames=["timestamp","role","question","sql","status","row_count","latency_ms"],extrasaction="ignore")
    writer.writeheader()
    writer.writerows(store.logs(5000))
    return StreamingResponse(iter([out.getvalue()]),media_type="text/csv",
        headers={"Content-Disposition":"attachment; filename=query-log.csv"})

@app.get("/admin/guardrails")
def get_limits():
    return store.get("settings","limits")

@app.put("/admin/guardrails")
def set_limits(req:Limits):
    return store.put("settings","limits",req.model_dump())

@app.get("/admin/config")
def get_config():
    engine,_=current_db()
    return {"model":store.get("settings","model"),"profile":store.get("settings","profile")["name"],
            "profiles":list(profiles()),"dialect":engine.dialect.name}

@app.put("/admin/config")
def set_config(req:ModelConfig):
    return store.put("settings","model",req.model_dump())

@app.get("/admin/model")
def get_model():
    return store.get("settings","model") or DEFAULT_MODEL

@app.put("/admin/model")
def put_model(req:ModelConfig):
    return store.put("settings","model",req.model_dump())

@app.put("/admin/profile")
def set_profile(req:Profile):
    if req.name not in profiles(): raise HTTPException(400,"Unknown profile")
    try:
        database(req.name)
    except Exception:
        raise HTTPException(400,"Profile connection or mapping could not be loaded")
    return store.put("settings","profile",req.model_dump())

@app.get("/admin/roles")
def role_views():
    return {"roles":load_mapping()["roles"]}

@app.put("/admin/roles")
def update_role_views(req:RoleViews):
    entities=set(load_mapping()["entities"])
    if not req.roles or any(not name.strip() or not reports for name,reports in req.roles.items()):
        raise HTTPException(400,"Each workspace needs a name and at least one report")
    for reports in req.roles.values():
        for report in reports:
            if report not in REPORTS or not set(DEPENDENCIES[report]) <= entities:
                raise HTTPException(400,"A report is unavailable in this ERP mapping")
    profile=store.get("settings","profile")["name"]
    store.put("role_views",profile,req.roles)
    return {"roles":req.roles}

@app.get("/admin/connections")
def list_connections():
    managed={c["id"] for c in store.all("connections")}
    active=store.get("settings","profile")["name"]
    return {"active":active,"profiles":[{"name":name,"managed":name in managed,
        "driver":make_url(url).get_backend_name()} for name,url in profiles().items()]}

@app.get("/admin/connection-template")
def connection_template():
    return json.loads((ROOT/"config"/"erp.json").read_text(encoding="utf-8"))

@app.get("/admin/connections/{name}")
def connection_details(name:str):
    saved=store.get("connections",name)
    if not saved: raise HTTPException(404,"Editable connection not found")
    url=make_url(saved["url"])
    return {"driver":url.get_backend_name(),"host":url.host or "localhost","port":url.port,
        "database":url.query.get("service_name") or url.database or "","username":url.username or "",
        "schema_name":saved.get("schema_name"),"mapping":load_mapping(name)}

@app.post("/admin/connections/test")
def test_connection(req:ConnectionConfig,name:str|None=None):
    existing=store.get("connections",name) if name else None
    url=connection_url(req,existing)
    try:
        return inspect_connection(url,req.schema_name or None)
    except Exception:
        raise HTTPException(400,"Connection failed. Check the driver, server, database and credentials.")

@app.put("/admin/connections/{name}")
def save_connection(name:str,req:ConnectionConfig):
    import re
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}",name):
        raise HTTPException(400,"Use letters, numbers, hyphens or underscores for the profile name.")
    existing=store.get("connections",name)
    if name in profiles() and not existing:
        raise HTTPException(400,"Choose a new name for this connection.")
    url=connection_url(req,existing)
    mapping=req.mapping
    if not mapping or not isinstance(mapping.get("name"),str) or not mapping["name"].strip() or not isinstance(mapping.get("entities"),dict) or not isinstance(mapping.get("roles"),dict):
        raise HTTPException(400,"Provide an ERP mapping with a name, entities and roles.")
    try:
        entities=set(mapping["entities"])
        if not mapping["roles"] or any(not rs for rs in mapping["roles"].values()):
            raise ValueError("Missing roles")
        supported_reports={r for r in REPORTS if set(DEPENDENCIES[r]) <= entities}
        if not supported_reports or any(r not in supported_reports for rs in mapping["roles"].values() for r in rs):
            raise ValueError("Invalid role reports")
        engine=create_engine(url,pool_pre_ping=True)
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1 FROM DUAL" if engine.dialect.name=="oracle" else "SELECT 1"))
            reports=Reports(engine,mapping)
            for report in supported_reports:
                reports.statement(report).compile(dialect=engine.dialect)
        finally:
            engine.dispose()
    except Exception:
        raise HTTPException(400,"Connection or ERP mapping could not be validated. Test the connection and check the mapped table and column names.")
    store.put("connections",name,{"url":url.render_as_string(hide_password=False),
        "mapping":mapping,"schema_name":req.schema_name})
    store.delete("role_views",name)
    for engine in engines:
        engine.dispose()
    engines.clear()
    database.cache_clear()
    if req.activate:
        store.put("settings","profile",{"name":name})
    return {"name":name,"active":store.get("settings","profile")["name"]}

app.include_router(make_router(lambda:store,connection_url))
app.include_router(guard.make_admin_router(lambda:store))
app.include_router(access_domains.make_router(lambda:store))
from access import my_access
app.include_router(my_access.make_router(lambda:store))
from access import table_notes
app.include_router(table_notes.make_router(lambda:store))
from access import orchestrate
app.include_router(orchestrate.make_router(lambda:store))
app.add_middleware(access_domains.SyncMiddleware,get_store=lambda: store)
app.include_router(make_auth_router(lambda:store))
from product_assistant import make_product_router
app.include_router(make_product_router(lambda:store))
