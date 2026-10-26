# v1.1.3 — released

Android: versionCode 16, versionName 1.1.3 — follows the live v1.1.2.
iOS: build 15, marketing version 1.1.3 — follows the live v1.1.2.

Note: v1.1.2 was already submitted/live on both stores by the time this
was built — this release does NOT touch or replace that upload, it's a
clean new version on top of it.

## What's in this release

- Fixed: switching cities from the menu could freeze the map (blank
  screen, drawer stuck open) if you tapped the map while the zoom
  transition was still playing. MapLibre cancels an in-progress camera
  animation on any touch — map interaction is now locked for the
  duration of the city-switch transition and re-enabled once it
  settles, so there's no gesture available to interrupt it mid-flight.

## Verified before upload

- `.aab` signature matches prior releases (same SHA256 fingerprint).
- Built artifact's bundled content checked directly: both this fix and
  the v1.1.2 card-centering fix present, 383 pattern pins + 106 viral
  pins intact.
- `npx cap sync` re-run immediately before building, both Android and
  iOS bundles confirmed to contain the fix.
