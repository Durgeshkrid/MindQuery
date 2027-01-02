"""Persistent tenant records and migration of the original single-workspace state."""
import json
from access import vault
from pathlib import Path
from uuid import uuid4, uuid5, NAMESPACE_URL

def object_id(connection, schema, name, kind):
    return str(uuid5(NAMESPACE_URL,json.dumps([connection,schema or "",name,kind])))

class TenantStore:
    def __init__(self, store):
        self.store=store

    def initialize(self, profiles, mapping_for):
        sql=(Path(__file__).parent/"migrations"/"002_tenants.sql").read_text(encoding="utf-8")
        with self.store.connect() as c:
            c.executescript(sql)
            c.execute("insert or ignore into schema_migrations values (2)")
            if c.execute("select 1 from schema_migrations where version=3").fetchone():
                return
        # Preserve the existing profile, mappings, roles and examples in a default tenant.
        active=(self.store.get("settings","profile") or {"name":"demo"})["name"]
        self.put_tenant("default",{"name":"Default tenant","description":"Migrated workspace","status":"active",
                                   "active_connection_id":active})
        mappings={}
        for name,url in profiles().items():
            mapping=mapping_for(name)
            mappings[name]=mapping
            self.put("default","connections",name,{"name":name,"url":str(url),"legacy_mapping":mapping})
            for entity,spec in mapping["entities"].items():
                oid=object_id(name,spec.get("schema"),spec["table"],"table")
                descriptions={d["id"]:d for d in self.store.all("descriptions")}
                columns=[]
                for logical,physical in spec["columns"].items():
                    desc=descriptions.get(f"{entity}.{physical}",{})
                    columns.append({"name":physical,"alias":logical.replace("_"," ").title(),
                        "notes":desc.get("description",""),"included":True})
                self.put("default","objects",oid,{"connection_id":name,"schema":spec.get("schema"),
                    "name":spec["table"],"kind":"table","columns":columns})
        if active in mappings:
            mapping=mappings[active]
            from reports import DEPENDENCIES
            from pipeline import EXAMPLES
            for role,reports in mapping["roles"].items():
                rid=str(uuid5(NAMESPACE_URL,"querymind:default:role:"+role))
                objects={object_id(active,spec.get("schema"),spec["table"],"table"):
                         list(spec["columns"].values()) for spec in mapping["entities"].values()}
                self.put("default","roles",rid,{"name":role,"description":"Migrated workspace","objects":objects})
                for report in reports:
                    if report not in DEPENDENCIES:
                        continue
                    examples=[e for e in self.store.all("examples") if e["report"]==report]
                    for index,question in enumerate([e["question"] for e in examples] or [EXAMPLES[report][0]]):
                        qid=str(uuid5(NAMESPACE_URL,f"querymind:default:{role}:{report}:{index}"))
                        self.put("default","queries",qid,{"name":report.replace("_"," ").title(),
                            "question":question,"description":"Migrated report","role_id":rid,
                            "connection_id":active,"definition":{"type":"legacy_report","report":report}})
        with self.store.connect() as c:
            for log in self.store.logs(5000):
                c.execute("insert or replace into tenant_records values (?,?,?,?)",
                          ("default","logs",log["id"],json.dumps(log)))
            c.execute("insert or ignore into schema_migrations values (3)")

    def tenants(self):
        with self.store.connect() as c:
            return [{"id":i,**json.loads(d)} for i,d in c.execute("select id,data from tenants order by id")]

    def tenant(self, tid):
        with self.store.connect() as c:
            row=c.execute("select data from tenants where id=?",(tid,)).fetchone()
        return {"id":tid,**json.loads(row[0])} if row else None

    def put_tenant(self, tid, data):
        with self.store.connect() as c:
            c.execute("insert or replace into tenants values (?,?)",(tid,json.dumps(data)))
        return {"id":tid,**data}

    def all(self, tid, kind):
        with self.store.connect() as c:
            rows=c.execute("select id,data from tenant_records where tenant_id=? and kind=? order by id",(tid,kind)).fetchall()
        return [{"id":i,**vault.open_record(kind,json.loads(d))} for i,d in rows]

    def get(self, tid, kind, key):
        with self.store.connect() as c:
            row=c.execute("select data from tenant_records where tenant_id=? and kind=? and id=?",(tid,kind,key)).fetchone()
        return {"id":key,**vault.open_record(kind,json.loads(row[0]))} if row else None

    def put(self, tid, kind, key, data):
        data={k:v for k,v in data.items() if k!="id"}
        with self.store.connect() as c:
            c.execute("insert or replace into tenant_records values (?,?,?,?)",(tid,kind,key,json.dumps(vault.seal(kind,data))))
        return {"id":key,**data}

    def delete(self, tid, kind, key):
        with self.store.connect() as c:
            return c.execute("delete from tenant_records where tenant_id=? and kind=? and id=?",(tid,kind,key)).rowcount

def new_id():
    return str(uuid4())
