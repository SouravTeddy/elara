# Elara Backend Crawl Pipeline

FastAPI service that periodically crawls news, protest, traffic, and event
listings for monitored cities, extracts structured data via Anthropic
(Claude Haiku), and writes it to Supabase for the app's city feed.

## Setup

Copy `.env.example` to `.env` and fill in:

- `SERPER_API_KEY` — Serper.dev API key used for news/web search.
- `ANTHROPIC_API_KEY` — Anthropic API key used for LLM extraction.
- `SUPABASE_URL` — Supabase project URL.
- `SUPABASE_SERVICE_KEY` — Supabase service-role key (used for writes; keep secret).

Before first use, run `db/schema.sql` manually against your Supabase
project (e.g. via the Supabase SQL editor or `psql`) to create the
`city_events` table and its constraints — it is not applied automatically
by any code in this repo.

## Running

```
pip install -r requirements.txt
uvicorn main:app --reload
```

Without Supabase env vars set, the app still runs but the crawl scheduler
is skipped / writes are silently no-ops (see startup log warnings).
