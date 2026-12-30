"""Public search providers for user-initiated research."""
import re
import os
from urllib.parse import urlparse, parse_qs, urljoin
from xml.etree import ElementTree
import httpx
from bs4 import BeautifulSoup

def plain(value):
    return BeautifulSoup(value or "", "html.parser").get_text(" ", strip=True)

def valid_url(url):
    return urlparse(url).scheme in ("http", "https") and bool(urlparse(url).hostname)

def parse_bing_rss(body):
    root = ElementTree.fromstring(body)
    return [{"title": plain(i.findtext("title")), "url": i.findtext("link") or "",
             "description": plain(i.findtext("description"))}
            for i in root.findall(".//item") if valid_url(i.findtext("link") or "")][:5]

def parse_ddg(body):
    soup = BeautifulSoup(body, "html.parser")
    results = []
    for item in soup.select(".result"):
        a, snippet = item.select_one("a.result__a"), item.select_one(".result__snippet")
        if not a:
            continue
        url = urljoin("https://duckduckgo.com", a.get("href", ""))
        url = parse_qs(urlparse(url).query).get("uddg", [url])[0]
        if valid_url(url):
            results.append({"title": a.get_text(" ", strip=True), "url": url,
                            "description": snippet.get_text(" ", strip=True) if snippet else ""})
    return results[:5]

def relevant_results(results, query):
    stop = {"what", "which", "where", "when", "how", "does", "the", "and", "for",
            "with", "about", "from", "give", "latest", "information", "search", "web",
            "please", "are", "is", "of", "to", "in", "a", "an", "on"}
    terms = set(re.findall(r"[a-z0-9]+", query.lower())) - stop
    if not terms:
        return []
    def matches(item):
        words = set(re.findall(r"[a-z0-9]+", (item["title"] + " " + item["description"]).lower()))
        return len(terms & words) >= min(2, len(terms))
    return [item for item in results if matches(item)]

def research_enabled():
    return os.getenv("PUBLIC_WEB_RESEARCH_ENABLED", "true").lower() not in ("false", "0", "no")

def groq_sources(content):
    """Read source links included in the search answer."""
    links = []
    for match in re.finditer(r"https?://[^\s<>\"\]\)]+", content):
        url = match.group().rstrip(".,;:!?*`")
        if valid_url(url) and url not in links:
            links.append(url)
    return [{"title": urlparse(url).hostname or url, "url": url} for url in links[:8]]

def record_attempt(attempts, provider, status):
    if attempts is not None:
        attempts.append({"provider": provider, "status": status})

def http_failure(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return {401: "credentials rejected", 403: "access denied", 429: "rate limited",
                400: "request or model rejected"}.get(code, f"HTTP {code}")
    if isinstance(exc, httpx.TimeoutException):
        return "timed out"
    return "connection failed"

async def search_groq(query, attempts=None):
    """Use Groq Browser Search when configured. Return None to allow fallback."""
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        record_attempt(attempts, "groq", "not configured")
        return None
    try:
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.post("https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": "Bearer " + key},
                json={"model": os.getenv("GROQ_SEARCH_MODEL", "openai/gpt-oss-20b"),
                      "messages": [{"role": "system", "content":
                          "Use browser search to answer the question with current public information. "
                          "Include the full URLs of the sources used in a Sources section. "
                          "Say when information cannot be verified."},
                          {"role": "user", "content": query}],
                      "tools": [{"type": "browser_search"}], "tool_choice": "required",
                      "temperature": 1, "max_completion_tokens": 2048})
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
        if not isinstance(content, str) or not content.strip():
            record_attempt(attempts, "groq", "empty answer")
            return None
        sources = groq_sources(content)
        if not sources:
            record_attempt(attempts, "groq", "no source URLs returned")
            return None
        record_attempt(attempts, "groq", "success")
        return {"answer": content.strip(), "sources": sources, "search_provider": "groq"}
    except httpx.HTTPError as exc:
        record_attempt(attempts, "groq", http_failure(exc))
        return None
    except (ValueError, KeyError, IndexError, TypeError):
        record_attempt(attempts, "groq", "unexpected response format")
        return None

async def search_public(query, attempts=None):
    async with httpx.AsyncClient(timeout=15, follow_redirects=True,
                                 headers={"User-Agent": "Mozilla/5.0 QueryMind/1.0"}) as client:
        key = os.getenv("BRAVE_SEARCH_API_KEY", "").strip()
        if key:
            try:
                r = await client.get("https://api.search.brave.com/res/v1/web/search",
                    headers={"X-Subscription-Token": key, "Accept": "application/json"},
                    params={"q": query, "count": 5})
                r.raise_for_status()
                results = [{"title": plain(x.get("title")), "url": x["url"],
                            "description": plain(x.get("description"))}
                           for x in r.json().get("web", {}).get("results", [])
                           if valid_url(x.get("url", ""))]
                if results:
                    record_attempt(attempts, "brave", "success")
                    return [{**item, "provider": "brave"} for item in results[:5]]
                record_attempt(attempts, "brave", "no results")
            except httpx.HTTPError as exc:
                record_attempt(attempts, "brave", http_failure(exc))
            except (ValueError, KeyError, TypeError, AttributeError):
                record_attempt(attempts, "brave", "unexpected response format")
        else:
            record_attempt(attempts, "brave", "not configured")
        for provider, url, params, parser in [
            ("bing_rss", "https://www.bing.com/search", {"q": query, "format": "rss"}, parse_bing_rss),
            ("duckduckgo", "https://html.duckduckgo.com/html/", {"q": query}, parse_ddg),
        ]:
            try:
                r = await client.get(url, params=params)
                r.raise_for_status()
                results = parser(r.text)
                results = relevant_results(results, query)
                if results:
                    record_attempt(attempts, provider, "success")
                    return [{**item, "provider": provider} for item in results]
                record_attempt(attempts, provider, "no relevant results")
            except httpx.HTTPError as exc:
                record_attempt(attempts, provider, http_failure(exc))
            except (ValueError, ElementTree.ParseError):
                record_attempt(attempts, provider, "unexpected response format")
    return []
