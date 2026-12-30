from contextlib import closing
from pathlib import Path
from uuid import uuid4
import sqlite3
from test_app import client
from tenant_store import TenantStore
from store import Store
import main

def test_tenant_workflow_and_persistence(client):
    path=Path.cwd()/f"tenant-test-{uuid4()}.db"
    try:
        with closing(sqlite3.connect(path)) as c:
            c.executescript("""
              CREATE TABLE invoices (id INTEGER PRIMARY KEY, region TEXT, amount NUMERIC);
              INSERT INTO invoices VALUES (1,'West',100),(2,'West',50),(3,'East',25);
              CREATE VIEW invoice_view AS SELECT id,region,amount FROM invoices;
            """)
        tenant=client.post("/v2/tenants",json={"name":"Acme"}).json()
        tid=tenant["id"]
        p=f"/v2/tenants/{tid}"
        assert tenant["active_connection_id"] is None
        config={"name":"ERP","driver":"sqlite","database":str(path)}
        test=client.post(p+"/connections/test",json=config)
        assert test.status_code==200 and test.json()["connected"]
        connection=client.post(p+"/connections",json=config).json()
        cid=connection["id"]
        discovered=client.get(p+f"/connections/{cid}/discover").json()["objects"]
        assert {o["kind"] for o in discovered}=={"table","view"}
        view=next(o for o in discovered if o["kind"]=="view")
        assert "columns" not in view
        detail=client.get(p+f"/connections/{cid}/object-details",params={"name":view["name"],"kind":"view"})
        assert detail.status_code==200 and detail.json()["columns"][0]["name"]=="id"
        saved=client.put(p+"/objects",json={"connection_id":cid,"name":view["name"],"kind":"view"}).json()
        oid=saved["id"]
        columns=[{**col,"alias":col["name"].title(),"notes":"Business note","included":True}
                 for col in saved["columns"]]
        assert client.put(p+f"/objects/{oid}/columns",json=columns).status_code==200
        role=client.post(p+"/roles",json={"name":"Finance","objects":{oid:["region","amount"]}}).json()
        query={"name":"Revenue by region","question":"Show invoice amount by region","role_id":role["id"],
               "connection_id":cid,"definition":{"type":"builder","root":oid,"fields":[
                 {"object_id":oid,"column":"region","aggregation":"none","alias":"region"},
                 {"object_id":oid,"column":"amount","aggregation":"sum","alias":"revenue"}],
                 "joins":[],"filters":[],"order_by":"region","limit":100}}
        response=client.post(p+"/queries",json=query)
        assert response.status_code==201,response.text
        qid=response.json()["id"]
        assert client.post(p+f"/queries/{qid}/test").status_code==401
        assert client.put(p+"/active-connection",json={"connection_id":cid}).status_code==200
        user=client.post(p+"/users",json={"name":"Tenant Test User","email":"tenant-test@example.com",
            "mobile":"+971501234567","status":"active","role_ids":[role["id"]]}).json()
        from auth_service import AuthStore
        token=AuthStore(main.store).create_session(tid,user["id"])
        AuthStore(main.store).select_role(AuthStore(main.store).session(token)["id"],role["id"])
        assert client.post(p+"/chat",json={"role_id":role["id"],"question":query["question"]}).status_code==401
        result=client.post(p+"/chat",json={"role_id":role["id"],"question":query["question"]},
                           headers={"Authorization":f"Bearer {token}"})
        assert result.status_code==200,result.text
        assert result.json()["rows"]==[{"region":"East","revenue":25},{"region":"West","revenue":150}]
        assert client.post(p+f"/queries/{qid}/test",headers={"Authorization":f"Bearer {token}"}).status_code==200
        assert len(client.get(p+"/logs").json())==1
        other=client.post("/v2/tenants",json={"name":"Other"}).json()["id"]
        assert client.get(f"/v2/tenants/{other}/objects").json()==[]
        assert client.post(f"/v2/tenants/{other}/chat",json={"role_id":role["id"],"question":"Revenue"}).status_code==401
        # Reopen the state store to verify persisted configuration.
        reopened=TenantStore(Store(main.store.path))
        assert reopened.tenant(tid)["active_connection_id"]==cid
        assert reopened.get(tid,"queries",qid)["role_id"]==role["id"]
        assert reopened.get(tid,"objects",oid)["columns"][0]["notes"]=="Business note"
    finally:
        path.unlink(missing_ok=True)

def test_legacy_workspace_migrated(client):
    p="/v2/tenants/default"
    roles=client.get(p+"/roles").json()
    assert any(r["name"]=="Sales" for r in roles)
    role=next(r for r in roles if r["name"]=="Sales")
    queries=client.get(p+"/queries",params={"role_id":role["id"]}).json()
    q=next(q for q in queries if q["question"]=="Top products by revenue")
    user=client.post(p+"/users",json={"name":"Legacy Test User","email":"legacy@example.com",
        "mobile":"+971501234569","role_ids":[role["id"]]}).json()
    from auth_service import AuthStore
    import main
    auth=AuthStore(main.store)
    token=auth.create_session("default",user["id"])
    auth.select_role(auth.session(token)["id"],role["id"])
    r=client.post(p+"/chat",json={"role_id":role["id"],"question":q["question"],"query_id":q["id"]},
        headers={"Authorization":f"Bearer {token}"})
    assert r.status_code==200,r.text
