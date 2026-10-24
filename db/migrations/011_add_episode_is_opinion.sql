-- synthesize.py's prompt previously let Claude just omit opinion/claim
-- snippets entirely rather than represent them as episodes (see
-- patterns/CONTENT_RULES.md and the HSR garbage pattern review: 9 real
-- opinion-tagged snippets across 2019-2026 were silently dropped,
-- contributing to a false "nothing happened 2016-2025" gap). Opinion
-- content is now included as its own episode, flagged so the UI can show
-- it's a community claim, not a confirmed report, rather than disappearing.
--
-- Run this once in the Supabase SQL editor (Project -> SQL Editor).

alter table city_pattern_episodes add column if not exists is_opinion boolean not null default false;
