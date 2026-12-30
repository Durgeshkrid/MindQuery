from test_app import client
from public_research import parse_bing_rss, parse_ddg, research_enabled

def test_search_parsers():
    rss = "<rss><channel><item><title>Example</title><link>https://example.org/a</link><description>Useful information</description></item></channel></rss>"
    assert parse_bing_rss(rss)[0]["description"] == "Useful information"
    html = '<div class="result"><a class="result__a" href="https://example.org/a">Example</a><div class="result__snippet">Useful information</div></div>'
    assert parse_ddg(html)[0]["url"] == "https://example.org/a"

def test_public_web_endpoint(client, monkeypatch):
    import product_assistant as p
    monkeypatch.delenv("PUBLIC_WEB_RESEARCH_ENABLED", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    async def search(q, attempts=None):
        return [{"title":"Example", "url":"https://example.org/a", "description":"Useful information"}]
    monkeypatch.setattr(p, "search_public", search)
    assert client.get("/v2/public-settings").json()["web_research_enabled"]
    response = client.post("/v2/assistant", json={"mode":"web", "question":"Example information"})
    assert response.status_code == 200
    assert response.json()["answer"] == "Useful information"
    monkeypatch.setenv("PUBLIC_WEB_RESEARCH_ENABLED", "false")
    assert client.post("/v2/assistant", json={"mode":"web", "question":"Example information"}).status_code == 400

def test_groq_precedes_other_search(client, monkeypatch):
    import product_assistant as p
    async def groq(q, attempts=None):
        return {"answer":"A current answer", "sources":[{"title":"Example", "url":"https://example.org"}],
                "search_provider":"groq"}
    async def unexpected(q, attempts=None):
        raise AssertionError("Fallback should not run")
    monkeypatch.setattr(p, "search_groq", groq)
    monkeypatch.setattr(p, "search_public", unexpected)
    monkeypatch.delenv("PUBLIC_WEB_RESEARCH_ENABLED", raising=False)
    response = client.post("/v2/assistant", json={"mode":"web", "question":"Example information"})
    assert response.status_code == 200
    assert response.json()["search_provider"] == "groq"

def test_groq_request_and_failure(monkeypatch):
    import asyncio
    import httpx
    import public_research as p
    original = httpx.AsyncClient
    calls = []
    def handle(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(200, json={"choices":[{"message":{"content":"Answer https://example.org/article"}}]})
        return httpx.Response(429)
    monkeypatch.setattr(p.httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handle), **kw))
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    result = asyncio.run(p.search_groq("Example question"))
    assert result["sources"][0]["url"] == "https://example.org/article"
    import json
    assert json.loads(calls[0].content)["tools"] == [{"type":"browser_search"}]
    assert asyncio.run(p.search_groq("Example question")) is None

