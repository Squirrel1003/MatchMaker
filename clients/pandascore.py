"""
PandaScore esports API client.

Fetches upcoming matches per game (LOL, CS:GO, Dota 2, Valorant). Uses Bearer
token auth via the PANDASCORE_API_KEY environment variable. If the key is not
set, the client logs a single warning and returns [] for every call so esports
pairs cleanly fall through to event_start_unix = None.

Module-level cache: one fetch per game per process run.
"""

import os
import sys
import threading
import requests

from config import PANDASCORE_BASE_URL

_API_KEY = os.environ.get("PANDASCORE_API_KEY", "").strip()

_SESSION = requests.Session()
_SESSION.headers.update({
    "Accept": "application/json",
    "Accept-Encoding": "gzip, deflate",
})
if _API_KEY:
    _SESSION.headers.update({"Authorization": f"Bearer {_API_KEY}"})

_CACHE: dict[str, list[dict]] = {}
_CACHE_LOCK = threading.Lock()
_WARNED_NO_KEY = False


def _warn_missing_key() -> None:
    global _WARNED_NO_KEY
    if not _WARNED_NO_KEY:
        print(
            "  [pandascore] WARNING: PANDASCORE_API_KEY not set; "
            "esports event_start_unix values will be null",
            file=sys.stderr,
        )
        _WARNED_NO_KEY = True


def fetch_upcoming_matches(game: str) -> list[dict]:
    """
    Fetch all upcoming matches for a given PandaScore game path
    (e.g. "lol", "csgo", "dota2", "valorant").

    Returns a flat list of match dicts. Each match contains `begin_at`
    (ISO 8601) and an `opponents` array.
    """
    if not _API_KEY:
        _warn_missing_key()
        return []

    with _CACHE_LOCK:
        if game in _CACHE:
            return _CACHE[game]

    url = f"{PANDASCORE_BASE_URL}/{game}/matches/upcoming"
    matches: list[dict] = []
    page = 1

    while True:
        try:
            resp = _SESSION.get(
                url,
                params={"per_page": 100, "page": page},
                timeout=15,
            )
            resp.raise_for_status()
            page_data = resp.json()
        except requests.RequestException as exc:
            print(f"  [pandascore] WARNING: failed {game} page={page}: {exc}", file=sys.stderr)
            break

        if not isinstance(page_data, list) or not page_data:
            break

        matches.extend(page_data)
        if len(page_data) < 100:
            break
        page += 1
        if page > 20:  # safety bound — 2,000 upcoming matches is plenty
            break

    with _CACHE_LOCK:
        _CACHE[game] = matches
    return matches
