# Sthan — v1 Design

## What this is

Sthan is a map-first app: open it, pick a city (Bangalore first), and see what's
happening right now — events, breaking news, protests/rallies, traffic
incidents — as pins on a live map. No login. No places/landmarks/cafes (that's
a different product's job). Data can be up to ~30 minutes stale; it does not
need to be real-time.

A secondary layer gamifies exploration: tapping a pin earns points, opening
the source article earns a bonus, and (mechanism TBD, deliberately deferred)
points eventually unlock something — most likely early/free access to new or
international cities, tying into a future Pro tier.

## Non-goals for v1

- No login/account creation flow (identity is anonymous, see below)
- No static places/landmarks/cafes — only time-bound happenings
- No monetization implementation (Pro tier is a stated future direction, not
  in scope now)
- No native mobile rewrite (Swift/Kotlin) — web app, optionally wrapped for
  app stores later via Capacitor

## Relationship to Uncover Roads

Sthan is a fully separate codebase, GitHub repo, Supabase project, Railway
service, and Vercel project — deliberately isolated so nothing here can affect
Uncover Roads' schema, deploys, or uptime. It reuses:

- **Accounts** (GitHub, Railway, Vercel, Supabase, Anthropic API key, and the
  Apple/Google developer accounts Uncover Roads already has via Capacitor) —
  same accounts, new/separate projects under each.
- **Code patterns**, not code coupling: `MapLibreMap.tsx`'s CARTO-basemap
  loading approach, the pin-layer rendering pattern, `PinCard.tsx`'s
  tap-to-reveal interaction, `engine/narrator.py`'s batched-LLM-call-with-
  graceful-fallback pattern, `trend_scheduler.py`'s APScheduler cron pattern,
  and `city/data_model.py` / `city/seed/*.json`'s per-city registry + seed
  pattern.

## Architecture

```
APScheduler (every ~30 min, one job per monitored city)
  → Search API (Serper.dev) — ~8 query templates per city
    ("<city> events today", "<city> news today", "<city> protest OR rally",
     "<city> traffic today", plus rotating neighborhood-specific checks)
  → dedup by canonical source URL against recently-seen rows
  → fetch full article HTML for each new URL (not just the search snippet —
    needed for reliable neighborhood extraction)
  → Claude Haiku 4.5 extraction call per article
  → neighborhood gazetteer lookup (name → lat/lon), pure dictionary lookup,
    no geocoding API call
  → upsert into Supabase `city_events`
  → category-aware TTL prunes expired rows

Frontend (React + Vite, MapLibre GL + CARTO free basemap tiles)
  → GET /city-feed?city=bangalore
  → reads current cached rows for that city — no crawl-on-request, ever
  → renders pins scattered with small random jitter within each
    neighborhood's polygon (not literal per-event coordinates)
```

This means backend cost is a function of **(cities monitored) × (query
cadence)**, completely decoupled from user/traffic volume — one crawl budget
serves any number of concurrent viewers of a given city, the same way
Uncover Roads' `map_data_cache` tile pattern serves many users from one
computed cache.

## Data model

```sql
city_events (
  id            uuid primary key,
  city          text,               -- 'bangalore'
  neighborhood  text null,          -- 'hsr' | 'koramangala' | null = citywide
  category      text,               -- 'event' | 'news' | 'protest' | 'traffic'
  headline      text,               -- short, LLM-cleaned title
  subtitle      text,               -- one-line deck, LLM-generated — this plus
                                     -- the headline must be self-sufficient;
                                     -- reading the source is optional, not required
  source_url    text,
  source_name   text,
  event_time    timestamptz null,   -- when the thing happens/happened, if known
  fetched_at    timestamptz,
  confidence    text,               -- 'high' | 'low'
  source_language text,             -- detected original language, e.g. 'Kannada',
                                     -- 'Hindi', 'English' — display defaults to the
                                     -- English headline/subtitle regardless; this is
                                     -- metadata for a possible future native-language
                                     -- toggle, not used in v1 UI
  dedupe_key    text                -- normalized-title hash, cross-source merge
)
```

`neighborhood` reuses the shape of Uncover Roads' `Neighborhood` dataclass
(`id`, `name`, `center`) — a ~30-40 entry gazetteer seeded per city, following
the same per-city JSON-seed pattern as `city/seed/*.json`. A story with no
identifiable neighborhood gets `neighborhood = null` and renders as a
citywide pin rather than being dropped.

### Points ledger (gamification)

Because points must persist per-user across sessions, the app needs a
lightweight identity even though there's no login screen — **Supabase
anonymous auth**: a persistent anonymous ID is created silently on first
open, indistinguishable from "no login" to the user, upgradeable later if a
username/leaderboard identity is ever wanted.

```sql
user_points (
  anon_user_id  uuid,               -- from Supabase anonymous auth
  total_points  int,
  updated_at    timestamptz
)

collected_events (
  anon_user_id  uuid,
  event_id      uuid references city_events(id),
  collected_at  timestamptz,
  bonus_claimed boolean            -- true once "open source" bonus is taken
  primary key (anon_user_id, event_id)
)
```

`collected_events` enforces "each pin can only be collected once" —
each row's presence is the only source of truth for whether a tap should
award points.

## Ingestion pipeline detail

**Validated against real data on 2026-08-29** (see POC Validation section below)
— the pipeline has two parallel source/extraction paths, not one uniform
path as originally sketched.

### Path A: news, protest, traffic

1. **Search** — Serper.dev's **`/news` endpoint** (not generic `/search`),
   queried per city with terms like `"Bangalore"`, `"Bangalore protest"`,
   `"Bangalore traffic"`. This endpoint returns individual, dated, real
   articles by construction (it mirrors Google News) — generic web search
   was tested first and predominantly returned homepage/hub pages instead
   of individual stories, which made neighborhood extraction fail. `/news`
   fixed this completely in testing.
2. **Dedup** — by canonical `source_url` first, then a normalized-title
   similarity check so the same story from two outlets doesn't produce two
   pins.
3. **Fetch** — pull full article HTML for each new URL (plain `requests`
   call plus tag-stripping; a real extraction library like `trafilatura`
   is recommended for production over the regex-based approach used in the
   POC). Same trust level as the `_fetch_walk_route` / `_fetch_overpass`
   helpers already in Uncover Roads' `main.py`. Validated against real
   Indian news sites — only BookMyShow returned a 403 in testing.
4. **Extract (single-item mode)** — one Claude Haiku 4.5 call per article.
   Given the article text and the city's known neighborhood list, returns
   `{category, neighborhood_or_null, headline, subtitle, confidence,
   source_language, event_time_or_null}`. The prompt explicitly instructs
   English output regardless of source language — validated against a real
   Kannada-language article, which correctly translated and geo-tagged.
   Falls back to dropping the article (never crashes the pipeline) on a
   parse failure, mirroring `engine/narrator.py`'s graceful-fallback
   pattern.

### Path B: events

1. **Search** — Serper.dev's generic `/search` endpoint with queries like
   `"events in Bangalore today"`. Unlike Path A, generic search works fine
   here — event-listing sites (HighApe, District.in, venue/org event pages)
   are exactly what these queries surface.
2. **Fetch** — same as Path A.
3. **Extract (list mode)** — a *different* prompt shape from Path A: since
   one listing page contains many distinct events, the extraction call asks
   for a JSON **array** of up to 5 named events per page (not one summary
   object). This was the fix that made events extraction work — the first
   attempt asked for a single summary of the whole page and got a
   near-useless blob ("multiple events across the city"); switching to
   "list the distinct named events on this page" produced clean, individual,
   correctly neighborhood-tagged results in testing.

### Shared steps (both paths)

5. **Geocode** — dictionary lookup only, `neighborhood_id → (lat, lon)`.
6. **Write** — upsert into `city_events` keyed by `dedupe_key`.
7. **Expire** — category-aware TTL (news/traffic: ~12-24h; events: keep
   until `event_time` passes).

## Serving layer

`GET /city-feed?city=bangalore` reads directly from `city_events` filtered to
non-expired rows. No crawl-on-request. Client-side, same-neighborhood pins
get small random jitter within that neighborhood's polygon rather than exact
coordinates (multiple events in HSR render as visually distinct nearby dots,
not stacked on one point).

## Map rendering

MapLibre GL + CARTO's free vector basemap tiles (`voyager-gl-style` /
`dark-matter-gl-style`), same source as Uncover Roads' `MapLibreMap.tsx` —
zero per-load cost, unlike Google Maps JS API ($7/1,000 loads past a 10K/mo
free tier, and the only cost line in this whole system that would otherwise
scale with users rather than cities).

Unlike Uncover Roads' `MapScreen.tsx`, Sthan mounts a minimal stack: base
renderer + one pin layer + one popup component. No filter bars, search
overlays, multi-city headers, or area-blob layers — the "heavy" feeling in
Uncover Roads comes from that stack of simultaneously-mounted systems, not
from MapLibre itself, and this product's feature set doesn't need them.
`inject3DBuildings` is dropped entirely (no value for a flat news map).

**Zoom is capped** at a maximum level — users cannot zoom in past a certain
point (exact threshold TBD in implementation). Users can pan freely
anywhere on the map, but pins only render inside the currently active
city's data — panning outside it shows a deliberately empty map with a way
to snap back.

## Animation

React + Framer Motion (spring-based transitions: popup entrance, points
counter) plus a lightweight particle/confetti library (canvas-confetti or
tsParticles) for the point-collection burst effect. Rive is a noted future
option for a bespoke animated character/mascot, not required for v1. No
native (Swift/Kotlin) rewrite — Uncover Roads' existing Capacitor setup
(`frontend/capacitor.config.ts`, `frontend/ios/`, `frontend/android/`) is the
proven path to app-store distribution later, if wanted, without leaving the
web/React stack.

Visual direction: neutral, minimal palette (not borrowed from any reference
brand's specific colors) — full icon/font/color design deferred to a
dedicated screen-by-screen design pass after this spec is approved.

## Interaction: the pin

Tap a pin → a small popup anchored to it shows **headline + one-line
subtitle only** — enough to convey the full story without leaving the map —
plus a small "open source" button/icon as the only way to reach the original
article. Tapping a pin awards a small point burst; tapping "open source"
(actually reading the article) awards a larger bonus. Each pin can only be
collected once (enforced via `collected_events`).

On first open: a branded loading moment, then a city-picker sheet (Bangalore
live, other cities marked "coming soon"). On selecting a city, pins load in
progressively (staggered pop-in) rather than appearing all at once, as a
deliberate anticipation-building UI choice.

## Cost model (Bangalore, single city, v1)

| Component | Volume | Cost |
|---|---|---|
| Search API (Serper.dev) | ~8 templates × 48 runs/day ≈ 11.5K queries/mo | ~$11-15/mo |
| LLM extraction (Claude Haiku 4.5) | ~100 unique articles/day, ~500 in + 100 out tokens each | ~$3/mo |
| Infra (Supabase + Railway, low/free tiers) | — | ~$0-10/mo |
| **Total** | | **~$15-25/mo** |

Cost scales with cities monitored, not users. A 5-city rollout (adding
Delhi, Mumbai, Hyderabad, Chennai) would land around $75-125/mo. Map
rendering itself (MapLibre + CARTO) adds no per-load cost, unlike a Google
Maps JS API alternative would.

## City rollout / future monetization (not built in v1)

- Launch: Bangalore only, India-first.
- Future Pro tier: unlocks access to additional/international cities.
  Points accumulated through the tap-to-collect mechanic are a candidate
  path to *earn* the same unlock more slowly (exact mechanic deferred —
  see Open Questions).
- This is architecturally supported by construction (city is already the
  core unit of the crawl config, gazetteer, and monitored-cities table) —
  no rework needed when this is built, just a subscription/points check
  gating which cities a given anonymous user can select.

## Naming

Product name: **Sthan** (Sanskrit: "place"). Checked against app stores,
GitHub, and general web search — no existing app, product, or company found
under this name as of 2026-08-29. This is a sanity check, not a formal
trademark clearance; a proper clearance search is recommended before any
public launch or trademark filing.

## POC validation (2026-08-29)

Before writing the full implementation plan, five throwaway scripts (not
part of the real codebase, no tests) validated the riskiest assumptions
against real data:

1. Generic `/search` for news queries mostly returned homepage/hub pages,
   not individual articles — this would have broken neighborhood extraction
   if built as originally planned.
2. Serper's `/news` endpoint fixed this completely — every result was a
   real, individual, dated article. Two real articles (a Lalbagh protest
   story, a Hebbal tunnel traffic story) were fetched and extracted
   end-to-end, both came back with correct category, correct neighborhood,
   and clean headline/subtitle.
3. Generic `/search` for **events** (as opposed to news) works fine as-is —
   event-listing pages are exactly what those queries surface. The fix
   needed was in the extraction prompt (list mode, not summary mode): three
   listing pages (HighApe, District.in, Bangalore International Centre)
   produced 15 real, distinct, dated events, several correctly
   neighborhood-tagged.
4. Full-article HTML fetching works with a plain `requests` call against
   real Indian news/event sites — only BookMyShow returned a 403 across the
   whole test run.
5. A real Kannada-language article was fetched and correctly translated to
   clean English with accurate categorization and neighborhood detection,
   confirming multilingual sources are handled transparently.

A working visual check (5 real extracted results plotted on an actual
Bangalore map, tap-to-see-detail) confirmed the full pipeline — search,
fetch, extract, geocode-by-dictionary, plot — works end to end. Pin/popup
visual design in that check was intentionally left unstyled, per the
deferred design pass noted above.

## Open questions (deliberately deferred)

1. **What do points mean at the end of the week/month?** Leading candidate:
   earning free/early access to new cities, complementary to a future Pro
   tier's instant unlock. Not decided — needs its own design pass once the
   core product is validated.
2. **Exact zoom-cap threshold** for the map.
3. **Screen-by-screen visual design** (icons, font, final color system) —
   explicitly deferred to a dedicated design pass, mocked one screen at a
   time.
4. **Neighborhood gazetteer** for Bangalore (~30-40 entries) needs to be
   built before the pipeline can run — not yet started.

## Market context (for reference)

Researched 2026-08-29: no direct competitor combines mobile-first, animated
map pins, neighborhood-level granularity, and a mix of live events + news +
traffic for an Indian city specifically. Closest reference points:
[Liveuamap](https://india.liveuamap.com/) (country-scale news-on-map,
validates the core concept but desktop-web-first and dense/utilitarian),
[Hyperlocal.company](https://hyperlocal.company/) (already covers Bengaluru
on a map, but as a "should I live here" research tool, not a live-discovery
feed), and [Citizen](https://apps.apple.com/us/app/citizen-safety-live-video/id1039889567)
(US-only, proves the tap-a-pin-for-detail UX pattern works, safety/crime-
focused). This is a materially less crowded space than Uncover Roads'
AI-travel-itinerary category.
