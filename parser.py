"""
Parsing logic for Polymarket slugs and Kalshi tickers.

Polymarket game slug format:
    {sport}-{team1}-{team2}-{YYYY-MM-DD}
    e.g. "lol-sk-th-2026-03-29", "ufc-bru15-ale57-2026-03-28"

Kalshi event ticker format:
    KX{SPORT}-{YY}{MON}{DD}{MATCH_ID}
    e.g. "KXLOLGAME-26MAR29THSK"

Kalshi market ticker format:
    {event_ticker}-{TEAM_CODE}
    e.g. "KXLOLGAME-26MAR29THSK-SK"
"""

import re
from typing import Optional

from config import SPORT_MAP, SERIES_TO_SPORT, MONTH_MAP
from models import PolymarketGame, KalshiMarket, KalshiEvent

# ISO date at the tail of a Polymarket slug: YYYY-MM-DD
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Kalshi date segment: {YY}{MON}{DD} e.g. "26MAR29"
_KALSHI_DATE_RE = re.compile(r"^(\d{2})([A-Z]{3})(\d{2})")


# ---------------------------------------------------------------------------
# Polymarket
# ---------------------------------------------------------------------------

def parse_polymarket_slug(slug: str) -> Optional[PolymarketGame]:
    """
    Parse a Polymarket event slug into a PolymarketGame if it matches the
    head-to-head game pattern {sport}-{team1}-{team2}-{YYYY-MM-DD}.

    Returns None if the slug does not match (e.g. futures, championship odds).
    """
    parts = slug.split("-")
    # Minimum: sport + team1 + team2 + YYYY + MM + DD = 6 parts
    if len(parts) < 6:
        return None

    # The last three parts must form an ISO date
    date_str = "-".join(parts[-3:])
    if not _ISO_DATE_RE.match(date_str):
        return None

    body = parts[:-3]  # everything before the date

    if len(body) < 3:
        return None

    sport = body[0]
    if sport not in SPORT_MAP:
        return None

    team_parts = body[1:]  # everything between sport prefix and date
    if len(team_parts) < 2:
        return None

    # team1 absorbs all but the last segment to handle hyphenated codes
    team1 = "-".join(team_parts[:-1])
    team2 = team_parts[-1]

    return PolymarketGame(
        slug=slug,
        sport=sport,
        team1=team1,
        team2=team2,
        date=date_str,
    )


# ---------------------------------------------------------------------------
# Kalshi
# ---------------------------------------------------------------------------

def _parse_kalshi_date(segment: str) -> Optional[str]:
    """
    Parse the date portion at the start of a Kalshi ticker's second segment.

    "26MAR29THSK" -> "2026-03-29"
    "26MAR28THABRA" -> "2026-03-28"
    """
    m = _KALSHI_DATE_RE.match(segment)
    if not m:
        return None
    yy, mon_abbr, dd = m.group(1), m.group(2), m.group(3)
    month_num = MONTH_MAP.get(mon_abbr)
    if not month_num:
        return None
    year = 2000 + int(yy)
    return f"{year}-{month_num:02d}-{int(dd):02d}"


def parse_kalshi_event_ticker(event_ticker: str) -> Optional[tuple]:
    """
    Parse a Kalshi event ticker into (series, date).

    "KXLOLGAME-26MAR29THSK" -> ("KXLOLGAME", "2026-03-29")
    Returns None if parsing fails or series is unrecognised.
    """
    parts = event_ticker.split("-", 1)
    if len(parts) != 2:
        return None
    series = parts[0]
    if series not in SERIES_TO_SPORT:
        return None
    date = _parse_kalshi_date(parts[1])
    if not date:
        return None
    return series, date


def parse_kalshi_market_ticker(ticker: str) -> Optional[tuple]:
    """
    Split a Kalshi market ticker into (event_ticker, team_code).

    "KXLOLGAME-26MAR29THSK-SK" -> ("KXLOLGAME-26MAR29THSK", "SK")
    Returns None if the ticker has fewer than two dash-separated segments.
    """
    idx = ticker.rfind("-")
    if idx == -1:
        return None
    event_ticker = ticker[:idx]
    team_code = ticker[idx + 1:].upper()
    # A valid market ticker must have at least two parts (event + team)
    if "-" not in event_ticker:
        return None
    return event_ticker, team_code


def build_kalshi_event(
    event_ticker: str,
    raw_markets: list[dict],
) -> Optional[KalshiEvent]:
    """
    Build a KalshiEvent from an event ticker string and the list of raw
    market dicts that belong to it (already filtered to this event).
    """
    parsed = parse_kalshi_event_ticker(event_ticker)
    if not parsed:
        return None
    series, date = parsed
    sport = SERIES_TO_SPORT[series]

    markets = []
    for m in raw_markets:
        ticker = m.get("ticker", "")
        market_parsed = parse_kalshi_market_ticker(ticker)
        if not market_parsed:
            continue
        _, team_code = market_parsed
        markets.append(
            KalshiMarket(
                ticker=ticker,
                event_ticker=event_ticker,
                team_code=team_code,
                series=series,
                sport=sport,
                date=date,
            )
        )

    return KalshiEvent(
        event_ticker=event_ticker,
        series=series,
        sport=sport,
        date=date,
        markets=markets,
    )
