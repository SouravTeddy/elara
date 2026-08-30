# Sthan — Frontend Visual & Interaction Design (v1)

Captures every design decision made during the screen-by-screen visual pass,
after the backend crawl pipeline (see `2026-08-29-backend-crawl-pipeline.md`)
was built and validated with real data. This is the source of truth for the
actual frontend build — supersedes the rougher interaction sketches in the
original `2026-08-29-sthan-v1-design.md` wherever they conflict.

## Visual identity

- **Background**: warm cream (`#f5ebe0` chrome, `#f0e4d6` map ground,
  `#ecdfcf` borders). Single ink color for all line-work: sienna/rust brown
  (`#a0522d`). Aged/inactive state uses a desaturated warm gray (`#c9b8a3`).
  Burnt orange (`#c2410c`) is reserved only for the "fresh" fire mark — the
  one deliberate color accent in an otherwise single-tone system.
- **No multi-hue category-color system.** Category is conveyed entirely
  through icon illustration, not color. This was the end of a long dead-end
  chain: a saturated multi-hue dark palette, then a muted "nude" multi-hue
  palette, then pure grayscale — all ran into the same wall, verified with
  real WCAG contrast math each time: any color system expressive enough to
  carry 4-5 categories either failed contrast against a light map ground, or
  wasn't visually distinct enough between categories once desaturated enough
  to look "neutral." Single-tone + distinct icon shapes sidesteps the
  problem entirely — nothing to fail contrast-wise, category read is
  instant regardless of lighting.
- **Typography**: Fraunces (serif, display — popup titles, app name) paired
  with IBM Plex Sans (UI chrome, body text, data, timestamps).
- **Icon style**: hand-drawn/organic line-art, single stroke color, no fill,
  ~2.5–3px stroke weight at a 48px viewBox — loosely inspired by
  vintage-travel-journal iconography. Warm and characterful, not a clean
  geometric/precise icon set.
- **No background circle/badge behind pins** — the icon itself is the pin,
  placed directly on the map with a subtle drop-shadow for legibility
  against real map imagery underneath.

## Categories (v1)

- **News** — broad umbrella: breaking news, protests/rallies, and
  traffic-related *incidents* (accidents, closures reported as a story).
  Explicitly **not** a live traffic-conditions/congestion layer.
- **Events** — concerts, fests, meetups, workshops, any live/upcoming
  happening.
- **Considered and rejected for v1**: Alerts, Civic. No real verified data
  source exists for either (the pipeline is search + LLM extraction, no
  official government/emergency-services feed integration), and labeling
  something "Alert" implies a duty of accuracy the pipeline can't back up —
  a wrong panic-inducing alert is a real harm in a way a wrong "concert
  tonight" pin isn't. Revisit only if a genuine verified source is acquired.

## Icon set (v1)

- **News** — folded paper/newspaper glyph
- **Events** — ticket glyph
- **Reward/points** — coin glyph
- All single sienna-brown line-work, no fill, matching stroke weight

## Pin states

1. **Fresh** — small flame mark at the icon's corner. Must track *real*
   recency (surfaced in the last crawl cycle or two) — never applied
   arbitrarily just because a pin happens to be mid-reveal-choreography. The
   reveal timing is artificial; the freshness label itself must stay
   truthful.
2. **Selected** — icon renders larger. The scale factor multiplies whatever
   the current zoom-based size already is, not a fixed pixel jump — so
   "selected" always reads as "bigger than its neighbors right now,"
   regardless of zoom level.
3. **Aged** — reduced opacity (~0.5), stroke color swapped to the
   desaturated gray (`#c9b8a3`), no fire mark.
4. **Loading** — the real icon shown dimmed (~0.32 opacity) with a small
   animated "eyebrow" arc beside it (a shallow curved stroke, gently
   bobbing) instead of a spinner or dot-loader — chosen because the backend
   already knows what's coming (it's revealing already-cached data, not
   really fetching), so hiding the icon behind a generic symbol would be
   dishonest about what's actually happening. **Tapping a pin in loading
   state does nothing** — no popup, no feedback — until it resolves.

Every pin's popup carries a **real timestamp** of when the underlying data
was fetched. This is what fresh/aged are honestly grounded in, not an
arbitrary flag with nothing backing it up.

## Responsive icon sizing

Icon size scales **continuously** with the map's zoom level (interpolated
against MapLibre's fractional zoom value directly, not stepped
breakpoints) — small at the min-zoom floor, large at the max-zoom cap.
Proposed defaults (tune during implementation, not load-bearing numbers):
~16px at min zoom → ~26px at mid-zoom → ~40px at the max-zoom cap (~15).
Must animate smoothly during an active pinch/scroll-zoom gesture, not snap
between discrete sizes.

## Map interaction

- **Flat only**: pitch locked at 0 (no tilt gesture), bearing locked
  north-up (no rotate gesture) — pan and zoom are the only interactions.
  Deliberately different from Uncover Roads' map, which supports 3D
  buildings and tilt.
- **Max zoom capped around 15**, for two reasons: (1) this isn't a
  street-navigation product — city/neighborhood-level overview is the
  actual product; (2) pins are neighborhood-accurate, not address-accurate
  (see Neighborhood jitter below) — zooming to street level would expose
  that imprecision and undermine trust. Capping zoom before that threshold
  protects the design.
- **Matching min-zoom floor** so the user can't zoom out past roughly "the
  whole city + a margin" — same spirit as the pan-back behavior below,
  prevents wandering to unrelated parts of the world.
- **Empty-viewport auto-pull-back**: if the user pans somewhere with zero
  (or very few) visible pins, after ~3–4 seconds of no further interaction,
  the camera silently glides back toward the nearest *cluster* of pins —
  never a single specific pin, to avoid the app reading as if it's pushing
  one particular story. Fully cancelable: any pan/zoom/tap resets the
  timer. **No announcement, no toast** — it just happens.
- If the user's selected/detected location has no seeded data at all, the
  map simply shows nothing. No error state, no special messaging —
  consistent with the empty-viewport behavior above.

## Neighborhood jitter (backend-driven, UI consequence)

Multiple pins in the same neighborhood (e.g., 5 HSR stories) render
scattered randomly within that neighborhood's polygon/area — not at 5
distinct precise coordinates, since the backend only ever resolves a story
to a neighborhood-level gazetteer match (`city_events.neighborhood` is a
gazetteer id like `"hsr_layout"`), never a real geocoded point.

## The loading/reveal engagement mechanic

Backend crawls run every 30 min per city and cache results server-side; the
client does **not** dump all cached data the moment the map opens.

- Initial open: show a small starter set (5–10 pins)
- New pins reveal progressively via loading → eyebrow → active — the
  underlying data is already cached from whichever recent crawl cycle; the
  reveal pacing is a pure client-side choreography decision, not real fetch
  latency
- Two triggers for a new reveal batch: (1) tapping a pin open, (2) simply
  dwelling on the current map view for 1–2 seconds with no action
- Timing must be **irregular/randomized**, not a fixed rhythm — a
  mechanical/metronomic cadence reads as "gamed" rather than alive
- Concurrent: while a user is reading one popup, a different pin cluster
  elsewhere on screen can start its own loading cycle independently
- **Ethical guardrail**: this paces out real, already-fetched content — it
  must never fabricate content or falsely claim something is "breaking now"
  when it's stale. The "fresh" fire-mark stays tied to real data recency
  even though the reveal *pacing* itself is artificial.

## Popup content

- Title (Fraunces) + one-line subtitle (IBM Plex Sans) — enough to convey
  the full story without leaving the map
- Category tag — plain text, no color-coding, matches the single-tone icon
  system
- Real timestamp (e.g., "18 min ago")
- "Source" button — the only way to reach the original article
- Tap a pin → small point burst (gamification layer, see original v1
  spec); tap "Source" → larger bonus. Each pin collectible once
  (`collected_events` table, anonymous Supabase auth — see original spec's
  Points ledger section, unchanged by this doc).

## Deferred / open

- Exact zoom-level size breakpoints (16/26/40px, ~15 cap) are proposed
  defaults — tune during implementation against a real device.
- Whether "Selected" needs treatment beyond size (bring-to-front z-index,
  shadow increase) — not yet specified.
- The splash/city-picker/onboarding screens sketched earlier in the design
  conversation predate this visual system (they used different palette
  attempts) — need a pass to bring them in line with this doc before build.
