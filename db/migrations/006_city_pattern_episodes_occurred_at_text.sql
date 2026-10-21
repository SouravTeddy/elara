-- Fixes a real design bug: occurred_at was declared as `date`, but the
-- whole point of occurred_precision is to honestly store a year-only or
-- month-only value (e.g. "2024", "2026-02") when that's all the source
-- supports — a strict `date` column can't hold either of those at all,
-- so synthesis failed outright the first time it tried to write one.
--
-- Run this once in the Supabase SQL editor (Project -> SQL Editor).

alter table city_pattern_episodes alter column occurred_at type text;
