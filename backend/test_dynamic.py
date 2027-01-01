from contextlib import closing
from datetime import datetime
from pathlib import Path
from uuid import uuid4
import sqlite3
from test_app import client

def workspace_headers(client, p, role_id, suffix):
    tid=p.rsplit("/",1)[-1]
    user=client.post(p+"/users",json={"name":"Dynamic Test User", "email":f"{suffix}@example.com",
        "mobile":"+971501234567", "status":"active", "role_ids":[role_id]}).json()
    from auth_service import AuthStore
    import main
    auth=AuthStore(main.store)
    token=auth.create_session(tid,user["id"])
    auth.select_role(auth.session(token)["id"],role_id)
    return {"Authorization":f"Bearer {token}"}

def test_new_question_without_saved_query(client):
    path=Path.cwd()/f"dynamic-test-{uuid4()}.db"
    try:
        with closing(sqlite3.connect(path)) as c:
            c.executescript("""
                CREATE TABLE invoices (id INTEGER PRIMARY KEY, region TEXT, amount NUMERIC, issued_at DATETIME);
                INSERT INTO invoices VALUES (1,'West',100,'2025-01-01'),(2,'West',50,'2025-02-01'),(3,'East',25,'2025-03-01');
            """)
        tid=client.post("/v2/tenants",json={"name":"Dynamic"}).json()["id"]
        p=f"/v2/tenants/{tid}"
        cid=client.post(p+"/connections",json={"name":"ERP","driver":"sqlite","database":str(path)}).json()["id"]
        client.put(p+"/active-connection",json={"connection_id":cid})
        oid=client.put(p+"/objects",json={"connection_id":cid,"name":"invoices","kind":"table"}).json()["id"]
        rid=client.post(p+"/roles",json={"name":"Finance","objects":{oid:["region","amount","issued_at"]}}).json()["id"]
        assert client.get(p+"/queries").json()==[]
        headers=workspace_headers(client,p,rid,"dynamic-user")
        response=client.post(p+"/chat",json={"role_id":rid,"question":"Total amount by region"},headers=headers)
        assert response.status_code==200,response.text
        body=response.json()
        assert body["plan"]["type"]=="builder"
        assert {r["region"]:r["sum_amount"] for r in body["rows"]}=={"East":25,"West":150}
        assert "GROUP BY" in body["sql"]
        assert client.get(p+"/logs").json()[0]["mode"]=="dynamic"
        follow=client.post(p+"/chat",json={"role_id":rid,"question":"Only for last year",
            "previous_plan":body["plan"]},headers=headers)
        assert follow.status_code==200,follow.text
        assert "WHERE" in follow.json()["sql"]
        assert client.put("/v2/dynamic-settings",json={"enabled":False}).status_code==200
        assert client.post(p+"/dynamic-query",json={"role_id":rid,"question":"Total amount"},headers=headers).status_code==400
    finally:
        path.unlink(missing_ok=True)

def test_ambiguous_plan_requests_clarification():
    from dynamic_sql import local_plan
    answer=local_plan("show revenue",{"objects":[],"dialect":"sqlite"})
    assert answer.clarification and answer.plan is None

def test_local_plan_resolves_top_supplier_balance():
    from dynamic_sql import local_plan
    oid="ap-view"
    context={"dialect":"mysql","objects":[{"id":oid,"name":"V_ID_AP_TRANS","schema":None,"kind":"view",
        "columns":[
            {"name":"APT_AP_NAME","alias":"APT_AP_NAME","notes":"Supplier/Vendor Name","type":"VARCHAR(75)"},
            {"name":"APT_BALANCE_LOCAL_AMOUNT","alias":"APT_BALANCE_LOCAL_AMOUNT","notes":"","type":"DECIMAL(18, 4)"}
        ],"relationships":[]}]}
    answer=local_plan("Top 10 total balance local payable amount by supplier name",context)
    assert answer.plan is not None
    assert answer.plan.limit == 10
    assert answer.plan.descending is True
    fields={(f.column,f.aggregation) for f in answer.plan.fields}
    assert ("APT_BALANCE_LOCAL_AMOUNT","sum") in fields
    assert ("APT_AP_NAME","none") in fields

def test_join_and_generated_derived_report(client,monkeypatch):
    from dynamic_sql import Answer, Plan
    import tenant_api
    import main
    path=Path.cwd()/f"dynamic-join-{uuid4()}.db"
    try:
        with closing(sqlite3.connect(path)) as c:
            c.executescript("""
                CREATE TABLE customers (id INTEGER PRIMARY KEY, region TEXT);
                CREATE TABLE invoices (id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(id), amount NUMERIC);
                INSERT INTO customers VALUES (1,'West'),(2,'East');
                INSERT INTO invoices VALUES (1,1,100),(2,1,50),(3,2,25);
            """)
        tid=client.post("/v2/tenants",json={"name":"Joined"}).json()["id"]
        p=f"/v2/tenants/{tid}"
        cid=client.post(p+"/connections",json={"name":"ERP","driver":"sqlite","database":str(path)}).json()["id"]
        client.put(p+"/active-connection",json={"connection_id":cid})
        inv=client.put(p+"/objects",json={"connection_id":cid,"name":"invoices","kind":"table"}).json()["id"]
        cust=client.put(p+"/objects",json={"connection_id":cid,"name":"customers","kind":"table"}).json()["id"]
        rid=client.post(p+"/roles",json={"name":"Finance","objects":{
            inv:["id","customer_id","amount"],cust:["id","region"]}}).json()["id"]
        headers=workspace_headers(client,p,rid,"joined-user")
        r=client.post(p+"/chat",json={"role_id":rid,"question":"Total amount by region"},headers=headers)
        assert r.status_code==200,r.text
        assert "JOIN" in r.json()["sql"]
        assert {x["region"]:x["sum_amount"] for x in r.json()["rows"]}=={"East":25,"West":150}
        inner={"root":inv,"joins":[{"left_object":inv,"left_column":"customer_id",
            "right_object":cust,"right_column":"id"}],"fields":[
            {"object_id":cust,"column":"region","alias":"region"},
            {"object_id":inv,"column":"amount","aggregation":"sum","alias":"revenue"}]}
        async def generated(*args,**kwargs):
            return Answer(plan=Plan.model_validate({"root":"cte:totals",
                "derived":[{"name":"totals","kind":"cte","plan":inner}],
                "fields":[{"object_id":"cte:totals","column":"revenue","aggregation":"sum","alias":"total"}]}))
        monkeypatch.setattr(tenant_api,"generate_remote",generated)
        main.store.put("settings","model",{"provider":"ollama","model":"test"})
        r=client.post(p+"/dynamic-query",json={"role_id":rid,"question":"Calculate combined revenue"},headers=headers)
        assert r.status_code==200,r.text
        assert r.json()["rows"]==[{"total":175}]
        assert "WITH totals" in r.json()["sql"]
    finally: path.unlink(missing_ok=True)

def test_date_grouping_dialects():
    from sqlalchemy import column, DateTime, select
    from sqlalchemy.dialects import sqlite, postgresql, mysql, oracle
    from tenant_reports import date_grain
    for dialect,expected in [(sqlite.dialect(),"strftime"),(postgresql.dialect(),"date_trunc"),
                             (mysql.dialect(),"date_format"),(oracle.dialect(),"trunc")]:
        sql=str(select(date_grain(column("issued_at",DateTime()),"month",dialect.name))
                .compile(dialect=dialect))
        assert expected in sql.lower()
