-- Adds storage for recurring local "pattern" stories (e.g. "Andheri Subway
-- floods nearly every monsoon") — distinct from city_events, which is a flat
-- one-row-per-article table pruned after 2 days. A pattern is one-to-many
-- (one story, several dated episodes) and is meant to be remembered
-- indefinitely, not pruned — its whole purpose is to persist across weeks
-- or years so a recurring local issue can actually be shown as recurring.
--
-- Human review is mandatory before a pattern is ever synthesized or shown:
-- a pipeline writes candidates with status='pending' and raw collected
-- snippets; a person decides approve/discard; only once approved does
-- Claude write the actual headline/frame/episode copy. No step in this
-- flow lets a model unilaterally decide something is a "real" pattern.
--
-- Run this once in the Supabase SQL editor (Project -> SQL Editor).

create table if not exists city_patterns (
  id uuid primary key default gen_random_uuid(),
  city text not null,
  neighborhood text, -- gazetteer id, same convention as city_events.neighborhood
  place_label text not null, -- specific place name, e.g. "Andheri Subway" — more specific than neighborhood, used for matching + display
  -- Deterministic matching key so a new collection run can find this same
  -- pattern again without needing an LLM call — lowercased, whitespace
  -- collapsed. Not globally unique: two different real places can share a
  -- loose key; matching logic should still check city+neighborhood too.
  match_key text not null,

  status text not null default 'pending'
    check (status in ('pending', 'approved', 'discarded')),
  -- True only when new matching snippets arrived for a 'discarded' pattern
  -- after it was discarded — surfaces it back into the review queue with
  -- the new evidence, rather than silently re-discarding forever on a
  -- verdict that didn't have this new information when it was made.
  needs_rereview boolean not null default false,

  -- Populated only by Claude, only after status = 'approved'. Null while
  -- pending — there is nothing for a model to summarize before a human
  -- has confirmed the underlying claim is real.
  headline text,
  frame text,
  -- Dominant category across this pattern's episodes, for the pin's
  -- single category tag — same six-value taxonomy as city_events/
  -- crawler/extract_news.py, not a separate ad hoc list.
  category_hint text
    check (category_hint is null or category_hint in ('news', 'protest', 'traffic', 'business', 'civic', 'crime')),

  -- Raw material from the search/collect step, kept for the reviewer to
  -- read (titles + snippets, not full page fetches) and as an audit trail
  -- of what the eventual synthesis was actually based on.
  raw_snippets jsonb not null default '[]'::jsonb,

  has_new_episode boolean not null default false, -- drives the fire-mark; cleared when synthesis runs over a fresh episode set
  last_synthesized_at timestamptz,
  reviewed_at timestamptz,
  reviewed_by text, -- free-text note (no auth system in this app) — who/when reviewed, not a foreign key
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_city_patterns_city on city_patterns (city);
create index if not exists idx_city_patterns_status on city_patterns (status);
create index if not exists idx_city_patterns_match_key on city_patterns (match_key);

-- One episode row per dated occurrence behind a pattern. Deliberately a
-- separate table, not a jsonb array on city_patterns — ordering by date and
-- counting episodes are both simpler as real rows than as jsonb queries.
create table if not exists city_pattern_episodes (
  id uuid primary key default gen_random_uuid(),
  pattern_id uuid not null references city_patterns (id) on delete cascade,

  -- Only set when genuinely informative (e.g. "First reported", "Just
  -- added", "Follow-up") — never a generic filler label repeated across
  -- every middle entry. Null is the normal case for an ordinary entry;
  -- the UI shows just the date + category for those.
  label text,

  -- occurred_at stores whatever precision the source actually supports —
  -- never backfilled to a fake exact date. occurred_precision tells the
  -- UI how to render it ("Jul 2026" vs "Nov 12, 2021" vs "date unavailable").
  occurred_at date,
  occurred_precision text not null default 'unknown'
    check (occurred_precision in ('day', 'month', 'year', 'unknown')),

  category text not null
    check (category in ('news', 'protest', 'traffic', 'business', 'civic', 'crime')),
  headline text not null,
  description text not null,
  source_name text not null,
  source_url text, -- nullable: some sources are a named outlet without a clean per-episode URL (e.g. "Local traffic bulletin")

  -- True for whichever episode(s) were added since this pattern's last
  -- synthesis/approval — a server-side fact about recency, not the same
  -- thing as a given user having seen it (that's tracked client-side,
  -- same localStorage convention the app already uses for pin read-state).
  is_new boolean not null default false,

  created_at timestamptz not null default now()
);

create index if not exists idx_city_pattern_episodes_pattern_id on city_pattern_episodes (pattern_id);
create index if not exists idx_city_pattern_episodes_occurred_at on city_pattern_episodes (occurred_at);
