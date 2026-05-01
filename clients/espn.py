"""
ESPN public scoreboard API client.

Returns competition objects for a given (sport, date). No authentication.
Module-level cache so repeated lookups for the same (sport, date) hit the API once.
"""

import sys
import threading
import requests

from config import ESPN_BASE_URL

_SESSION = requests.Session()
_SESSION.headers.update({
    "Accept": "application/json",
    "Accept-Encoding": "gzip, deflate",
})

_CACHE: dict[tuple[str, str], list[dict]] = {}
_CACHE_LOCK = threading.Lock()


def _fetch_tennis_event_competitions(
    sport_path: str,
    event: dict,
    date_yyyymmdd: str,
) -> list[dict]:
    """
    ESPN's tennis scoreboard returns tournament events without match-level
    competitions. The core event endpoint contains the individual matches.
    """
    if not sport_path.startswith("tennis/"):
        return []

    event_id = event.get("id", "")
    if not event_id:
        return []

    _, league = sport_path.split("/", 1)
    url = f"https://sports.core.api.espn.com/v2/sports/tennis/leagues/{league}/events/{event_id}"
    try:
        resp = _SESSION.get(url, params={"lang": "en", "region": "us"}, timeout=15)
        resp.raise_for_status()
        body = resp.json()
    except requests.RequestException as exc:
        print(f"  [espn] WARNING: failed tennis event={event_id}: {exc}", file=sys.stderr)
        return []

    iso_date = f"{date_yyyymmdd[:4]}-{date_yyyymmdd[4:6]}-{date_yyyymmdd[6:]}"
    return [
        comp
        for comp in body.get("competitions", [])
        if (comp.get("date") or "").startswith(iso_date)
    ]


def fetch_scoreboard(sport_path: str, date_yyyymmdd: str) -> list[dict]:
    """
    Fetch ESPN scoreboard competitions for a sport on a given date.

    sport_path: ESPN URL path fragment, e.g. "baseball/mlb"
    date_yyyymmdd: date in YYYYMMDD format (no dashes)

    Returns a flat list of competition dicts. Each competition contains
    `startDate` (ISO 8601) and a `competitors` array.
    """
    key = (sport_path, date_yyyymmdd)
    with _CACHE_LOCK:
        if key in _CACHE:
            return _CACHE[key]

    url = f"{ESPN_BASE_URL}/sports/{sport_path}/scoreboard"
    try:
        resp = _SESSION.get(url, params={"dates": date_yyyymmdd}, timeout=15)
        resp.raise_for_status()
        body = resp.json()
    except requests.RequestException as exc:
        print(f"  [espn] WARNING: failed {sport_path} {date_yyyymmdd}: {exc}", file=sys.stderr)
        with _CACHE_LOCK:
            _CACHE[key] = []
        return []

    competitions: list[dict] = []
    for event in body.get("events", []):
        event_competitions = event.get("competitions", [])
        if not event_competitions:
            event_competitions = _fetch_tennis_event_competitions(
                sport_path,
                event,
                date_yyyymmdd,
            )
        competitions.extend(event_competitions)

    with _CACHE_LOCK:
        _CACHE[key] = competitions
    return competitions
