"""Generate analytics plans from the selected workspace schema."""
from collections import deque
from typing import Literal
import json
import os
import re
import httpx
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import create_engine, inspect
from pipeline import similarity, period

class PlanModel(BaseModel):
    model_config=ConfigDict(extra="forbid")

class Output(PlanModel):
    object_id: str
    column: str
    aggregation: Literal["none","sum","count","avg","min","max"]="none"
    alias: str=""
    grain: Literal["","day","month","year"]=""

class Join(PlanModel):
    left_object: str
    left_column: str
    right_object: str
    right_column: str

class Filter(PlanModel):
    object_id: str
    column: str
    operator: Literal["eq","ne","gt","gte","lt","lte","is_null","period"]
    value: str=""

class Having(PlanModel):
    alias: str
    operator: Literal["eq","ne","gt","gte","lt","lte"]
    value: str

class Derived(PlanModel):
    name: str=Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,40}$")
    kind: Literal["cte","subquery"]="cte"
    plan: "Plan"

class Plan(PlanModel):
    type: Literal["builder"]="builder"
    root: str
    fields: list[Output]
    joins: list[Join]=Field(default_factory=list)
    filters: list[Filter]=Field(default_factory=list)
    having: list[Having]=Field(default_factory=list)
    derived: list[Derived]=Field(default_factory=list)
    order_by: str=""
    descending: bool=False
    limit: int=Field(default=100,ge=1,le=1000)

Plan.model_rebuild()

class Answer(PlanModel):
    plan: Plan|None=None
    clarification: str|None=None

def schema_context(repo,tid,connection,role):
    """Describe the selected objects and columns for this workspace."""
    objects=[o for o in repo.all(tid,"objects") if o["connection_id"]==connection["id"]
             and o["id"] in role["objects"]]
    engine=create_engine(connection["url"],pool_pre_ping=True)
    try:
        inspector=inspect(engine)
        result=[]
        for o in objects:
            selected=set(role["objects"][o["id"]])
            cols=[c.copy() for c in o["columns"] if c["included"] and c["name"] in selected]
            if not cols: continue
            schema=o.get("schema") or o.get("schema_name")
            if any(not c.get("data_type") for c in cols):
                types={c["name"]:str(c["type"]) for c in inspector.get_columns(o["name"],schema=schema)}
                for c in cols: c["data_type"]=types.get(c["name"],c.get("data_type",""))
            fks=o.get("foreign_keys")
            if fks is None and o["kind"]=="table":
                try:
                    fks=[{"columns":list(f.get("constrained_columns") or []),
                           "table":f.get("referred_table"),"target_columns":list(f.get("referred_columns") or [])}
                          for f in inspector.get_foreign_keys(o["name"],schema=schema)]
                except Exception: fks=[]
            result.append({"id":o["id"],"name":o["name"],"schema":schema,"kind":o["kind"],
                "description":o.get("description",""),"instructions":o.get("instructions",""),
                "columns":[{"name":c["name"],"alias":c.get("alias") or c["name"],
                            "notes":c.get("notes",""),"type":c.get("data_type","")} for c in cols],
                "relationships":[f for f in (fks or []) if set(f["columns"])<=selected]})
        for obj in result:
            obj["relationships"]=[f for f in obj["relationships"] if any(
                target["name"]==f["table"] and set(f["target_columns"])<={c["name"] for c in target["columns"]}
                for target in result)]
        return {"dialect":engine.dialect.name,"objects":result}
    finally: engine.dispose()

async def generate_remote(question,context,examples,previous,config,error=None):
    schema=Answer.model_json_schema()
    prompt=("You are an ERP analytics query planner. Return a JSON object matching the provided response schema. "
        "Use only object IDs and column names from the workspace. Use relationships to join objects. Follow each table's description and instructions. "
        "Produce a plan for the user's question, including grouping, aggregates, date grains, filters, "
        "sort and limit as needed. Use period filters for relative dates. "
        "For multi-stage aggregation, use derived CTEs or subqueries with IDs of the form cte:name "
        "and refer to their output aliases as columns. Each derived plan uses workspace objects. "
        "If business meaning or a relationship is ambiguous, return clarification instead of guessing. "
        "The plan is compiled into SQL by the application. Do not return SQL text.\n"+
        json.dumps({"response_schema":schema,"workspace":context,"examples":examples,
                    "previous":previous,"question":question,"previous_error":error},default=str))
    provider=config["provider"]
    async with httpx.AsyncClient(timeout=60) as client:
        if provider=="openai":
            r=await client.post("https://api.openai.com/v1/chat/completions",
                headers={"Authorization":"Bearer "+os.environ["OPENAI_API_KEY"]},
                json={"model":config["model"],"temperature":config["temperature"],"max_tokens":config["max_tokens"],
                      "messages":[{"role":"user","content":prompt}],"response_format":{"type":"json_object"}})
            r.raise_for_status()
            content=r.json()["choices"][0]["message"]["content"]
        elif provider=="anthropic":
            r=await client.post("https://api.anthropic.com/v1/messages",
                headers={"x-api-key":os.environ["ANTHROPIC_API_KEY"],"anthropic-version":"2023-06-01"},
                json={"model":config["model"],"temperature":config["temperature"],"max_tokens":config["max_tokens"],
                      "messages":[{"role":"user","content":prompt}]})
            r.raise_for_status()
            content=r.json()["content"][0]["text"]
        elif provider=="ollama":
            r=await client.post(config["ollama_url"].rstrip("/")+"/api/generate",
                json={"model":config["model"],"prompt":prompt,"stream":False,"format":"json",
                      "options":{"temperature":config["temperature"],"num_predict":config["max_tokens"]}})
            r.raise_for_status()
            content=r.json()["response"]
        else: raise ValueError("Select a model provider for dynamic generation.")
    return Answer.model_validate_json(content)

_STOP=set("show list the a an by for of to in is are me what which how many total sum average avg count top last this year month quarter only it group grouped per from all most highest lowest".split())
def words(s):
    tokens=re.findall(r"[a-z0-9]+",str(s).lower().replace("_"," "))
    return {w[:-1] if w.endswith("s") and len(w)>3 else w for w in tokens if w not in _STOP}

def local_plan(question,context,previous=None):
    """A limited offline planner for simple aggregate questions."""
    grouping=re.fullmatch(r"\s*group(?:\s+it)?\s+by\s+(.+?)[?.!\s]*",question,re.I)
    if previous and grouping:
        p=Plan.model_validate(previous)
        joined={p.root,*[j.right_object for j in p.joins]}
        terms=words(grouping.group(1))
        matches=[(o,c) for o in context["objects"] if o["id"] in joined for c in o["columns"]
                 if terms & (words(c["name"])|words(c["alias"]))]
        if len(matches)!=1: return Answer(clarification="Which selected column should define the groups?")
        o,c=matches[0]
        if not any(f.object_id==o["id"] and f.column==c["name"] for f in p.fields):
            p.fields.append(Output(object_id=o["id"],column=c["name"],alias=c["name"]))
        return Answer(plan=p)
    if previous and re.fullmatch(r"\s*(only\s+for\s+)?(last quarter|last month|this month|last year|this year)[?.!\s]*",question,re.I):
        p=Plan.model_validate(previous)
        dates=[(o,c) for o in context["objects"] for c in o["columns"]
               if re.search(r"date|time|timestamp",c["type"],re.I) and o["id"] in
               {p.root,*[j.right_object for j in p.joins]}]
        existing=[f for f in p.filters if f.operator=="period"]
        if existing:
            for f in existing: f.value=question
        elif len(dates)==1:
            o,c=dates[0]
            p.filters.append(Filter(object_id=o["id"],column=c["name"],operator="period",value=question))
        else: return Answer(clarification="Which date column should define the period?")
        return Answer(plan=p)
    objects=context["objects"]
    if not objects: return Answer(clarification="Select tables or views and columns for this role first.")
    q=words(question)
    def cw(c): return words(c["name"])|words(c["alias"])
    ranked=sorted(objects,key=lambda o:len(q&words(o["name"]+" "+o.get("description","")))*3+
                  sum(len(q&cw(c)) for c in o["columns"]),reverse=True)
    root=ranked[0]
    if not (q & (words(root["name"]+" "+root.get("description",""))|set().union(*(cw(c) for c in root["columns"])))):
        return Answer(clarification="Which table or business measure do you mean?")
    def best_col(candidates,terms):
        ranked=sorted(candidates,key=lambda oc:len(terms & cw(oc[1]))+len(terms & words(oc[0]["name"])),reverse=True)
        return ranked[0] if ranked else None
    numeric=[(o,c) for o in objects for c in o["columns"] if
             re.search(r"int|number|numeric|decimal|float|double|real|money",c["type"],re.I)
             and not re.search(r"(^id$|_id$)",c["name"],re.I)]
    agg=("avg" if re.search(r"\b(average|avg|mean)\b",question,re.I) else
         "count" if re.search(r"\b(count|how many|number of)\b",question,re.I) else
         "sum" if re.search(r"\b(total|sum|revenue|sales|spend|amount)\b",question,re.I) else "none")
    fields=[]
    if agg!="none":
        if agg=="count":
            pair=(root,root["columns"][0])
        else:
            pair=best_col(numeric,q)
            if not pair or not (q & cw(pair[1])):
                return Answer(clarification="Which numeric column should be aggregated?")
            score=lambda oc:len(q & cw(oc[1]))+len(q & words(oc[0]["name"]))
            tied=[oc for oc in numeric if score(oc)==score(pair)]
            if len(tied)>1:
                names=", ".join(o["name"]+"."+c["name"] for o,c in tied[:5])
                return Answer(clarification="Which measure do you mean? "+names)
        o,c=pair
        root=o
        fields.append(Output(object_id=o["id"],column=c["name"],aggregation=agg,alias=agg+"_"+c["name"]))
    group=re.search(r"\b(?:by|per|group(?:ed)? by)\s+(.+?)(?:\s+(?:last|this|for|in|order|with)\b|[?.!]|$)",question,re.I)
    if re.search(r"\b(monthly|by month|per month|each month)\b",question,re.I):
        dates=[(o,c) for o in objects for c in o["columns"] if re.search(r"date|time|timestamp",c["type"],re.I)]
        pair=next((x for x in dates if x[0]["id"]==root["id"]),None)
        if not pair: return Answer(clarification="Which date column should define each month?")
        o,c=pair
        fields.append(Output(object_id=o["id"],column=c["name"],grain="month",alias="month"))
    elif group:
        terms=words(group.group(1))
        pair=best_col([(o,c) for o in objects for c in o["columns"]],terms)
        if not pair or not terms & cw(pair[1]):
            return Answer(clarification="Which column should be used for grouping?")
        o,c=pair
        fields.append(Output(object_id=o["id"],column=c["name"],alias=c["name"]))
    if not fields:
        fields=[Output(object_id=root["id"],column=c["name"]) for c in root["columns"]
                if q & cw(c)][:5]
        if not fields: fields=[Output(object_id=root["id"],column=c["name"]) for c in root["columns"][:3]]
    # Connect output objects using the selected objects' declared relationships.
    graph={o["id"]:[] for o in objects}
    for o in objects:
        for fk in o["relationships"]:
            targets=[t for t in objects if t["name"]==fk["table"] and t["schema"]==o["schema"]]
            if len(targets)!=1 or len(fk["columns"])!=1 or len(fk["target_columns"])!=1: continue
            t=targets[0]; a,b=fk["columns"][0],fk["target_columns"][0]
            if b not in {c["name"] for c in t["columns"]}: continue
            graph[o["id"]].append((t["id"],a,b))
            graph[t["id"]].append((o["id"],b,a))
    joined={root["id"]}; joins=[]
    for target in {f.object_id for f in fields}-joined:
        queue=deque([(root["id"],[])]); seen={root["id"]}; path=None
        while queue:
            node,p=queue.popleft()
            if node==target: path=p; break
            for nxt,a,b in graph[node]:
                if nxt not in seen: seen.add(nxt); queue.append((nxt,p+[(node,a,nxt,b)]))
        if path is None: return Answer(clarification="The selected objects have no declared relationship. Configure a saved join or use a model provider.")
        for left,a,right,b in path:
            if right not in joined:
                joins.append(Join(left_object=left,left_column=a,right_object=right,right_column=b)); joined.add(right)
    filters=[]
    if period(question)[0] is not None:
        dates=[c for c in root["columns"] if re.search(r"date|time|timestamp",c["type"],re.I)]
        if len(dates)!=1: return Answer(clarification="Which date column should define the requested period?")
        filters.append(Filter(object_id=root["id"],column=dates[0]["name"],operator="period",value=question))
    top=re.search(r"\btop\s+(\d+)",question,re.I)
    order=fields[0].alias if agg!="none" and fields[0].alias else ""
    return Answer(plan=Plan(root=root["id"],fields=fields,joins=joins,filters=filters,
        order_by=order,descending=bool(top or "highest" in question.lower()),limit=min(1000,int(top.group(1))) if top else 100))
