# v1.1.2 — released

Android: versionCode 15, versionName 1.1.2 — replaces the never-live v1.1.1
(pending review, cancel before submitting this one).
iOS: build 14, marketing version 1.1.2 — follows the live v1.1.0 directly
(v1.1.1 was never submitted to the App Store).

## What's in this release

- Many more local stories and viral moments added across all 7 cities
  (same content fix that was in the cancelled Android v1.1.1).
- Fixed a news card rendering bug on some Android devices (confirmed on a
  OnePlus 13T, fresh install) where the card appeared shifted to the side
  until tapped/swiped — a CSS cross-property composition issue, not
  present on Pixel. Fixed by having GSAP fully own the card's positioning
  instead of splitting it across two separate CSS properties.

## Verified before upload

- `.aab` signature matches prior releases (same SHA256 fingerprint) —
  Play Store will accept as a valid upgrade.
- Built artifact's bundled content checked directly (not just source
  files): card fix present, 383 pattern pins + 106 viral pins intact.
- `npx cap sync` re-run immediately before building, both Android and iOS
  bundles confirmed to contain the fix.
