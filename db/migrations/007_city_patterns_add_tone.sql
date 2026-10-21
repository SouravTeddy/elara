-- Real bug found live: every pattern was badged "Spicy" regardless of
-- content. Agara Lake's actual findings include antibiotic-resistant
-- bacteria — a genuine public-health concern, not comic civic-annoyance
-- material, and badging it the same as a traffic jam reads as tone-deaf.
-- Synthesis now classifies each pattern's tone so the UI can pick an
-- appropriately different badge instead of one hardcoded label for
-- everything.
--
-- Run this once in the Supabase SQL editor (Project -> SQL Editor).

alter table city_patterns add column if not exists tone text
  check (tone is null or tone in ('light', 'serious'));
