"""What people type into YouTube search, from the public autocomplete endpoint.

Used only as a hint for topic ideas. No key, no personal data: only the series' seed phrases are
sent. Any failure returns an empty list, because topic generation works without it.
"""

from __future__ import annotations

import logging

import httpx

logger = logging.getLogger(__name__)

ENDPOINT = "https://suggestqueries.google.com/complete/search"


def suggestions(seeds: list[str], *, language: str = "hi", per_seed: int = 8, client: httpx.Client | None = None) -> list[str]:
    own = client is None
    http = client or httpx.Client(timeout=5)
    found: list[str] = []
    try:
        for seed in [s for s in seeds if s and s.strip()][:6]:
            try:
                response = http.get(ENDPOINT, params={"client": "firefox", "ds": "yt", "hl": language or "en", "q": seed.strip()})
                response.raise_for_status()
                data = response.json()
            except (httpx.HTTPError, ValueError) as exc:
                logger.info("Search suggestions unavailable for %r: %s", seed, exc)
                continue
            if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list):
                found += [str(item) for item in data[1][:per_seed] if isinstance(item, str)]
    finally:
        if own:
            http.close()
    return list(dict.fromkeys(found))
