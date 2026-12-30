import pytest
from fastapi.testclient import TestClient
import main
from pipeline import EXAMPLES, period
from store import Store
from datetime import datetime
from pathlib import Path
from uuid import uuid4

@pytest.fixture
def client(monkeypatch):
    path=Path.cwd()/f"test-state-{uuid4()}.db"
    monkeypatch.setattr(main,"store",Store(path))
    try:
        with TestClient(main.app) as c:
            yield c
    finally:
        path.unlink(missing_ok=True)

def test_reports_and_roles(client):
    workspace=client.get("/workspace").json()
    for role, reports in workspace["roles"].items():
        for report in reports:
            response=client.post("/query",json={"role":role,"question":EXAMPLES[report][0]})
            assert response.status_code==200, response.text
            body=response.json()
            assert body["report"]==report
            assert body["row_count"]==len(body["rows"])
            assert body["schema_link"]["resolved_tables"]
    assert client.post("/query",json={"role":"Sales","question":"Delete orders"}).status_code==422
    assert client.post("/query",json={"role":"Unknown","question":"Top products by revenue"}).status_code==400

def test_admin_persistence(client):
    assert len(client.get("/admin/schema").json())>=20
    col=client.get("/admin/schema").json()[0]["id"]
    assert client.put("/admin/schema/"+col,json={"description":"Business field","sensitive":True}).status_code==200
    assert client.get("/admin/schema").json()[0]["description"]=="Business field"
    created=client.post("/admin/examples",json={"question":"Rank our products","report":"product_revenue"}).json()
    key=created["id"]
    assert client.put("/admin/examples/"+key,json={"question":"Rank our products by revenue","report":"product_revenue"}).status_code==200
    assert client.delete("/admin/examples/"+key).status_code==200
    assert client.put("/admin/guardrails",json={"max_rows":3}).status_code==200
    result=client.post("/query",json={"role":"Sales","question":"Top products by revenue"}).json()
    assert result["row_count"]==3
    logs=client.get("/admin/logs").json()
    assert logs[0]["status"]=="success"
    assert "question" in client.get("/admin/logs/export").text
    assert client.get("/admin/config").json()["dialect"]=="sqlite"
    assert client.put("/admin/profile",json={"name":"missing"}).status_code==400
    assert client.get("/admin/roles").status_code==200
    assert client.put("/admin/roles",json={"roles":{"Analyst":["product_revenue"]}}).status_code==200
    assert "Analyst" in client.get("/workspace").json()["roles"]

def test_clarification_and_followup(client):
    assert client.post("/query",json={"role":"Sales","question":"Show revenue"}).status_code==409
    r=client.post("/query",json={"role":"Sales","question":"last quarter",
        "previous_question":"Top products by revenue"}).json()
    assert r["report"]=="product_revenue"
    assert r["row_count"]>0

def test_period_boundaries():
    assert period("last quarter",datetime(2026,1,10))==(datetime(2025,10,1),datetime(2026,1,1))
    assert period("last month",datetime(2026,3,31))==(datetime(2026,2,1),datetime(2026,3,1))

def test_oracle_report_compilation():
    from sqlalchemy.dialects import oracle
    from reports import REPORTS
    _,reports=main.database("demo")
    for report in REPORTS:
        sql=str(reports.statement(report,datetime(2026,1,1),datetime(2026,4,1),10)
                .compile(dialect=oracle.dialect(),compile_kwargs={"literal_binds":True}))
        assert "FETCH FIRST" in sql.upper()

def test_configured_database_is_used(client):
    import shutil
    import sqlite3
    from contextlib import closing
    from seed_db import ROOT
    path=Path.cwd()/f"external-test-{uuid4()}.db"
    shutil.copyfile(ROOT/"commerce.db",path)
    try:
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("UPDATE products SET name = 'External ' || name")
            conn.commit()
        config={"driver":"sqlite","database":str(path),
                "mapping":client.get("/admin/connection-template").json(),"activate":True}
        assert client.post("/admin/connections/test",json=config).status_code==200
        response=client.put("/admin/connections/external",json=config)
        assert response.status_code==200, response.text
        assert client.get("/admin/connections").json()["active"]=="external"
        result=client.post("/query",json={"role":"Sales","question":"Top 1 products by revenue"}).json()
        assert result["rows"][0]["product"].startswith("External ")
        assert client.put("/admin/connections/broken",json={**config,"database":"missing.db"}).status_code==400
        assert client.get("/admin/connections").json()["active"]=="external"
    finally:
        for engine in main.engines:
            engine.dispose()
        main.engines.clear()
        main.database.cache_clear()
        path.unlink(missing_ok=True)
