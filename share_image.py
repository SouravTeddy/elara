"""Generates the branded PNG share-card image per story — what WhatsApp/
LinkedIn/X pull as the link preview (og:image / twitter:image) for a
GET /s/{story_id} link. Pure Pillow, no headless browser — matches the
design approved as an artifact:
https://claude.ai/code/artifact/5097b438-a548-48e9-9bf4-8fc57c6569fe

Card is drawn straight (not tilted) for rendering simplicity/reliability;
everything else — palette, type roles, the "Spotted on Elara" stamp —
matches the app's own design system.
"""
from __future__ import annotations
import os
import textwrap

from PIL import Image, ImageDraw, ImageFont

_FONT_DIR = os.path.join(os.path.dirname(__file__), "assets", "fonts")

_BG = (245, 235, 224)       # --bg
_INK = (74, 50, 34)         # --ink
_INK_TITLE = (28, 28, 28)   # sheet-title color
_INK_BODY_TEXT = (58, 53, 44)
_PIN_INK = (43, 43, 43)     # --pin-ink
_CARD = (255, 253, 248)     # --card
_TAG_TEXT = (82, 77, 68)
_META_TEXT = (138, 106, 78)  # --ink-body

W, H = 1200, 630


def _font(path: str, size: int, variation: str | None = None) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(os.path.join(_FONT_DIR, path), size)
    if variation:
        f.set_variation_by_name(variation)
    return f


def _wrap_to_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int, max_lines: int) -> list[str]:
    """Greedy word-wrap by measured pixel width (not character count, which
    misjudges a variable-width font badly), truncating with an ellipsis on
    the last line if it doesn't all fit."""
    def _split_overlong(word: str) -> list[str]:
        # A single "word" wider than the whole line (shouldn't happen with
        # real sentence text, but a stray URL-like blob could) — break it
        # by character instead of letting it overflow the card.
        if draw.textlength(word, font=font) <= max_width:
            return [word]
        chunk, out = "", []
        for ch in word:
            if draw.textlength(chunk + ch, font=font) <= max_width:
                chunk += ch
            else:
                out.append(chunk)
                chunk = ch
        if chunk:
            out.append(chunk)
        return out

    words = [piece for w in text.split() for piece in _split_overlong(w)]
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if draw.textlength(candidate, font=font) <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
            if len(lines) == max_lines:
                break
        if len(lines) == max_lines:
            break
    if len(lines) < max_lines and current:
        lines.append(current)

    if len(lines) == max_lines and words:
        # did we actually fit everything, or did we truncate? Re-check by
        # rejoining consumed words vs total.
        consumed = " ".join(lines).split()
        if len(consumed) < len(words):
            last = lines[-1]
            while draw.textlength(last + "…", font=font) > max_width and len(last) > 1:
                last = last[:-1].rstrip()
            lines[-1] = last + "…"
    return lines


def render_share_image(item: dict) -> bytes:
    img = Image.new("RGB", (W, H), _BG)
    draw = ImageDraw.Draw(img)

    fredoka_bold = _font("Fredoka-Variable.ttf", 30, "Bold")
    plex_mono_semibold_sm = _font("IBMPlexMono-SemiBold.ttf", 17)
    plex_sans_semibold_headline = _font("IBMPlexSans-Variable.ttf", 40, "SemiBold")
    plex_sans_regular_body = _font("IBMPlexSans-Variable.ttf", 22)
    plex_mono_medium = _font("IBMPlexMono-Medium.ttf", 16)
    plex_mono_semibold_stamp = _font("IBMPlexMono-SemiBold.ttf", 19)

    # ---- wordmark (pin dot + "Elara") top-left ----
    pin_cx, pin_cy = 46, 40
    draw.ellipse([pin_cx - 9, pin_cy - 9, pin_cx + 9, pin_cy + 9], outline=_PIN_INK, width=3)
    draw.ellipse([pin_cx - 3, pin_cy - 3, pin_cx + 3, pin_cy + 3], fill=_PIN_INK)
    draw.text((66, 24), "Elara", font=fredoka_bold, fill=_INK)

    # ---- inner card ----
    card_box = (46, 92, W - 46, H - 92)
    draw.rounded_rectangle(card_box, radius=8, fill=_CARD, outline=_PIN_INK, width=3)

    pad_x, pad_y = 40, 34
    cx0, cy0 = card_box[0] + pad_x, card_box[1] + pad_y
    cx1 = card_box[2] - pad_x

    # category tag pill
    category = (item.get("category") or "news").capitalize()
    tag_w = draw.textlength(category.upper(), font=plex_mono_semibold_sm) + 28
    draw.rounded_rectangle([cx0, cy0, cx0 + tag_w, cy0 + 34], radius=17, fill=_BG, outline=_PIN_INK, width=2)
    draw.text((cx0 + 14, cy0 + 8), category.upper(), font=plex_mono_semibold_sm, fill=_TAG_TEXT)

    y = cy0 + 34 + 22

    # headline, up to 3 lines
    headline = item.get("headline") or ""
    headline_lines = _wrap_to_width(draw, headline, plex_sans_semibold_headline, cx1 - cx0, 3)
    for line in headline_lines:
        draw.text((cx0, y), line, font=plex_sans_semibold_headline, fill=_INK_TITLE)
        y += 50
    y += 8

    # subtitle, up to 2 lines
    subtitle = item.get("subtitle") or ""
    subtitle_lines = _wrap_to_width(draw, subtitle, plex_sans_regular_body, cx1 - cx0, 2)
    for line in subtitle_lines:
        draw.text((cx0, y), line, font=plex_sans_regular_body, fill=_INK_BODY_TEXT)
        y += 32

    # meta line, pinned near the card's bottom
    neighborhood = (item.get("neighborhood") or "").replace("_", " ").title()
    meta = f"{neighborhood}  ·  Elara · Bangalore" if neighborhood else "Elara · Bangalore"
    draw.text((cx0, card_box[3] - pad_y - 20), meta, font=plex_mono_medium, fill=_META_TEXT)

    # ---- "Spotted on Elara" stamp, bottom-right, slightly rotated ----
    stamp_text = "SPOTTED ON ELARA"
    stamp_w = int(draw.textlength(stamp_text, font=plex_mono_semibold_stamp)) + 36
    stamp_h = 46
    stamp_img = Image.new("RGBA", (stamp_w, stamp_h), (0, 0, 0, 0))
    stamp_draw = ImageDraw.Draw(stamp_img)
    stamp_draw.rounded_rectangle([0, 0, stamp_w - 1, stamp_h - 1], radius=5, fill=_CARD, outline=_PIN_INK, width=3)
    stamp_draw.text((18, 13), stamp_text, font=plex_mono_semibold_stamp, fill=_PIN_INK)
    stamp_img = stamp_img.rotate(-3, expand=True, resample=Image.BICUBIC)
    img.paste(stamp_img, (W - 40 - stamp_img.width, H - 30 - stamp_img.height), stamp_img)

    from io import BytesIO
    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
