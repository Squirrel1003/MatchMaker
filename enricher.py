"""
Start-time enrichment for matched pairs.

For each Pair, resolves the underlying real-world event's scheduled start time
from ESPN scoreboards first for sports, PandaScore first for esports, and
Kalshi/Polymarket metadata as fallbacks.

Pairs whose underlying event cannot be resolved retain event_start_unix = None.
"""

import difflib
import re
import sys
from datetime import datetime, timezone
from datetime import date as datetime_date
from typing import Optional
from zoneinfo import ZoneInfo

from clients.espn import fetch_scoreboard
from clients.pandascore import fetch_upcoming_matches
from config import ESPN_SPORT_MAP, PANDASCORE_GAME_MAP
from matcher import _team_similarity
from models import Pair
from parser import parse_kalshi_market_ticker, parse_polymarket_slug


# Minimum combined similarity (both sides) to accept an enrichment match.
# Same scoring scale as the matcher: 1.0 per side = exact match.
_ENRICH_THRESHOLD = 1.4
_KALSHI_TIME_HINT_RE = re.compile(r"^\d{2}[A-Z]{3}\d{2}(\d{4})")
_EASTERN_TZ = ZoneInfo("America/New_York")


# ---------------------------------------------------------------------------
# Time parsing
# ---------------------------------------------------------------------------

def parse_iso_to_unix(iso_str: str) -> Optional[int]:
    """Convert an ISO 8601 timestamp to integer Unix seconds. Returns None on error."""
    if not iso_str:
        return None
    try:
        s = iso_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except (ValueError, TypeError):
        return None


def _build_slug_start_index(poly_event_data: list[dict]) -> dict[str, int]:
    """Build slug -> Unix start time from Polymarket Gamma startDate values."""
    starts: dict[str, int] = {}
    for ev in poly_event_data:
        slug = ev.get("slug", "")
        ts = parse_iso_to_unix(ev.get("start_date_iso", ""))
        if slug and ts is not None:
            starts[slug] = ts
    return starts


# ---------------------------------------------------------------------------
# ESPN lookup
# ---------------------------------------------------------------------------

def _competitor_labels(comp: dict) -> list[list[str]]:
    """
    Return candidate label strings for each competitor in an ESPN competition.
    Labels include team abbreviations, team names, and athlete names.
    """
    labels_per_competitor: list[list[str]] = []
    for competitor in comp.get("competitors", []):
        team = competitor.get("team") or {}
        athlete = competitor.get("athlete") or {}
        candidates = [
            competitor.get("name", ""),
            team.get("abbreviation", ""),
            team.get("displayName", ""),
            team.get("shortDisplayName", ""),
            team.get("name", ""),
            team.get("location", ""),
            athlete.get("displayName", ""),
            athlete.get("fullName", ""),
            athlete.get("shortName", ""),
            athlete.get("lastName", ""),
        ]
        labels_per_competitor.append([label for label in candidates if label])
    return labels_per_competitor


def _normalise_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _best_label_match(query: str, labels: list[str]) -> float:
    """Return the best similarity score between `query` and any candidate label."""
    if not query or not labels:
        return 0.0

    query_norm = _normalise_text(query)
    best = 0.0
    for label in labels:
        label_norm = _normalise_text(label)
        if not query_norm or not label_norm:
            continue
        if query_norm == label_norm:
            best = max(best, 1.0)
        elif query_norm in label_norm or label_norm in query_norm:
            best = max(best, 0.85)
        else:
            query_words = set(query_norm.split())
            label_words = set(label_norm.split())
            overlap = query_words & label_words
            if overlap:
                best = max(best, 0.75 * len(overlap) / max(len(query_words), len(label_words)))
            best = max(best, difflib.SequenceMatcher(None, query_norm, label_norm).ratio())

        # Preserve existing alias behavior for team-code abbreviation matches.
        best = max(best, _team_similarity(query, label))
    return best


def _score_competition(
    comp: dict,
    queries_team1: list[str],
    queries_team2: list[str],
) -> float:
    labels_per_competitor = _competitor_labels(comp)
    if len(labels_per_competitor) < 2:
        return 0.0

    labels_a, labels_b = labels_per_competitor[0], labels_per_competitor[1]
    score_t1_a = max((_best_label_match(q, labels_a) for q in queries_team1), default=0.0)
    score_t1_b = max((_best_label_match(q, labels_b) for q in queries_team1), default=0.0)
    score_t2_a = max((_best_label_match(q, labels_a) for q in queries_team2), default=0.0)
    score_t2_b = max((_best_label_match(q, labels_b) for q in queries_team2), default=0.0)
    return max(score_t1_a + score_t2_b, score_t1_b + score_t2_a)


def _kalshi_time_hint_minutes(ticker: str) -> Optional[int]:
    """
    Some Kalshi tickers include HHMM immediately after the date segment
    (notably MLB). Return that as minutes after UTC midnight when present.
    """
    parsed = parse_kalshi_market_ticker(ticker)
    if not parsed:
        return None
    event_ticker, _ = parsed
    try:
        segment = event_ticker.split("-", 1)[1]
    except IndexError:
        return None

    match = _KALSHI_TIME_HINT_RE.match(segment)
    if not match:
        return None

    hhmm = match.group(1)
    hour = int(hhmm[:2])
    minute = int(hhmm[2:])
    if hour > 23 or minute > 59:
        return None
    return hour * 60 + minute


def _time_distance_minutes(candidate_iso: str, target_minutes: Optional[int]) -> int:
    if target_minutes is None:
        return 0
    ts = parse_iso_to_unix(candidate_iso)
    if ts is None:
        return 24 * 60
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    candidate_minutes = dt.hour * 60 + dt.minute
    diff = abs(candidate_minutes - target_minutes)
    return min(diff, 24 * 60 - diff)


def _kalshi_ticker_start_unix(
    ticker: str,
    iso_date: str,
    source_tz: timezone | ZoneInfo = timezone.utc,
) -> Optional[int]:
    """Build a Unix timestamp from the date and embedded HHMM in a Kalshi ticker."""
    minutes = _kalshi_time_hint_minutes(ticker)
    if minutes is None:
        return None
    try:
        event_date = datetime_date.fromisoformat(iso_date)
    except ValueError:
        return None
    dt = datetime(
        event_date.year,
        event_date.month,
        event_date.day,
        minutes // 60,
        minutes % 60,
        tzinfo=source_tz,
    )
    return int(dt.timestamp())


def _espn_lookup(
    sport_path: str,
    date: str,
    queries_team1: list[str],
    queries_team2: list[str],
    time_hint_minutes: Optional[int] = None,
) -> Optional[int]:
    """
    Look up a competition on ESPN and return its start time as Unix seconds.

    queries_team1 / queries_team2 are candidate names or codes for each side
    (Polymarket code, Kalshi team code, and Kalshi yes_sub_title when present).
    """
    yyyymmdd = date.replace("-", "")
    competitions = fetch_scoreboard(sport_path, yyyymmdd)
    if not competitions:
        return None

    best_rank: tuple[float, int] = (0.0, -(24 * 60))
    best_iso: Optional[str] = None

    for comp in competitions:
        start_iso = comp.get("startDate") or comp.get("date")
        score = _score_competition(comp, queries_team1, queries_team2)
        rank = (score, -_time_distance_minutes(start_iso or "", time_hint_minutes))
        if rank > best_rank:
            best_rank = rank
            best_iso = start_iso

    if best_rank[0] >= _ENRICH_THRESHOLD and best_iso:
        return parse_iso_to_unix(best_iso)
    return None


# ---------------------------------------------------------------------------
# PandaScore lookup
# ---------------------------------------------------------------------------

def _pandascore_lookup(
    game: str,
    date: str,
    queries_team1: list[str],
    queries_team2: list[str],
) -> Optional[int]:
    """
    Look up an upcoming esports match on PandaScore and return its start time.

    PandaScore provides ISO timestamps (`begin_at` / `scheduled_at`) that include
    timezone information, so parse them directly instead of treating them as a
    local clock time.
    """
    matches = fetch_upcoming_matches(game)
    if not matches:
        return None

    best_score = 0.0
    best_iso: Optional[str] = None

    for match in matches:
        begin_at = match.get("begin_at") or match.get("scheduled_at")
        ts = parse_iso_to_unix(begin_at or "")
        if ts is None:
            continue
        start_dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        if start_dt.date().isoformat() != date:
            continue

        opponents = match.get("opponents") or []
        if len(opponents) < 2:
            continue

        labels_per_side: list[list[str]] = []
        for opponent_ref in opponents:
            opponent = opponent_ref.get("opponent") or {}
            labels_per_side.append([
                label
                for label in (opponent.get("acronym", ""), opponent.get("name", ""))
                if label
            ])

        if len(labels_per_side) < 2:
            continue

        labels_a, labels_b = labels_per_side[0], labels_per_side[1]
        score_t1_a = max((_best_label_match(q, labels_a) for q in queries_team1), default=0.0)
        score_t1_b = max((_best_label_match(q, labels_b) for q in queries_team1), default=0.0)
        score_t2_a = max((_best_label_match(q, labels_a) for q in queries_team2), default=0.0)
        score_t2_b = max((_best_label_match(q, labels_b) for q in queries_team2), default=0.0)
        score = max(score_t1_a + score_t2_b, score_t1_b + score_t2_a)

        if score > best_score:
            best_score = score
            best_iso = begin_at

    if best_score >= _ENRICH_THRESHOLD and best_iso:
        return parse_iso_to_unix(best_iso)
    return None


# ---------------------------------------------------------------------------
# Kalshi fallback
# ---------------------------------------------------------------------------

def _build_market_index(raw_kalshi_markets: list[dict]) -> dict[str, dict]:
    """ticker -> raw Kalshi market metadata for quick lookup."""
    return {
        market.get("ticker", ""): market
        for market in raw_kalshi_markets
        if market.get("ticker")
    }


def _kalshi_market_start(raw_market: Optional[dict]) -> Optional[int]:
    """Use Kalshi market occurrence/expiration metadata as a fallback."""
    if not raw_market:
        return None
    for field in (
        "expected_expiration_time",
        "occurrence_datetime",
        "close_time",
        "expiration_time",
        "latest_expiration_time",
    ):
        ts = parse_iso_to_unix(raw_market.get(field, ""))
        if ts is not None:
            return ts
    return None


# ---------------------------------------------------------------------------
# Top-level entry point
# ---------------------------------------------------------------------------

def enrich_with_start_times(
    pairs: list[Pair],
    poly_event_data: Optional[list[dict]] = None,
    raw_kalshi_markets: Optional[list[dict]] = None,
) -> list[Pair]:
    """
    Populate `event_start_unix` on each Pair where possible.

    Resolution order:
      1. ESPN scoreboard lookup for supported sport/date groups.
      2. PandaScore lookup for esports.
      3. Kalshi ticker HHMM when present (Eastern for esports, UTC otherwise).
      4. Kalshi market expected occurrence/expiration metadata.
      5. Polymarket Gamma startDate from the existing event fetch.
    """
    slug_starts = _build_slug_start_index(poly_event_data or [])
    market_idx = _build_market_index(raw_kalshi_markets or [])

    enriched = 0
    unresolved = 0
    source_counts = {
        "polymarket": 0,
        "espn": 0,
        "pandascore": 0,
        "kalshi_ticker": 0,
        "kalshi": 0,
    }

    for pair in pairs:
        game = parse_polymarket_slug(pair.polymarket_slug)
        if not game:
            unresolved += 1
            continue

        market1 = market_idx.get(pair.kalshi_ticker)
        market2 = market_idx.get(pair.kalshi_ticker_alt)

        queries1 = [game.team1]
        queries2 = [game.team2]
        sub1 = (market1 or {}).get("yes_sub_title", "").strip()
        sub2 = (market2 or {}).get("yes_sub_title", "").strip()
        if sub1:
            queries1.append(sub1)
        if sub2:
            queries2.append(sub2)

        parsed1 = parse_kalshi_market_ticker(pair.kalshi_ticker)
        parsed2 = parse_kalshi_market_ticker(pair.kalshi_ticker_alt)
        if parsed1:
            queries1.append(parsed1[1])
        if parsed2:
            queries2.append(parsed2[1])

        if game.sport in ESPN_SPORT_MAP:
            ts = _espn_lookup(
                ESPN_SPORT_MAP[game.sport],
                game.date,
                queries1,
                queries2,
                _kalshi_time_hint_minutes(pair.kalshi_ticker),
            )
            if ts is not None:
                pair.event_start_unix = ts
                enriched += 1
                source_counts["espn"] += 1
                continue

        if game.sport in PANDASCORE_GAME_MAP:
            ts = _pandascore_lookup(
                PANDASCORE_GAME_MAP[game.sport],
                game.date,
                queries1,
                queries2,
            )
            if ts is not None:
                pair.event_start_unix = ts
                enriched += 1
                source_counts["pandascore"] += 1
                continue

        ticker_tz = _EASTERN_TZ if game.sport in PANDASCORE_GAME_MAP else timezone.utc
        ts = _kalshi_ticker_start_unix(pair.kalshi_ticker, game.date, ticker_tz)
        if ts is not None:
            pair.event_start_unix = ts
            enriched += 1
            source_counts["kalshi_ticker"] += 1
            continue

        ts = _kalshi_market_start(market1) or _kalshi_market_start(market2)
        if ts is not None:
            pair.event_start_unix = ts
            enriched += 1
            source_counts["kalshi"] += 1
            continue

        ts = slug_starts.get(pair.polymarket_slug)
        if ts is not None:
            pair.event_start_unix = ts
            enriched += 1
            source_counts["polymarket"] += 1
            continue

        unresolved += 1

    print(
        "  [enricher] "
        f"{enriched} enriched | {unresolved} unresolved | "
        f"polymarket={source_counts['polymarket']} "
        f"espn={source_counts['espn']} "
        f"pandascore={source_counts['pandascore']} "
        f"kalshi_ticker={source_counts['kalshi_ticker']} "
        f"kalshi={source_counts['kalshi']}",
        file=sys.stderr if unresolved else sys.stdout,
    )
    return pairs
