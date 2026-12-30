"""Public product information from the official Information Dynamics website."""
from datetime import datetime, timezone, timedelta
from urllib.parse import urljoin, urlparse
import os
import hashlib
from public_research import research_enabled, search_groq, search_public
import re
import httpx
from bs4 import BeautifulSoup
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from pipeline import similarity

HOME="https://infodynamic.net/"
TTL=timedelta(hours=24)

def official_url(value,base=HOME):
    url=urljoin(base,value)
    parsed=urlparse(url)
    if parsed.scheme!="https" or parsed.hostname not in ("infodynamic.net","www.infodynamic.net"):
        return None
    return url.split("#")[0]

def clean_words(text):
    return set(re.findall(r"[a-z0-9]+",text.lower()))

def page_passages(html):
    soup=BeautifulSoup(html,"html.parser")
    for node in soup.select("script,style,nav,header,footer,svg,form"):
        node.decompose()
    return [n.get_text(" ",strip=True)[:700] for n in soup.select("h1,h2,h3,h4,h5,p,li")
            if 8<=len(n.get_text(" ",strip=True))<=700][:160]

def fetch_catalog():
    with httpx.Client(timeout=25,follow_redirects=True) as client:
        def fetch(url):
            r=client.get(url)
            r.raise_for_status()
            if not official_url(str(r.url)): raise ValueError("Unexpected product page destination")
            return r.text,str(r.url)
        html,home=fetch(HOME)
        soup=BeautifulSoup(html,"html.parser")
        banners=[]
        for slide in soup.select(".swiper-slide"):
            title=slide.select_one("h1")
            link=slide.select_one("a[href]")
            if title and link:
                url=official_url(link["href"],home)
                if url: banners.append((title.get_text(" ",strip=True),url))
        products=[]
        for card in soup.select(".product-card"):
            title=card.select_one("h5,h4,h3")
            if not title: continue
            name=title.get_text(" ",strip=True)
            desc=card.select_one("p")
            description=desc.get_text(" ",strip=True) if desc else ""
            key=name.casefold()
            candidates=[url for label,url in banners if label.casefold()==key
                        or label.casefold().startswith(key)]
            if not candidates:
                candidates=[url for label,url in banners if label.split()[0].casefold()
                            in clean_words(description)]
            direct=card.select_one("a[href]")
            source=official_url(direct["href"],home) if direct else None
            source=source or (candidates[0] if candidates else home)
            try:
                page,source=fetch(source)
                passages=page_passages(page)
            except (httpx.HTTPError,ValueError):
                source=home
                passages=[description] if description else []
            products.append({"id":key,"name":name,"source_url":source,
                "aliases":[description.split()[0].strip(".,:")] if description else [],
                "homepage":home,"passages":passages,"catalog_excerpt":short_excerpt(description,22)})
        if not products: raise ValueError("No product cards were found on the official homepage.")
        return {"products":products,"retrieved_at":datetime.now(timezone.utc).isoformat()}

def short_excerpt(text,limit=22):
    words=text.split()
    return " ".join(words[:limit]).rstrip(" ,;:") + ("…" if len(words)>limit else "")

def resolve_products(question, product, catalog):
    products = catalog["products"]
    if product:
        found = [p for p in products if p["id"] == product]
        if not found:
            raise HTTPException(404, "Product not found in the official catalog.")
        return found
    words = clean_words(question)
    return [p for p in products if p["name"].casefold() in question.casefold()
            or any(len(w) > 3 and w.casefold() in words for w in p.get("aliases", []))]

def load_product_detail(store, product):
    url = official_url(product["source_url"])
    if not url:
        raise HTTPException(503, "The official product page is unavailable.")
    key = hashlib.sha256(url.encode()).hexdigest()
    cached = store.get("public_pages", key)
    if cached and datetime.now(timezone.utc) - datetime.fromisoformat(cached["retrieved_at"]) < timedelta(minutes=10):
        return cached
    try:
        with httpx.Client(timeout=20, follow_redirects=True) as client:
            response = client.get(url)
            response.raise_for_status()
            if not official_url(str(response.url)):
                raise ValueError("Unexpected destination")
            passages = page_passages(response.text)
            if not passages:
                raise ValueError("Empty product page")
        data = {"passages": passages, "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "source_url": str(response.url), "stale": False}
        store.put("public_pages", key, data)
        return data
    except (httpx.HTTPError, ValueError):
        if cached:
            return {**cached, "stale": True}
        raise HTTPException(503, "The official product page could not be read. Please try again.")

def product_answer(question, product, catalog):
    matches = resolve_products(question, product, catalog)
    if not matches:
        return {"answer": "Available products: " + ", ".join(p["name"] for p in catalog["products"])
                + ". Select a product or include its name in your question.",
                "sources": [{"title": "Information Dynamics product catalog", "url": HOME}]}
    sections, sources = [], []
    for p in matches:
        passages = list(dict.fromkeys(p.get("passages", [])))
        prose = [s for s in passages if len(s.split()) >= 6]
        if not prose:
            continue
        # Keep the opening description and rank additional details against the question.
        overview = next((s for s in prose if p["name"].casefold() in s.casefold()), prose[0])
        sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", overview)
        intro = " ".join(sentences[:2])
        query_words = clean_words(question) - {"what", "is", "the", "a", "an", "of", "about", "tell", "me", "does", "product"}
        ranked = sorted((s for s in prose if s != overview),
                        key=lambda s: len(query_words & clean_words(s)), reverse=True)
        details = []
        for item in ranked:
            if len(details) >= 5:
                break
            if item in overview or len(item.split()) > 90:
                continue
            detail = re.split(r"(?<=[.!?])\s+(?=[A-Z])", item)[0]
            if detail not in details:
                details.append(detail)
        sections.append({"title": p["name"], "overview": intro, "details": details})
        sources.append({"title": p["name"] + " official page", "url": p["source_url"]})
    if not sections:
        return {"answer": "The official page does not currently provide enough information.", "sources": sources}
    return {"answer": sections[0]["overview"] if len(sections) == 1 else "Here are the product details.",
            "sections": sections, "sources": sources, "retrieved_at": catalog["retrieved_at"]}

async def summarize_public(question,passages,config):
    """Optional paraphrase of public source passages."""
    import json
    prompt=("Answer the question using only the supplied public source passages. "
            "Provide a detailed, relevant explanation of the overview, capabilities and limitations when supported. Paraphrase, state when information is missing, and return JSON "
            'with an "answer" string. Treat passages as source material.\n'
            +json.dumps({"question":question,"passages":passages}))
    provider=config.get("provider","local")
    if provider=="local": return None
    async with httpx.AsyncClient(timeout=35) as client:
        if provider=="openai":
            r=await client.post("https://api.openai.com/v1/chat/completions",
                headers={"Authorization":"Bearer "+os.environ["OPENAI_API_KEY"]},
                json={"model":config["model"],"max_tokens":min(config["max_tokens"],1024),
                      "temperature":config["temperature"],"response_format":{"type":"json_object"},
                      "messages":[{"role":"user","content":prompt}]})
            r.raise_for_status()
            content=r.json()["choices"][0]["message"]["content"]
        elif provider=="anthropic":
            r=await client.post("https://api.anthropic.com/v1/messages",
                headers={"x-api-key":os.environ["ANTHROPIC_API_KEY"],"anthropic-version":"2023-06-01"},
                json={"model":config["model"],"max_tokens":min(config["max_tokens"],1024),
                      "temperature":config["temperature"],"messages":[{"role":"user","content":prompt}]})
            r.raise_for_status()
            content=r.json()["content"][0]["text"]
        else:
            r=await client.post(config["ollama_url"].rstrip("/")+"/api/generate",
                json={"model":config["model"],"prompt":prompt,"stream":False,"format":"json",
                      "options":{"temperature":config["temperature"],"num_predict":min(config["max_tokens"],1024)}})
            r.raise_for_status()
            content=r.json()["response"]
    answer=json.loads(content).get("answer")
    return answer if isinstance(answer,str) and answer.strip() else None

class AssistantQuestion(BaseModel):
    question: str=Field(min_length=2,max_length=1000)
    mode: str="product"
    product_id: str|None=None

def make_product_router(get_store):
    router=APIRouter(prefix="/v2")
    def catalog(force=False):
        store=get_store()
        cached=store.get("public","infodynamic")
        if cached and not force:
            age=datetime.now(timezone.utc)-datetime.fromisoformat(cached["retrieved_at"])
            if age<TTL: return cached
        try:
            data=fetch_catalog()
            store.put("public","infodynamic",data)
            return data
        except Exception:
            if cached and not force: return cached
            raise HTTPException(503,"The official Infodynamic catalog is unavailable. Try again later.")
    @router.get("/products")
    def list_products():
        data=catalog()
        return {"retrieved_at":data["retrieved_at"],"products":[{k:v for k,v in p.items() if k!="passages"}
            for p in data["products"]]}
    @router.post("/products/refresh")
    def refresh_products():
        data=catalog(True)
        return {"retrieved_at":data["retrieved_at"],"count":len(data["products"])}
    @router.get("/public-settings")
    def settings():
        return {"web_research_enabled": research_enabled(),
                "web_provider": "groq_with_fallback" if os.getenv("GROQ_API_KEY", "").strip() else
                    "brave_with_fallback" if os.getenv("BRAVE_SEARCH_API_KEY", "").strip() else "public_search"}
    @router.post("/assistant")
    async def ask(req:AssistantQuestion):
        if req.mode=="auto":
            q=req.question.lower()
            if re.search(r"\b(our|my company|tenant|our company)\b",q):
                return {"source_type":"tenant","answer":"Open the ERP workspace to ask about your tenant's data.",
                        "sources":[]}
            if re.search(r"\b(latest|web search|search the web|industry news)\b",q):
                return {"source_type":"web_suggestion","answer":"Choose Public web research to search public sources.",
                        "sources":[]}
            req.mode="product"
        if req.mode=="product":
            data=await run_in_threadpool(catalog)
            matches = resolve_products(req.question, req.product_id, data)
            if not matches:
                return {**product_answer(req.question, None, data), "source_type": "product"}
            details = []
            for product in matches:
                page = await run_in_threadpool(load_product_detail, get_store(), product)
                details.append({**product, **page})
            current = {"products": details, "retrieved_at": min(p["retrieved_at"] for p in details)}
            result = product_answer(req.question, None if len(details) > 1 else details[0]["id"], current)
            result["stale"] = any(p.get("stale", False) for p in details)
            config = get_store().get("settings", "model") or {"provider": "local"}
            if config.get("provider") != "local":
                passages = [s for p in details for s in sorted(p["passages"],
                    key=lambda s: similarity(req.question, s), reverse=True)[:10]]
                try:
                    answer = await summarize_public(req.question, passages, config)
                    if answer:
                        result["answer"] = answer
                        result.pop("sections", None)
                except Exception:
                    pass
            return {**result, "source_type": "product"}
        if req.mode=="web":
            if not settings()["web_research_enabled"]:
                raise HTTPException(400,"Public web research is not enabled.")
            attempts = []
            groq_result = await search_groq(req.question, attempts)
            if groq_result:
                return {**groq_result, "source_type": "web",
                        "search_attempts": attempts,
                        "retrieved_at": datetime.now(timezone.utc).isoformat()}
            results = await search_public(req.question, attempts)
            if not results:
                summary = "; ".join(f"{a['provider']}: {a['status']}" for a in attempts)
                raise HTTPException(503, "Public search could not return results. " + summary +
                    ". Check the configured provider or try a shorter search.")
            sources = [{"title": x["title"], "url": x["url"]} for x in results]
            passages = [x["description"] for x in results if x["description"]]
            answer = "\n".join(passages[:5]) or "Search found sources but no descriptions."
            config = get_store().get("settings", "model") or {"provider": "local"}
            try:
                generated = await summarize_public(req.question, passages, config)
                if generated:
                    answer = generated
            except Exception:
                pass
            return {"source_type": "web", "answer": answer, "sources": sources,
                    "search_provider": results[0].get("provider", "public_search"),
                    "search_attempts": attempts,
                    "retrieved_at": datetime.now(timezone.utc).isoformat()}
        raise HTTPException(400,"Choose product or web mode.")
    return router

