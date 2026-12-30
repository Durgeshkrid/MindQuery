"""Question classification, example retrieval and report selection."""
from collections import Counter
from datetime import datetime, timedelta
import json
import math
import re
import httpx
from reports import REPORTS

EXAMPLES = {
    "product_revenue": ["Top products by revenue", "Which products generate the most sales revenue?", "Rank products by sales amount"],
    "customer_revenue": ["Top customers by revenue", "Which customers spend the most?", "Rank customers by total sales"],
    "order_status": ["Count orders by status", "How many orders are pending or completed?", "Show order counts grouped by status"],
    "monthly_revenue": ["Show monthly sales revenue", "What is the revenue trend by month?", "Total sales revenue each month"],
    "recent_orders": ["List recent orders", "Show the latest customer orders", "What orders were placed most recently?"],
    "average_order": ["Average order value by region", "What is the mean order total per region?", "Compare regional average order values"],
    "stock": ["Show inventory on hand", "List stock quantities by product", "How many units are in inventory?"],
    "low_stock": ["Show low stock products", "Which products are below the stock threshold?", "List products with low inventory"],
    "supplier_spend": ["Purchase spending by supplier", "Which suppliers have the highest procurement spend?", "Rank suppliers by purchase order value"],
    "purchase_monthly": ["Monthly purchase spending", "Show procurement spend by month", "What is the monthly purchase order total?"],
    "outstanding": ["Show outstanding order balances", "Which customer orders remain unpaid?", "List orders with an unpaid balance"],
    "payment_monthly": ["Monthly payments received", "Show cash collections by month", "What is the monthly payment total?"],
}

STOP = set("the a an is are by for of to show list what which me how were in on and total".split())
ALIASES = {"products":"product","customers":"customer","orders":"order","suppliers":"supplier",
           "monthly":"month","payments":"payment","purchases":"purchase","regions":"region",
           "procurement":"purchase","spending":"spend","collections":"payment"}
def tokens(s):
    return Counter(ALIASES.get(w,w) for w in re.findall(r"[a-z0-9]+", s.lower()) if w not in STOP)

def similarity(a,b):
    x,y=tokens(a),tokens(b)
    return sum(v*y[k] for k,v in x.items()) / max(1, math.sqrt(sum(v*v for v in x.values())*sum(v*v for v in y.values())))

def retrieve(question, examples, allowed):
    return sorted((e for e in examples if e["report"] in allowed),
                  key=lambda e: similarity(question,e["question"]), reverse=True)

def period(question, now=None):
    now = now or datetime.now()
    today = now.replace(hour=0,minute=0,second=0,microsecond=0)
    month = today.replace(day=1)
    q = question.lower()
    if "last quarter" in q or "previous quarter" in q:
        current = month.replace(month=((month.month-1)//3)*3+1)
        prev = (current-timedelta(days=1)).replace(day=1)
        prev = prev.replace(month=((prev.month-1)//3)*3+1)
        return prev,current
    if "last month" in q or "previous month" in q:
        return (month-timedelta(days=1)).replace(day=1),month
    if "this year" in q:
        return today.replace(month=1,day=1),today+timedelta(days=1)
    if "last year" in q:
        return today.replace(year=today.year-1,month=1,day=1),today.replace(month=1,day=1)
    if "this month" in q:
        return month,today+timedelta(days=1)
    return None,None

def classify(question, examples, allowed):
    if re.search(r"\b(delete|drop|update|insert|truncate|alter|create)\b",question,re.I):
        return {"query_type":"UNSUPPORTED","report":None,"examples":[],"score":0}
    ranked = retrieve(question, examples, allowed)
    score = similarity(question,ranked[0]["question"]) if ranked else 0
    if not ranked or score < 0.18:
        return {"query_type":"UNSUPPORTED","report":None,"examples":[],"score":score}
    report = ranked[0]["report"]
    return {"query_type":REPORTS[report][1],"report":report,"examples":ranked[:5],"score":score}

async def select_with_model(question, candidates, config, descriptions=None, context=None):
    """Optional model selection from the configured report catalog."""
    provider = config["provider"]
    if provider == "local":
        return candidates[0]
    import os
    catalog = {k:(descriptions[k] if descriptions else REPORTS[k][0]) for k in candidates}
    prompt = ("Select the best report for the question. Return only JSON with a report key "
              "whose value is one of the catalog keys, or null if none fits.\n"
              + json.dumps({"catalog":catalog,"question":question,"workspace":context or []}))
    model = config["model"]
    async with httpx.AsyncClient(timeout=30) as client:
        if provider == "openai":
            key = os.environ["OPENAI_API_KEY"]
            r = await client.post("https://api.openai.com/v1/chat/completions",
                headers={"Authorization":f"Bearer {key}"},
                json={"model":model,"temperature":config["temperature"],"max_tokens":config["max_tokens"],
                      "messages":[{"role":"user","content":prompt}],"response_format":{"type":"json_object"}})
            r.raise_for_status()
            content = r.json()["choices"][0]["message"]["content"]
        elif provider == "anthropic":
            key = os.environ["ANTHROPIC_API_KEY"]
            r = await client.post("https://api.anthropic.com/v1/messages",
                headers={"x-api-key":key,"anthropic-version":"2023-06-01"},
                json={"model":model,"temperature":config["temperature"],"max_tokens":config["max_tokens"],
                      "messages":[{"role":"user","content":prompt}]})
            r.raise_for_status()
            content = r.json()["content"][0]["text"]
        else:
            r = await client.post(config["ollama_url"].rstrip("/")+"/api/generate",
                json={"model":model,"prompt":prompt,"stream":False,"format":"json",
                      "options":{"temperature":config["temperature"],"num_predict":config["max_tokens"]}})
            r.raise_for_status()
            content = r.json()["response"]
    result = json.loads(content).get("report")
    if result not in candidates:
        raise ValueError("No matching report")
    return result
