# Sthan Backend Crawl Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the backend crawl/extraction/serving pipeline for Sthan's
Bangalore launch — search, fetch, LLM-extract, geocode-by-dictionary, cache,
and serve news/protest/traffic/event pins as JSON. No frontend in this plan.

**Architecture:** FastAPI app + Supabase (Postgres) + APScheduler cron job,
following the two validated source/extraction paths from the design spec:
Path A (news/protest/traffic via Serper's `/news` endpoint, single-item
extraction) and Path B (events via Serper's generic `/search` endpoint,
list-mode extraction). Both paths share dedup, geocode-by-dictionary, and
write to one `city_events` table. Serving is a single cached-read endpoint —
no crawl-on-request.

**Tech Stack:** Python 3.11+, FastAPI, `requests`, `trafilatura` (article
text extraction), `anthropic` (Claude Haiku 4.5), `supabase-py`,
`apscheduler`, `pytest` + `unittest.mock`.

## Global Constraints

- No login/auth for end users — this plan has no user-facing auth surface
  (the points/anonymous-auth ledger is frontend-plan scope, not here).
- Extraction never raises on malformed LLM output — always falls back to
  `None`/empty, per spec (`engine/narrator.py`'s graceful-fallback pattern
  in Uncover Roads is the reference behavior).
- No crawl-on-request — `GET /city-feed` only ever reads cached rows.
- Real API keys live in `.env` (gitignored) — never hardcoded, never logged.
- Neighborhood matching is a dictionary/exact-name lookup against a seeded
  gazetteer — no geocoding API calls anywhere in this pipeline.

---

## File Structure

```
sthan/
  main.py                    # FastAPI app: /health, /city-feed
  requirements.txt
  Procfile
  city/
    __init__.py
    gazetteer.py              # Neighborhood dataclass + loader
    seed/
      bangalore.json          # real Bangalore neighborhood seed data
  crawler/
    __init__.py
    dedupe.py                 # canonical_url, title_similarity, is_duplicate
    search.py                 # SearchResult, search_news, search_web
    fetch.py                  # fetch_article_text
    extract_news.py           # ExtractedNewsItem, extract_news_item
    extract_events.py         # ExtractedEvent, extract_events_list
    pipeline.py                # CrawlSummary, run_crawl_cycle
    scheduler.py                # register_crawl_jobs
  db/
    __init__.py
    supabase_client.py          # get_supabase_client
    schema.sql                   # city_events table (documented, not auto-run)
  tests/
    __init__.py
    test_gazetteer.py
    test_dedupe.py
    test_search.py
    test_fetch.py
    test_extract_news.py
    test_extract_events.py
    test_pipeline.py
    test_serving.py
```

---

### Task 1: Project scaffolding + health check

**Files:**
- Create: `requirements.txt`
- Create: `main.py`
- Create: `Procfile`
- Create: `tests/__init__.py`
- Test: `tests/test_main.py`

**Interfaces:**
- Produces: FastAPI `app` object in `main.py`, `GET /health` route.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_main.py
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_health_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_main.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'main'` (or import error,
since `main.py` doesn't exist yet)

- [ ] **Step 3: Write minimal implementation**

```txt
# requirements.txt
fastapi
uvicorn
requests
python-dotenv
anthropic
supabase
apscheduler
trafilatura
pytest
```

```python
# main.py
from __future__ import annotations
from fastapi import FastAPI

app = FastAPI()


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
```

```
# Procfile
web: uvicorn main:app --host 0.0.0.0 --port $PORT
```

```python
# tests/__init__.py
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pip install -r requirements.txt && pytest tests/test_main.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add requirements.txt main.py Procfile tests/__init__.py tests/test_main.py
git commit -m "Scaffold FastAPI app with health check"
```

---

### Task 2: Neighborhood gazetteer

**Files:**
- Create: `city/__init__.py`
- Create: `city/seed/bangalore.json`
- Create: `city/gazetteer.py`
- Test: `tests/test_gazetteer.py`

**Interfaces:**
- Produces:
  - `city.gazetteer.Neighborhood` dataclass: `id: str, name: str, lat: float, lon: float`
  - `city.gazetteer.load_neighborhoods(city_id: str) -> list[Neighborhood]`
  - `city.gazetteer.neighborhood_names(city_id: str) -> list[str]`
  - `city.gazetteer.find_neighborhood(city_id: str, name: str) -> Neighborhood | None`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_gazetteer.py
from city.gazetteer import load_neighborhoods, neighborhood_names, find_neighborhood


def test_load_neighborhoods_returns_real_bangalore_data():
    neighborhoods = load_neighborhoods("bangalore")
    assert len(neighborhoods) >= 10
    ids = {n.id for n in neighborhoods}
    assert "koramangala" in ids
    assert "hebbal" in ids


def test_neighborhood_names_returns_display_names():
    names = neighborhood_names("bangalore")
    assert "Koramangala" in names
    assert "Hebbal" in names


def test_find_neighborhood_matches_by_name_case_insensitive():
    n = find_neighborhood("bangalore", "koramangala")
    assert n is not None
    assert n.id == "koramangala"
    assert n.lat == 12.9352
    assert n.lon == 77.6245


def test_find_neighborhood_returns_none_for_unknown():
    assert find_neighborhood("bangalore", "Atlantis") is None


def test_load_neighborhoods_unknown_city_raises():
    import pytest
    with pytest.raises(ValueError, match="city_not_found"):
        load_neighborhoods("nowhere")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_gazetteer.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'city'`

- [ ] **Step 3: Write minimal implementation**

```json
// city/seed/bangalore.json
{
  "id": "bangalore",
  "name": "Bangalore",
  "neighborhoods": [
    {"id": "koramangala", "name": "Koramangala", "lat": 12.9352, "lon": 77.6245},
    {"id": "hsr_layout", "name": "HSR Layout", "lat": 12.9121, "lon": 77.6446},
    {"id": "indiranagar", "name": "Indiranagar", "lat": 12.9716, "lon": 77.6412},
    {"id": "whitefield", "name": "Whitefield", "lat": 12.9698, "lon": 77.7500},
    {"id": "jayanagar", "name": "Jayanagar", "lat": 12.9250, "lon": 77.5938},
    {"id": "jp_nagar", "name": "JP Nagar", "lat": 12.9077, "lon": 77.5851},
    {"id": "electronic_city", "name": "Electronic City", "lat": 12.8452, "lon": 77.6602},
    {"id": "marathahalli", "name": "Marathahalli", "lat": 12.9569, "lon": 77.7011},
    {"id": "malleswaram", "name": "Malleswaram", "lat": 13.0068, "lon": 77.5709},
    {"id": "mg_road", "name": "MG Road", "lat": 12.9758, "lon": 77.6045},
    {"id": "hebbal", "name": "Hebbal", "lat": 13.0358, "lon": 77.5970},
    {"id": "yelahanka", "name": "Yelahanka", "lat": 13.1005, "lon": 77.5963},
    {"id": "btm_layout", "name": "BTM Layout", "lat": 12.9166, "lon": 77.6101},
    {"id": "rajajinagar", "name": "Rajajinagar", "lat": 12.9911, "lon": 77.5529},
    {"id": "bannerghatta_road", "name": "Bannerghatta Road", "lat": 12.8845, "lon": 77.5972},
    {"id": "lalbagh", "name": "Lalbagh", "lat": 12.9507, "lon": 77.5848}
  ]
}
```

```python
# city/__init__.py
```

```python
# city/gazetteer.py
from __future__ import annotations
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Neighborhood:
    id: str
    name: str
    lat: float
    lon: float


def _seed_path(city_id: str) -> Path:
    return Path(__file__).parent / "seed" / f"{city_id}.json"


def load_neighborhoods(city_id: str) -> list[Neighborhood]:
    path = _seed_path(city_id)
    if not path.exists():
        raise ValueError(f"city_not_found: {city_id}")
    data = json.loads(path.read_text())
    return [
        Neighborhood(id=n["id"], name=n["name"], lat=n["lat"], lon=n["lon"])
        for n in data["neighborhoods"]
    ]


def neighborhood_names(city_id: str) -> list[str]:
    return [n.name for n in load_neighborhoods(city_id)]


def find_neighborhood(city_id: str, name: str) -> Neighborhood | None:
    target = name.strip().lower()
    for n in load_neighborhoods(city_id):
        if n.name.strip().lower() == target:
            return n
    return None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_gazetteer.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add city/ tests/test_gazetteer.py
git commit -m "Add Bangalore neighborhood gazetteer"
```

---

### Task 3: Dedup module

**Files:**
- Create: `crawler/__init__.py`
- Create: `crawler/dedupe.py`
- Test: `tests/test_dedupe.py`

**Interfaces:**
- Produces:
  - `crawler.dedupe.canonical_url(url: str) -> str`
  - `crawler.dedupe.title_similarity(a: str, b: str) -> float`
  - `crawler.dedupe.is_duplicate(title: str, url: str, seen_urls: set[str], seen_titles: list[str], threshold: float = 0.85) -> bool`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_dedupe.py
from crawler.dedupe import canonical_url, title_similarity, is_duplicate


def test_canonical_url_strips_tracking_params():
    url = "https://example.com/article?utm_source=twitter&id=5"
    assert canonical_url(url) == "https://example.com/article?id=5"


def test_canonical_url_strips_fragment():
    assert canonical_url("https://example.com/a#section") == "https://example.com/a"


def test_canonical_url_leaves_clean_url_unchanged():
    assert canonical_url("https://example.com/a?id=5") == "https://example.com/a?id=5"


def test_title_similarity_identical_is_one():
    assert title_similarity("Bengaluru rally at Lalbagh", "Bengaluru rally at Lalbagh") == 1.0


def test_title_similarity_different_is_low():
    assert title_similarity("Bengaluru rally at Lalbagh", "Hebbal tunnel traffic") < 0.3


def test_title_similarity_near_duplicate_is_high():
    a = "Bengaluru citizens rally at Lalbagh against Parks Act amendment"
    b = "Citizens rally at Lalbagh against Bengaluru Parks Act amendment"
    assert title_similarity(a, b) > 0.7


def test_is_duplicate_true_for_seen_url():
    seen_urls = {"https://example.com/a"}
    assert is_duplicate("New title", "https://example.com/a", seen_urls, []) is True


def test_is_duplicate_true_for_similar_title():
    seen_titles = ["Bengaluru citizens rally at Lalbagh against Parks Act amendment"]
    dup_title = "Citizens rally at Lalbagh against Bengaluru Parks Act amendment"
    assert is_duplicate(dup_title, "https://example.com/b", set(), seen_titles) is True


def test_is_duplicate_false_for_new_item():
    assert is_duplicate("Completely different story", "https://example.com/c", set(), []) is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_dedupe.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'crawler'`

- [ ] **Step 3: Write minimal implementation**

```python
# crawler/__init__.py
```

```python
# crawler/dedupe.py
from __future__ import annotations
from difflib import SequenceMatcher
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

_TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "ref",
}


def canonical_url(url: str) -> str:
    parsed = urlparse(url)
    kept_params = [
        (k, v) for k, v in parse_qsl(parsed.query) if k not in _TRACKING_PARAMS
    ]
    return urlunparse(parsed._replace(query=urlencode(kept_params), fragment=""))


def _normalize_title(title: str) -> str:
    return " ".join(title.lower().split())


def title_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, _normalize_title(a), _normalize_title(b)).ratio()


def is_duplicate(
    title: str,
    url: str,
    seen_urls: set[str],
    seen_titles: list[str],
    threshold: float = 0.85,
) -> bool:
    if canonical_url(url) in seen_urls:
        return True
    return any(title_similarity(title, seen) >= threshold for seen in seen_titles)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_dedupe.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add crawler/__init__.py crawler/dedupe.py tests/test_dedupe.py
git commit -m "Add dedup module (canonical URL + title similarity)"
```

---

### Task 4: Search clients (news + events)

**Files:**
- Create: `crawler/search.py`
- Test: `tests/test_search.py`

**Interfaces:**
- Consumes: none (external Serper.dev API only)
- Produces:
  - `crawler.search.SearchResult` dataclass: `title: str, link: str, snippet: str, date: str | None, source: str | None`
  - `crawler.search.search_news(query: str, api_key: str) -> list[SearchResult]`
  - `crawler.search.search_web(query: str, api_key: str) -> list[SearchResult]`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_search.py
from unittest.mock import patch, MagicMock
from crawler.search import search_news, search_web, SearchResult


@patch("crawler.search.requests.post")
def test_search_news_parses_results(mock_post):
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "news": [
            {
                "title": "Bengaluru citizens rally at Lalbagh",
                "link": "https://example.com/rally",
                "snippet": "Over 100 citizens protested...",
                "date": "2 hours ago",
                "source": "The Hindu",
            }
        ]
    }
    mock_response.raise_for_status.return_value = None
    mock_post.return_value = mock_response

    results = search_news("Bangalore protest", api_key="fake-key")

    assert len(results) == 1
    assert results[0] == SearchResult(
        title="Bengaluru citizens rally at Lalbagh",
        link="https://example.com/rally",
        snippet="Over 100 citizens protested...",
        date="2 hours ago",
        source="The Hindu",
    )
    mock_post.assert_called_once()
    call_kwargs = mock_post.call_args.kwargs
    assert call_kwargs["json"]["q"] == "Bangalore protest"
    assert call_kwargs["headers"]["X-API-KEY"] == "fake-key"


@patch("crawler.search.requests.post")
def test_search_news_empty_results(mock_post):
    mock_response = MagicMock()
    mock_response.json.return_value = {}
    mock_response.raise_for_status.return_value = None
    mock_post.return_value = mock_response

    results = search_news("obscure query", api_key="fake-key")
    assert results == []


@patch("crawler.search.requests.post")
def test_search_web_parses_organic_results(mock_post):
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "organic": [
            {
                "title": "Events Happening Today in Bangalore",
                "link": "https://highape.com/bangalore/dates/today",
                "snippet": "Discover events...",
            }
        ]
    }
    mock_response.raise_for_status.return_value = None
    mock_post.return_value = mock_response

    results = search_web("events in Bangalore today", api_key="fake-key")

    assert len(results) == 1
    assert results[0].title == "Events Happening Today in Bangalore"
    assert results[0].link == "https://highape.com/bangalore/dates/today"
    assert results[0].date is None
    assert results[0].source is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_search.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'crawler.search'`

- [ ] **Step 3: Write minimal implementation**

```python
# crawler/search.py
from __future__ import annotations
from dataclasses import dataclass

import requests

_NEWS_URL = "https://google.serper.dev/news"
_SEARCH_URL = "https://google.serper.dev/search"


@dataclass
class SearchResult:
    title: str
    link: str
    snippet: str
    date: str | None = None
    source: str | None = None


def _post(url: str, query: str, api_key: str) -> dict:
    response = requests.post(
        url,
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        json={"q": query, "gl": "in", "num": 10},
        timeout=15,
    )
    response.raise_for_status()
    return response.json()


def search_news(query: str, api_key: str) -> list[SearchResult]:
    data = _post(_NEWS_URL, query, api_key)
    return [
        SearchResult(
            title=r.get("title", ""),
            link=r.get("link", ""),
            snippet=r.get("snippet", ""),
            date=r.get("date"),
            source=r.get("source"),
        )
        for r in data.get("news", [])
    ]


def search_web(query: str, api_key: str) -> list[SearchResult]:
    data = _post(_SEARCH_URL, query, api_key)
    return [
        SearchResult(
            title=r.get("title", ""),
            link=r.get("link", ""),
            snippet=r.get("snippet", ""),
        )
        for r in data.get("organic", [])
    ]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_search.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add crawler/search.py tests/test_search.py
git commit -m "Add Serper.dev search clients (news + web)"
```

---

### Task 5: Article fetcher

**Files:**
- Create: `crawler/fetch.py`
- Test: `tests/test_fetch.py`

**Interfaces:**
- Produces: `crawler.fetch.fetch_article_text(url: str, timeout: int = 10) -> str | None`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_fetch.py
from unittest.mock import patch, MagicMock
import requests
from crawler.fetch import fetch_article_text


@patch("crawler.fetch.trafilatura.extract")
@patch("crawler.fetch.requests.get")
def test_fetch_article_text_returns_extracted_text(mock_get, mock_extract):
    mock_response = MagicMock()
    mock_response.text = "<html><body><p>Real article content.</p></body></html>"
    mock_response.raise_for_status.return_value = None
    mock_get.return_value = mock_response
    mock_extract.return_value = "Real article content."

    result = fetch_article_text("https://example.com/article")

    assert result == "Real article content."
    mock_get.assert_called_once()
    assert mock_get.call_args.kwargs["timeout"] == 10


@patch("crawler.fetch.requests.get")
def test_fetch_article_text_returns_none_on_http_error(mock_get):
    mock_get.side_effect = requests.RequestException("403 Forbidden")

    result = fetch_article_text("https://example.com/blocked")

    assert result is None


@patch("crawler.fetch.trafilatura.extract")
@patch("crawler.fetch.requests.get")
def test_fetch_article_text_returns_none_when_extraction_empty(mock_get, mock_extract):
    mock_response = MagicMock()
    mock_response.text = "<html></html>"
    mock_response.raise_for_status.return_value = None
    mock_get.return_value = mock_response
    mock_extract.return_value = None

    result = fetch_article_text("https://example.com/empty")

    assert result is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_fetch.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'crawler.fetch'`

- [ ] **Step 3: Write minimal implementation**

```python
# crawler/fetch.py
from __future__ import annotations

import requests
import trafilatura

_USER_AGENT = "Mozilla/5.0 (compatible; SthanBot/0.1; +https://sthan.app)"


def fetch_article_text(url: str, timeout: int = 10) -> str | None:
    try:
        response = requests.get(
            url, headers={"User-Agent": _USER_AGENT}, timeout=timeout
        )
        response.raise_for_status()
    except requests.RequestException:
        return None

    extracted = trafilatura.extract(response.text)
    if not extracted:
        return None
    return extracted
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_fetch.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add crawler/fetch.py tests/test_fetch.py
git commit -m "Add article fetcher using trafilatura"
```

---

### Task 6: News/protest/traffic extraction (single-item mode)

**Files:**
- Create: `crawler/extract_news.py`
- Test: `tests/test_extract_news.py`

**Interfaces:**
- Consumes: none directly (takes plain strings + an `anthropic.Anthropic` client)
- Produces:
  - `crawler.extract_news.ExtractedNewsItem` dataclass: `category: str, neighborhood: str | None, headline: str, subtitle: str, confidence: str, source_language: str, event_time: str | None`
  - `crawler.extract_news.extract_news_item(article_text: str, neighborhoods: list[str], client) -> ExtractedNewsItem | None`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_extract_news.py
from unittest.mock import MagicMock
from crawler.extract_news import extract_news_item, ExtractedNewsItem

NEIGHBORHOODS = ["Koramangala", "Lalbagh", "Hebbal"]


def _mock_client(response_text: str) -> MagicMock:
    client = MagicMock()
    message = MagicMock()
    content_block = MagicMock()
    content_block.text = response_text
    message.content = [content_block]
    client.messages.create.return_value = message
    return client


def test_extract_news_item_parses_valid_json():
    client = _mock_client(
        '{"category": "protest", "neighborhood": "Lalbagh", '
        '"headline": "Rally at Lalbagh", "subtitle": "Citizens protest park rules.", '
        '"confidence": "high", "source_language": "English", "event_time": null}'
    )

    result = extract_news_item("Some article text about a rally.", NEIGHBORHOODS, client)

    assert result == ExtractedNewsItem(
        category="protest",
        neighborhood="Lalbagh",
        headline="Rally at Lalbagh",
        subtitle="Citizens protest park rules.",
        confidence="high",
        source_language="English",
        event_time=None,
    )


def test_extract_news_item_strips_markdown_code_fences():
    client = _mock_client(
        '```json\n{"category": "traffic", "neighborhood": "Hebbal", '
        '"headline": "Tunnel delays", "subtitle": "Congestion expected.", '
        '"confidence": "high", "source_language": "English", "event_time": null}\n```'
    )

    result = extract_news_item("Article about traffic.", NEIGHBORHOODS, client)

    assert result is not None
    assert result.category == "traffic"


def test_extract_news_item_returns_none_on_invalid_json():
    client = _mock_client("not valid json at all")

    result = extract_news_item("Some article.", NEIGHBORHOODS, client)

    assert result is None


def test_extract_news_item_returns_none_on_api_error():
    client = MagicMock()
    client.messages.create.side_effect = Exception("API down")

    result = extract_news_item("Some article.", NEIGHBORHOODS, client)

    assert result is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_extract_news.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'crawler.extract_news'`

- [ ] **Step 3: Write minimal implementation**

```python
# crawler/extract_news.py
from __future__ import annotations
import json
from dataclasses import dataclass


@dataclass
class ExtractedNewsItem:
    category: str
    neighborhood: str | None
    headline: str
    subtitle: str
    confidence: str
    source_language: str
    event_time: str | None


def _build_prompt(article_text: str, neighborhoods: list[str]) -> str:
    return f"""You are extracting structured data from a news article about a city in India. The article may be written in Kannada, Hindi, or English.

Known neighborhoods (pick one if mentioned, or null if unclear):
{", ".join(neighborhoods)}

Article text:
{article_text[:6000]}

Regardless of the source article's language, write the headline and subtitle in clear English.

Return ONLY valid JSON with this exact shape:
{{"category": "news|protest|traffic", "neighborhood": "<one of the known neighborhoods, or null>", "headline": "<short, clean English title, max 12 words>", "subtitle": "<one-line English summary, max 25 words>", "confidence": "high|low", "source_language": "<detected language of the original article>", "event_time": "<ISO time if a specific future event time is mentioned, else null>"}}"""


def _strip_code_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    return text.strip()


def extract_news_item(
    article_text: str, neighborhoods: list[str], client
) -> ExtractedNewsItem | None:
    try:
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=300,
            messages=[{"role": "user", "content": _build_prompt(article_text, neighborhoods)}],
        )
        text = _strip_code_fences(response.content[0].text)
        data = json.loads(text)
        return ExtractedNewsItem(
            category=data["category"],
            neighborhood=data.get("neighborhood"),
            headline=data["headline"],
            subtitle=data["subtitle"],
            confidence=data["confidence"],
            source_language=data.get("source_language", "English"),
            event_time=data.get("event_time"),
        )
    except Exception:
        return None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_extract_news.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add crawler/extract_news.py tests/test_extract_news.py
git commit -m "Add single-item news/protest/traffic extraction"
```

---

### Task 7: Events extraction (list mode)

**Files:**
- Create: `crawler/extract_events.py`
- Test: `tests/test_extract_events.py`

**Interfaces:**
- Produces:
  - `crawler.extract_events.ExtractedEvent` dataclass: `headline: str, subtitle: str, neighborhood: str | None, confidence: str`
  - `crawler.extract_events.extract_events_list(page_text: str, neighborhoods: list[str], client) -> list[ExtractedEvent]`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_extract_events.py
from unittest.mock import MagicMock
from crawler.extract_events import extract_events_list, ExtractedEvent

NEIGHBORHOODS = ["Koramangala", "JP Nagar"]


def _mock_client(response_text: str) -> MagicMock:
    client = MagicMock()
    message = MagicMock()
    content_block = MagicMock()
    content_block.text = response_text
    message.content = [content_block]
    client.messages.create.return_value = message
    return client


def test_extract_events_list_parses_multiple_events():
    client = _mock_client(
        '[{"headline": "Japanese Kintsugi", "subtitle": "Workshop at Koramangala, Aug 29", '
        '"neighborhood": "Koramangala", "confidence": "high"},'
        '{"headline": "Golden Ace Shooting Academy", "subtitle": "Experience at JP Nagar", '
        '"neighborhood": "JP Nagar", "confidence": "high"}]'
    )

    results = extract_events_list("Listing page text with two events.", NEIGHBORHOODS, client)

    assert len(results) == 2
    assert results[0] == ExtractedEvent(
        headline="Japanese Kintsugi",
        subtitle="Workshop at Koramangala, Aug 29",
        neighborhood="Koramangala",
        confidence="high",
    )
    assert results[1].headline == "Golden Ace Shooting Academy"


def test_extract_events_list_empty_array_for_non_listing_page():
    client = _mock_client("[]")

    results = extract_events_list("Generic homepage text with no distinct events.", NEIGHBORHOODS, client)

    assert results == []


def test_extract_events_list_returns_empty_on_invalid_json():
    client = _mock_client("not json")

    results = extract_events_list("Some page.", NEIGHBORHOODS, client)

    assert results == []


def test_extract_events_list_returns_empty_on_api_error():
    client = MagicMock()
    client.messages.create.side_effect = Exception("API down")

    results = extract_events_list("Some page.", NEIGHBORHOODS, client)

    assert results == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_extract_events.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'crawler.extract_events'`

- [ ] **Step 3: Write minimal implementation**

```python
# crawler/extract_events.py
from __future__ import annotations
import json
from dataclasses import dataclass


@dataclass
class ExtractedEvent:
    headline: str
    subtitle: str
    neighborhood: str | None
    confidence: str


def _build_prompt(page_text: str, neighborhoods: list[str]) -> str:
    return f"""You are extracting individual events from an events-listing web page for a city in India.

Known neighborhoods (pick one per event if mentioned, or null if unclear):
{", ".join(neighborhoods)}

Page text:
{page_text[:8000]}

Return ONLY a valid JSON array, each item shaped like:
{{"headline": "<event name, max 12 words>", "subtitle": "<what/when/where, max 25 words>", "neighborhood": "<one of the known neighborhoods, or null>", "confidence": "high|low"}}

List up to 5 distinct events actually named on the page. If the page doesn't list distinct named events, return an empty array []."""


def _strip_code_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    return text.strip()


def extract_events_list(
    page_text: str, neighborhoods: list[str], client
) -> list[ExtractedEvent]:
    try:
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=800,
            messages=[{"role": "user", "content": _build_prompt(page_text, neighborhoods)}],
        )
        text = _strip_code_fences(response.content[0].text)
        data = json.loads(text)
        return [
            ExtractedEvent(
                headline=item["headline"],
                subtitle=item["subtitle"],
                neighborhood=item.get("neighborhood"),
                confidence=item["confidence"],
            )
            for item in data
        ]
    except Exception:
        return []
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_extract_events.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add crawler/extract_events.py tests/test_extract_events.py
git commit -m "Add list-mode events extraction"
```

---

### Task 8: Supabase schema + client

**Files:**
- Create: `db/__init__.py`
- Create: `db/schema.sql`
- Create: `db/supabase_client.py`
- Test: `tests/test_supabase_client.py`

**Interfaces:**
- Produces: `db.supabase_client.get_supabase_client() -> Client | None` (returns
  `None` rather than raising when env vars are absent, so the pipeline can
  run in a local/dev mode without a live Supabase project — callers must
  handle `None`)

- [ ] **Step 1: Write the failing test**

```python
# tests/test_supabase_client.py
import os
from unittest.mock import patch, MagicMock
from db.supabase_client import get_supabase_client


def test_get_supabase_client_returns_none_without_env_vars(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)

    assert get_supabase_client() is None


@patch("db.supabase_client.create_client")
def test_get_supabase_client_returns_client_with_env_vars(mock_create, monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "fake-service-key")
    mock_create.return_value = MagicMock()

    client = get_supabase_client()

    assert client is not None
    mock_create.assert_called_once_with("https://fake.supabase.co", "fake-service-key")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_supabase_client.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'db'`

- [ ] **Step 3: Write minimal implementation**

```sql
-- db/schema.sql
-- Run manually against the Sthan Supabase project. Not auto-applied by any
-- code in this repo.

create table if not exists city_events (
  id uuid primary key default gen_random_uuid(),
  city text not null,
  neighborhood text, -- gazetteer id, e.g. "lalbagh" (not a display name)
  category text not null,
  headline text not null,
  subtitle text not null,
  source_url text not null,
  source_name text,
  event_time timestamptz,
  fetched_at timestamptz not null default now(),
  confidence text not null,
  source_language text not null default 'English',
  dedupe_key text not null unique
);

create index if not exists idx_city_events_city on city_events (city);
create index if not exists idx_city_events_fetched_at on city_events (fetched_at);
```

```python
# db/__init__.py
```

```python
# db/supabase_client.py
from __future__ import annotations
import os

from supabase import create_client, Client


def get_supabase_client() -> Client | None:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_KEY")
    if not url or not key:
        return None
    return create_client(url, key)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_supabase_client.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add db/ tests/test_supabase_client.py
git commit -m "Add Supabase schema and client"
```

---

### Task 9: Pipeline orchestration

**Files:**
- Create: `crawler/pipeline.py`
- Test: `tests/test_pipeline.py`

**Interfaces:**
- Consumes:
  - `crawler.search.search_news`, `crawler.search.search_web`, `crawler.search.SearchResult`
  - `crawler.fetch.fetch_article_text`
  - `crawler.extract_news.extract_news_item`, `ExtractedNewsItem`
  - `crawler.extract_events.extract_events_list`, `ExtractedEvent`
  - `crawler.dedupe.is_duplicate`, `canonical_url`
  - `city.gazetteer.neighborhood_names`, `find_neighborhood`
- Produces:
  - `crawler.pipeline.CrawlSummary` dataclass: `city_id: str, searched: int, fetched: int, extracted: int, written: int`
  - `crawler.pipeline.run_crawl_cycle(city_id: str, city_name: str, supabase_client, anthropic_client, serper_api_key: str) -> CrawlSummary`

**Query templates** (module-level constant, used by `run_crawl_cycle`):
```python
_NEWS_QUERIES = ["{city}", "{city} protest", "{city} traffic"]
_EVENT_QUERIES = ["events in {city} today"]
```

- [ ] **Step 1: Write the failing test**

```python
# tests/test_pipeline.py
from unittest.mock import patch, MagicMock
from crawler.pipeline import run_crawl_cycle, CrawlSummary
from crawler.search import SearchResult
from crawler.extract_news import ExtractedNewsItem
from crawler.extract_events import ExtractedEvent


@patch("crawler.pipeline.find_neighborhood")
@patch("crawler.pipeline.neighborhood_names")
@patch("crawler.pipeline.extract_events_list")
@patch("crawler.pipeline.extract_news_item")
@patch("crawler.pipeline.fetch_article_text")
@patch("crawler.pipeline.search_web")
@patch("crawler.pipeline.search_news")
def test_run_crawl_cycle_writes_news_and_event_rows(
    mock_search_news,
    mock_search_web,
    mock_fetch,
    mock_extract_news,
    mock_extract_events,
    mock_neighborhood_names,
    mock_find_neighborhood,
):
    mock_neighborhood_names.return_value = ["Lalbagh"]
    mock_find_neighborhood.return_value = MagicMock(id="lalbagh", lat=12.9507, lon=77.5848)

    mock_search_news.return_value = [
        SearchResult(title="Rally at Lalbagh", link="https://example.com/rally", snippet="...")
    ]
    mock_search_web.return_value = [
        SearchResult(title="Events today", link="https://example.com/events", snippet="...")
    ]
    mock_fetch.return_value = "fetched article text"
    mock_extract_news.return_value = ExtractedNewsItem(
        category="protest", neighborhood="Lalbagh", headline="Rally at Lalbagh",
        subtitle="Citizens protest.", confidence="high", source_language="English",
        event_time=None,
    )
    mock_extract_events.return_value = [
        ExtractedEvent(headline="Music Night", subtitle="At a venue.",
                        neighborhood="Lalbagh", confidence="high")
    ]

    mock_supabase = MagicMock()
    mock_anthropic = MagicMock()

    summary = run_crawl_cycle(
        city_id="bangalore",
        city_name="Bangalore",
        supabase_client=mock_supabase,
        anthropic_client=mock_anthropic,
        serper_api_key="fake-key",
    )

    assert isinstance(summary, CrawlSummary)
    assert summary.city_id == "bangalore"
    assert summary.written == 2  # one news item + one event
    upsert_calls = mock_supabase.table.return_value.upsert.call_args_list
    assert len(upsert_calls) == 2
    # Both rows store the gazetteer's stable id ("lalbagh"), not the raw
    # LLM-extracted display name ("Lalbagh") — this is what makes the
    # frontend's neighborhood -> coordinates lookup deterministic.
    written_neighborhoods = {call.args[0]["neighborhood"] for call in upsert_calls}
    assert written_neighborhoods == {"lalbagh"}


@patch("crawler.pipeline.find_neighborhood")
@patch("crawler.pipeline.neighborhood_names")
@patch("crawler.pipeline.extract_events_list")
@patch("crawler.pipeline.extract_news_item")
@patch("crawler.pipeline.fetch_article_text")
@patch("crawler.pipeline.search_web")
@patch("crawler.pipeline.search_news")
def test_run_crawl_cycle_skips_failed_fetch(
    mock_search_news,
    mock_search_web,
    mock_fetch,
    mock_extract_news,
    mock_extract_events,
    mock_neighborhood_names,
    mock_find_neighborhood,
):
    mock_neighborhood_names.return_value = []
    mock_search_news.return_value = [
        SearchResult(title="Blocked article", link="https://example.com/blocked", snippet="...")
    ]
    mock_search_web.return_value = []
    mock_fetch.return_value = None  # fetch failed (e.g. 403)

    summary = run_crawl_cycle(
        city_id="bangalore",
        city_name="Bangalore",
        supabase_client=MagicMock(),
        anthropic_client=MagicMock(),
        serper_api_key="fake-key",
    )

    assert summary.written == 0
    mock_extract_news.assert_not_called()


@patch("crawler.pipeline.find_neighborhood")
@patch("crawler.pipeline.neighborhood_names")
@patch("crawler.pipeline.extract_events_list")
@patch("crawler.pipeline.extract_news_item")
@patch("crawler.pipeline.fetch_article_text")
@patch("crawler.pipeline.search_web")
@patch("crawler.pipeline.search_news")
def test_run_crawl_cycle_handles_no_supabase_client(
    mock_search_news,
    mock_search_web,
    mock_fetch,
    mock_extract_news,
    mock_extract_events,
    mock_neighborhood_names,
    mock_find_neighborhood,
):
    """When supabase_client is None (local/dev mode), the pipeline still
    runs search/fetch/extract but skips the write step without crashing.
    Uses non-empty search/extract results so this actually exercises the
    "extracted but not written" path, rather than trivially passing because
    there was nothing to write in the first place."""
    mock_neighborhood_names.return_value = ["Lalbagh"]
    mock_find_neighborhood.return_value = MagicMock(id="lalbagh")
    mock_search_news.return_value = [
        SearchResult(title="Rally at Lalbagh", link="https://example.com/rally", snippet="...")
    ]
    mock_search_web.return_value = []
    mock_fetch.return_value = "fetched article text"
    mock_extract_news.return_value = ExtractedNewsItem(
        category="protest", neighborhood="Lalbagh", headline="Rally at Lalbagh",
        subtitle="Citizens protest.", confidence="high", source_language="English",
        event_time=None,
    )

    summary = run_crawl_cycle(
        city_id="bangalore",
        city_name="Bangalore",
        supabase_client=None,
        anthropic_client=MagicMock(),
        serper_api_key="fake-key",
    )

    # The pipeline ran all the way through extraction (proving None-supabase
    # doesn't short-circuit early)...
    assert summary.fetched == 1
    assert summary.extracted == 1
    # ...but genuinely skipped the write step rather than crashing on it.
    assert summary.written == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_pipeline.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'crawler.pipeline'`

- [ ] **Step 3: Write minimal implementation**

```python
# crawler/pipeline.py
from __future__ import annotations
import hashlib
from dataclasses import dataclass

from crawler.search import search_news, search_web
from crawler.fetch import fetch_article_text
from crawler.extract_news import extract_news_item
from crawler.extract_events import extract_events_list
from crawler.dedupe import is_duplicate, canonical_url
from city.gazetteer import neighborhood_names, find_neighborhood

_NEWS_QUERIES = ["{city}", "{city} protest", "{city} traffic"]
_EVENT_QUERIES = ["events in {city} today"]


@dataclass
class CrawlSummary:
    city_id: str
    searched: int
    fetched: int
    extracted: int
    written: int


def _dedupe_key(source_url: str, headline: str) -> str:
    raw = f"{canonical_url(source_url)}|{headline.strip().lower()}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _resolve_neighborhood_id(city_id: str, extracted_name: str | None) -> str | None:
    """Normalize an LLM-extracted neighborhood name to its stable gazetteer
    id (e.g. "Lalbagh" -> "lalbagh"), so the frontend can look it up
    deterministically. If the name doesn't match anything in the gazetteer
    (e.g. a spelling variation the LLM produced), treat it as citywide
    (None) rather than storing an unmatchable free-text value."""
    if not extracted_name:
        return None
    match = find_neighborhood(city_id, extracted_name)
    return match.id if match else None


def _write_row(supabase_client, row: dict) -> None:
    supabase_client.table("city_events").upsert(row).execute()


def run_crawl_cycle(
    city_id: str,
    city_name: str,
    supabase_client,
    anthropic_client,
    serper_api_key: str,
) -> CrawlSummary:
    neighborhoods = neighborhood_names(city_id)

    searched = 0
    fetched = 0
    extracted = 0
    written = 0
    seen_urls: set[str] = set()
    seen_titles: list[str] = []

    # Path A: news / protest / traffic
    for template in _NEWS_QUERIES:
        results = search_news(template.format(city=city_name), api_key=serper_api_key)
        searched += len(results)
        for result in results:
            if is_duplicate(result.title, result.link, seen_urls, seen_titles):
                continue
            text = fetch_article_text(result.link)
            if not text:
                continue
            fetched += 1
            item = extract_news_item(text, neighborhoods, anthropic_client)
            if not item:
                continue
            extracted += 1
            seen_urls.add(canonical_url(result.link))
            seen_titles.append(result.title)

            row = {
                "city": city_id,
                "neighborhood": _resolve_neighborhood_id(city_id, item.neighborhood),
                "category": item.category,
                "headline": item.headline,
                "subtitle": item.subtitle,
                "source_url": result.link,
                "source_name": result.source,
                "event_time": item.event_time,
                "confidence": item.confidence,
                "source_language": item.source_language,
                "dedupe_key": _dedupe_key(result.link, item.headline),
            }
            if supabase_client is not None:
                _write_row(supabase_client, row)
                written += 1

    # Path B: events
    for template in _EVENT_QUERIES:
        results = search_web(template.format(city=city_name), api_key=serper_api_key)
        searched += len(results)
        for result in results:
            if is_duplicate(result.title, result.link, seen_urls, seen_titles):
                continue
            text = fetch_article_text(result.link)
            if not text:
                continue
            fetched += 1
            events = extract_events_list(text, neighborhoods, anthropic_client)
            if events:
                extracted += 1
            seen_urls.add(canonical_url(result.link))
            seen_titles.append(result.title)

            for event in events:
                row = {
                    "city": city_id,
                    "neighborhood": _resolve_neighborhood_id(city_id, event.neighborhood),
                    "category": "event",
                    "headline": event.headline,
                    "subtitle": event.subtitle,
                    "source_url": result.link,
                    "source_name": result.source,
                    "event_time": None,
                    "confidence": event.confidence,
                    "source_language": "English",
                    "dedupe_key": _dedupe_key(result.link, event.headline),
                }
                if supabase_client is not None:
                    _write_row(supabase_client, row)
                    written += 1

    return CrawlSummary(
        city_id=city_id, searched=searched, fetched=fetched,
        extracted=extracted, written=written,
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_pipeline.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add crawler/pipeline.py tests/test_pipeline.py
git commit -m "Add pipeline orchestration for both crawl paths"
```

---

### Task 10: Scheduler wiring

**Files:**
- Create: `crawler/scheduler.py`
- Modify: `main.py`
- Test: `tests/test_scheduler.py`

**Interfaces:**
- Consumes: `crawler.pipeline.run_crawl_cycle`
- Produces: `crawler.scheduler.register_crawl_jobs(scheduler, cities: list[tuple[str, str]], supabase_client, anthropic_client, serper_api_key: str, interval_minutes: int = 30) -> None`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_scheduler.py
from unittest.mock import MagicMock
from apscheduler.schedulers.background import BackgroundScheduler
from crawler.scheduler import register_crawl_jobs


def test_register_crawl_jobs_adds_one_job_per_city():
    scheduler = BackgroundScheduler()

    register_crawl_jobs(
        scheduler,
        cities=[("bangalore", "Bangalore"), ("delhi", "Delhi")],
        supabase_client=MagicMock(),
        anthropic_client=MagicMock(),
        serper_api_key="fake-key",
        interval_minutes=30,
    )

    jobs = scheduler.get_jobs()
    assert len(jobs) == 2
    job_ids = {job.id for job in jobs}
    assert job_ids == {"crawl_bangalore", "crawl_delhi"}


def test_register_crawl_jobs_sets_correct_interval():
    scheduler = BackgroundScheduler()

    register_crawl_jobs(
        scheduler,
        cities=[("bangalore", "Bangalore")],
        supabase_client=MagicMock(),
        anthropic_client=MagicMock(),
        serper_api_key="fake-key",
        interval_minutes=30,
    )

    job = scheduler.get_job("crawl_bangalore")
    assert job.trigger.interval.total_seconds() == 30 * 60
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_scheduler.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'crawler.scheduler'`

- [ ] **Step 3: Write minimal implementation**

```python
# crawler/scheduler.py
from __future__ import annotations
from apscheduler.schedulers.base import BaseScheduler

from crawler.pipeline import run_crawl_cycle


def register_crawl_jobs(
    scheduler: BaseScheduler,
    cities: list[tuple[str, str]],
    supabase_client,
    anthropic_client,
    serper_api_key: str,
    interval_minutes: int = 30,
) -> None:
    for city_id, city_name in cities:
        scheduler.add_job(
            run_crawl_cycle,
            trigger="interval",
            minutes=interval_minutes,
            id=f"crawl_{city_id}",
            kwargs={
                "city_id": city_id,
                "city_name": city_name,
                "supabase_client": supabase_client,
                "anthropic_client": anthropic_client,
                "serper_api_key": serper_api_key,
            },
            replace_existing=True,
        )
```

Now wire it into `main.py`'s startup, mirroring Uncover Roads'
`@app.on_event("startup")` pattern:

```python
# main.py (updated)
from __future__ import annotations
import os

import anthropic
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv
from fastapi import FastAPI

from crawler.scheduler import register_crawl_jobs
from db.supabase_client import get_supabase_client

load_dotenv()

app = FastAPI()
_scheduler = BackgroundScheduler()

_MONITORED_CITIES = [("bangalore", "Bangalore")]


@app.on_event("startup")
def start_crawl_scheduler() -> None:
    serper_api_key = os.environ.get("SERPER_API_KEY", "")
    anthropic_api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not serper_api_key or not anthropic_api_key:
        return  # local/dev without keys — skip scheduling, don't crash

    register_crawl_jobs(
        _scheduler,
        cities=_MONITORED_CITIES,
        supabase_client=get_supabase_client(),
        anthropic_client=anthropic.Anthropic(api_key=anthropic_api_key),
        serper_api_key=serper_api_key,
    )
    _scheduler.start()


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_scheduler.py tests/test_main.py -v`
Expected: PASS (both files)

- [ ] **Step 5: Commit**

```bash
git add crawler/scheduler.py main.py tests/test_scheduler.py
git commit -m "Wire APScheduler crawl jobs into app startup"
```

---

### Task 11: Serving endpoint

**Files:**
- Modify: `main.py`
- Test: `tests/test_serving.py`

**Interfaces:**
- Consumes: `db.supabase_client.get_supabase_client`
- Produces: `GET /city-feed?city=<city_id>` — JSON list of non-expired `city_events` rows

- [ ] **Step 1: Write the failing test**

```python
# tests/test_serving.py
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


@patch("main.get_supabase_client")
def test_city_feed_returns_rows_for_city(mock_get_client):
    mock_supabase = MagicMock()
    mock_response = MagicMock()
    mock_response.data = [
        {
            "id": "abc123",
            "city": "bangalore",
            "neighborhood": "Lalbagh",
            "category": "protest",
            "headline": "Rally at Lalbagh",
            "subtitle": "Citizens protest.",
            "source_url": "https://example.com/rally",
            "confidence": "high",
        }
    ]
    (
        mock_supabase.table.return_value
        .select.return_value
        .eq.return_value
        .execute.return_value
    ) = mock_response
    mock_get_client.return_value = mock_supabase

    response = client.get("/city-feed", params={"city": "bangalore"})

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["headline"] == "Rally at Lalbagh"
    mock_supabase.table.assert_called_with("city_events")


@patch("main.get_supabase_client")
def test_city_feed_returns_empty_list_when_no_supabase(mock_get_client):
    mock_get_client.return_value = None

    response = client.get("/city-feed", params={"city": "bangalore"})

    assert response.status_code == 200
    assert response.json() == []


def test_city_feed_requires_city_param():
    response = client.get("/city-feed")
    assert response.status_code == 422
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_serving.py -v`
Expected: FAIL — `AttributeError` or 404, since `/city-feed` doesn't exist yet

- [ ] **Step 3: Write minimal implementation**

Add to `main.py` (after the existing `/health` route):

```python
from fastapi import Query

@app.get("/city-feed")
def city_feed(city: str = Query(...)) -> list[dict]:
    supabase = get_supabase_client()
    if supabase is None:
        return []
    response = (
        supabase.table("city_events")
        .select("*")
        .eq("city", city)
        .execute()
    )
    return response.data
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/ -v`
Expected: PASS — full suite green

- [ ] **Step 5: Commit**

```bash
git add main.py tests/test_serving.py
git commit -m "Add GET /city-feed serving endpoint"
```

---

## Self-Review Notes

- **Spec coverage**: search (Path A + B) ✓, dedup ✓, fetch ✓, extract (both
  modes) ✓, geocode-by-dictionary ✓ (via `find_neighborhood` in pipeline),
  write/upsert ✓, serving endpoint ✓, scheduler/cadence ✓. Not covered here
  (explicitly out of scope per Global Constraints): points ledger/anonymous
  auth, TTL-based row expiry (the spec's `fetched_at`-based expiry is a
  filtering concern for `/city-feed` — left as a follow-up task since it
  needs a product decision on exact TTL values per category, not just
  wiring), frontend/map rendering, gamification.
- **Type consistency**: `SearchResult`, `ExtractedNewsItem`, `ExtractedEvent`,
  `Neighborhood`, `CrawlSummary` are each defined once (Tasks 2, 4, 6, 7, 9)
  and referenced with matching field names throughout `pipeline.py`.
- **Bug caught in review and fixed**: the initial draft of `pipeline.py`
  called `find_neighborhood()` but discarded its result, storing the raw
  LLM-extracted display name (e.g. "Lalbagh") in `city_events.neighborhood`
  instead of the gazetteer's stable id (`"lalbagh"`). That would have made
  the frontend's future neighborhood → coordinates lookup unreliable (an
  LLM spelling variation wouldn't match). Fixed via `_resolve_neighborhood_id`,
  which normalizes to the gazetteer id or falls back to citywide (`None`)
  if the extracted name doesn't match anything known — Task 9's test and
  the `schema.sql` comment were both updated to match.
- **Known follow-up**: TTL-based expiry filtering on `/city-feed` (e.g.
  `fetched_at > now() - interval` matched to category) is not implemented
  in Task 11 — the endpoint currently returns all rows for a city. Add once
  the exact per-category TTL values are decided (still an open question in
  the design spec).
