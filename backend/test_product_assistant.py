from test_app import client
from product_assistant import official_url, page_passages, product_answer, HOME
from datetime import datetime, timezone

def fixture_catalog():
    return {"retrieved_at":datetime.now(timezone.utc).isoformat(),"products":[
        {"id":"sample","name":"Sample","aliases":["Sample"],"source_url":HOME+"sample.html",
         "passages":["Sample provides inventory reporting for warehouse operations."]}]}

def test_official_catalog_and_answers(client,monkeypatch):
    import product_assistant as p
    monkeypatch.setattr(p,"fetch_catalog",fixture_catalog)
    monkeypatch.setattr(p,"load_product_detail",lambda store, product: {
        "passages": product["passages"], "source_url": product["source_url"],
        "retrieved_at": datetime.now(timezone.utc).isoformat(), "stale": False})
    catalog=client.get("/v2/products")
    assert catalog.status_code==200
    assert catalog.json()["products"][0]["id"]=="sample"
    assert "passages" not in catalog.json()["products"][0]
    response=client.post("/v2/assistant",json={"mode":"product","product_id":"sample",
                                              "question":"Explain Sample inventory"})
    assert response.status_code==200
    assert response.json()["sources"][0]["url"]==HOME+"sample.html"
    assert client.post("/v2/products/refresh").status_code==200
    route=client.post("/v2/assistant",json={"mode":"auto","question":"Show our invoices"})
    assert route.json()["source_type"]=="tenant"

def test_official_page_handling():
    assert official_url("https://other.example/product") is None
    assert official_url("/product.html")==HOME+"product.html"
    assert page_passages("<nav>Menu</nav><p>Inventory reporting for warehouse operations.</p>")==[
        "Inventory reporting for warehouse operations."]
