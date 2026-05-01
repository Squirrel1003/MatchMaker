"""
Kalshi Trade API v2 client.

Fetches markets for all known sports game series.
Kalshi uses cursor-based pagination.
"""

import sys
import time
import requests

from config import KALSHI_BASE_URL, KNOWN_GAME_SERIES, KALSHI_PAGE_SIZE

_SESSION = requests.Session()
_SESSION.headers.update({"Accept": "application/json"})


def _get_markets(params: dict) -> tuple[list[dict], str]:
    """
    Single page fetch from /markets.
    Returns (markets_list, next_cursor).
    """
    url = f"{KALSHI_BASE_URL}/markets"
    resp = _SESSION.get(url, params=params, timeout=20)
    resp.raise_for_status()
    body = resp.json()
    markets = body.get("markets", [])
    cursor = body.get("cursor", "")
    return markets, cursor


def fetch_series_markets(series_ticker: str) -> list[dict]:
    """
    Fetch all markets for a single Kalshi series, handling cursor pagination.

    Returns a flat list of raw market dicts.
    """
    results: list[dict] = []
    cursor: str = ""

    while True:
        params: dict = {
            "series_ticker": series_ticker,
            "status": "open",
            "limit": KALSHI_PAGE_SIZE,
        }
        if cursor:
            params["cursor"] = cursor

        try:
            markets, next_cursor = _get_markets(params)
        except requests.RequestException as exc:
            print(
                f"  [kalshi] WARNING: failed to fetch series={series_ticker}: {exc}",
                file=sys.stderr,
            )
            break

        results.extend(markets)

        if not next_cursor or len(markets) < KALSHI_PAGE_SIZE:
            break
        cursor = next_cursor

    return results


def fetch_all_game_markets(series_list: list[str] = KNOWN_GAME_SERIES) -> list[dict]:
    """
    Aggregate markets across all known Kalshi sports game series sequentially.

    Kalshi's rate limiter is sensitive enough that even low-concurrency parallel
    fetches trigger 429s when called alongside other concurrent network activity.
    Sequential fetching is fast enough given the status=open filter keeps
    per-series page counts very low.
    """
    all_markets: list[dict] = []
    for series in series_list:
        markets = fetch_series_markets(series)
        if markets:
            print(f"  [kalshi] {series}: {len(markets)} markets")
        all_markets.extend(markets)
        time.sleep(0.3)  # stay within Kalshi rate limits
    return all_markets
