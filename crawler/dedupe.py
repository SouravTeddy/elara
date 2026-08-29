from __future__ import annotations
from difflib import SequenceMatcher
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

_TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "ref",
}


def canonical_url(url: str) -> str:
    parsed = urlparse(url)
    kept_params = [
        (k, v) for k, v in parse_qsl(parsed.query) if k not in _TRACKING_PARAMS
    ]
    return urlunparse(parsed._replace(query=urlencode(kept_params), fragment=""))


def _normalize_title(title: str) -> str:
    return " ".join(title.lower().split())


def title_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, _normalize_title(a), _normalize_title(b)).ratio()


def is_duplicate(
    title: str,
    url: str,
    seen_urls: set[str],
    seen_titles: list[str],
    threshold: float = 0.83,
) -> bool:
    if canonical_url(url) in seen_urls:
        return True
    return any(title_similarity(title, seen) >= threshold for seen in seen_titles)
