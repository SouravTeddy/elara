from __future__ import annotations

import requests
import trafilatura

_USER_AGENT = "Mozilla/5.0 (compatible; SthanBot/0.1; +https://sthan.app)"


def fetch_article_text(url: str, timeout: int = 10) -> str | None:
    try:
        response = requests.get(
            url, headers={"User-Agent": _USER_AGENT}, timeout=timeout
        )
        response.raise_for_status()
    except requests.RequestException:
        return None

    extracted = trafilatura.extract(response.text)
    if not extracted:
        return None
    return extracted
