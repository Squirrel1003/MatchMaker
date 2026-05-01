"""
Core matching logic: pairs Polymarket game slugs with Kalshi market tickers.

Two-stage algorithm:

Stage 1 — ticker code matching (fast, high-confidence):
  1. Build a Kalshi event index grouped by (sport, date).
  2. For each Polymarket game slug, look up candidates by (sport, date).
  3. Score each candidate using team code string similarity.
  4. Greedy 1:1 bipartite assignment above a confidence threshold.

Stage 2 — title name matching (for games stage 1 missed):
  1. Take unmatched Polymarket games and unassigned Kalshi events.
  2. For each (sport, date) group, compare the full event titles.
  3. Extract combatant names from the Polymarket title; match against
     each Kalshi market's yes_sub_title to determine the correct ordering.
  4. Greedy 1:1 assignment above a separate (lower) title threshold.
"""

import difflib
from collections import defaultdict
from typing import Optional

from config import SERIES_TO_SPORT, FUZZY_THRESHOLD, TEAM_CODE_ALIASES
from models import KalshiMarket, KalshiEvent, PolymarketGame, Pair
from parser import (
    parse_polymarket_slug,
    parse_kalshi_market_ticker,
    parse_kalshi_event_ticker,
)


# ---------------------------------------------------------------------------
# Index construction
# ---------------------------------------------------------------------------

def build_kalshi_index(raw_markets: list[dict]) -> dict[str, KalshiEvent]:
    """
    Convert a flat list of raw Kalshi market dicts into a dict of KalshiEvent
    objects keyed by event_ticker.

    Markets belonging to the same event are grouped together.
    Markets for unrecognised series or with unparseable tickers are skipped.
    """
    events: dict[str, KalshiEvent] = {}

    for raw in raw_markets:
        ticker = raw.get("ticker", "")
        parsed_market = parse_kalshi_market_ticker(ticker)
        if not parsed_market:
            continue
        event_ticker, team_code = parsed_market

        parsed_event = parse_kalshi_event_ticker(event_ticker)
        if not parsed_event:
            continue
        series, date = parsed_event

        sport = SERIES_TO_SPORT.get(series)
        if not sport:
            continue

        if event_ticker not in events:
            events[event_ticker] = KalshiEvent(
                event_ticker=event_ticker,
                series=series,
                sport=sport,
                date=date,
                title=raw.get("title", ""),
                markets=[],
            )

        events[event_ticker].markets.append(
            KalshiMarket(
                ticker=ticker,
                event_ticker=event_ticker,
                team_code=team_code,
                series=series,
                sport=sport,
                date=date,
                yes_sub_title=raw.get("yes_sub_title", ""),
            )
        )

    return events


def _index_by_sport_date(
    events: dict[str, KalshiEvent],
) -> dict[tuple, list[KalshiEvent]]:
    """Group KalshiEvent objects by (sport, date) for fast candidate lookup."""
    idx: dict[tuple, list[KalshiEvent]] = defaultdict(list)
    for ev in events.values():
        idx[(ev.sport, ev.date)].append(ev)
    return idx


# ---------------------------------------------------------------------------
# Team code matching
# ---------------------------------------------------------------------------

def _team_similarity(poly_team: str, kalshi_code: str) -> float:
    """
    Score how well a Polymarket team token matches a Kalshi team code.

    Checks in order:
      0. Alias table lookup (handles irreconcilable abbreviation differences) -> 1.0
      1. Exact case-insensitive equality                                      -> 1.0
      2. One is a prefix of the other                                         -> 0.9
      3. difflib SequenceMatcher ratio                                        -> raw ratio
    """
    pt = poly_team.upper()
    kc = kalshi_code.upper()

    # Alias table: resolve known divergent codes before any string comparison
    canonical = TEAM_CODE_ALIASES.get(poly_team.lower())
    if canonical and canonical == kc:
        return 1.0

    if pt == kc:
        return 1.0

    if pt.startswith(kc) or kc.startswith(pt):
        return 0.9

    return difflib.SequenceMatcher(None, pt, kc).ratio()


def _best_market_for_team(
    poly_team: str,
    markets: list[KalshiMarket],
    exclude: Optional[KalshiMarket] = None,
) -> Optional[KalshiMarket]:
    """
    Return the KalshiMarket whose team_code best matches `poly_team`,
    optionally excluding one already-assigned market.
    """
    best_score = -1.0
    best_market: Optional[KalshiMarket] = None

    for m in markets:
        if exclude and m.ticker == exclude.ticker:
            continue
        score = _team_similarity(poly_team, m.team_code)
        if score > best_score:
            best_score = score
            best_market = m

    if best_score >= FUZZY_THRESHOLD:
        return best_market
    return None


# Minimum combined similarity score (sum of both team scores, max 2.0)
# to accept a Polymarket <-> Kalshi event pairing.
# Exact 3-letter code match on both teams = 2.0; threshold rejects noise.
_MATCH_SCORE_THRESHOLD = 1.4


# ---------------------------------------------------------------------------
# Per-game scoring
# ---------------------------------------------------------------------------

def _score_event_match(
    poly: PolymarketGame,
    event: KalshiEvent,
) -> tuple[float, Optional[tuple]]:
    """
    Return (best_score, (market_for_team1, market_for_team2)) for the given
    Polymarket game and Kalshi event.

    Tries both assignment directions for 2-market events.
    Returns (0.0, None) if the event has fewer than 2 markets.
    """
    markets = event.markets
    if len(markets) < 2:
        return 0.0, None

    team1, team2 = poly.team1, poly.team2

    if len(markets) == 2:
        mA, mB = markets[0], markets[1]
        s_t1A = _team_similarity(team1, mA.team_code)
        s_t1B = _team_similarity(team1, mB.team_code)
        s_t2A = _team_similarity(team2, mA.team_code)
        s_t2B = _team_similarity(team2, mB.team_code)

        score_AB = s_t1A + s_t2B
        score_BA = s_t1B + s_t2A

        if score_AB >= score_BA:
            return score_AB, (mA, mB)
        else:
            return score_BA, (mB, mA)

    # > 2 markets: greedy best-first
    m1 = _best_market_for_team(team1, markets)
    if not m1:
        return 0.0, None
    m2 = _best_market_for_team(team2, markets, exclude=m1)
    if not m2 or m2.ticker == m1.ticker:
        return 0.0, None
    score = _team_similarity(team1, m1.team_code) + _team_similarity(team2, m2.team_code)
    return score, (m1, m2)


# ---------------------------------------------------------------------------
# Top-level entry point
# ---------------------------------------------------------------------------

def _run_stage1(
    games: list[PolymarketGame],
    sport_date_idx: dict[tuple, list[KalshiEvent]],
) -> tuple[list[Pair], list[PolymarketGame], set[str]]:
    """
    Stage 1: ticker-code matching.

    Returns (pairs, unmatched_games, used_kalshi_event_tickers).
    """
    candidates: list[tuple[float, PolymarketGame, KalshiEvent, tuple]] = []
    for game in games:
        events = sport_date_idx.get((game.sport, game.date), [])
        for event in events:
            score, assignment = _score_event_match(game, event)
            if score >= _MATCH_SCORE_THRESHOLD and assignment:
                candidates.append((score, game, event, assignment))

    candidates.sort(key=lambda x: x[0], reverse=True)

    used_poly: set[str] = set()
    used_kalshi: set[str] = set()
    pairs: list[Pair] = []

    for score, game, event, (m1, m2) in candidates:
        if game.slug in used_poly or event.event_ticker in used_kalshi:
            continue
        used_poly.add(game.slug)
        used_kalshi.add(event.event_ticker)
        pairs.append(Pair(
            polymarket_slug=game.slug,
            kalshi_ticker=m1.ticker,
            kalshi_ticker_alt=m2.ticker,
        ))

    unmatched = [g for g in games if g.slug not in used_poly]
    return pairs, unmatched, used_kalshi


# ---------------------------------------------------------------------------
# Stage 2: title-based name matching
# ---------------------------------------------------------------------------

# Words to strip when tokenising titles for comparison
_STOP_WORDS = {
    "vs", "vs.", "v.", "at", "the", "winner", "winners", "game", "match",
    "fight", "winner?", "ufc", "fight?", "who", "will", "win", "a", "an",
    "and", "or", "of", "in", "on", "to", "is",
}

# Separators used to split a title into two combatant sides
_COMBATANT_SEPARATORS = [" vs. ", " vs ", " v. ", " v ", " at "]


def _tokenise(text: str) -> list[str]:
    """Lowercase, strip punctuation, remove stop words."""
    tokens = []
    for tok in text.lower().split():
        tok = tok.strip("():,!?\"'")
        if tok and tok not in _STOP_WORDS:
            tokens.append(tok)
    return tokens


def _title_overlap_score(title_a: str, title_b: str) -> float:
    """
    Score how much two event titles overlap by meaningful token intersection.
    Returns a value in [0, 1].
    """
    ta = set(_tokenise(title_a))
    tb = set(_tokenise(title_b))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(len(ta), len(tb))


def _extract_combatants(title: str) -> tuple[str, str]:
    """
    Split a match title into two combatant name strings.

    "UFC 313: Israel Adesanya vs. Joe Pyfer"  -> ("Israel Adesanya", "Joe Pyfer")
    "Toronto at Anaheim"                       -> ("Toronto", "Anaheim")
    "SK vs T1"                                 -> ("SK", "T1")

    Returns ("", "") if no separator is found.
    """
    t = title.strip()
    # Strip leading "UFC NNN: " or similar prefix
    if ":" in t:
        t = t.split(":", 1)[1].strip()

    for sep in _COMBATANT_SEPARATORS:
        if sep in t:
            left, right = t.split(sep, 1)
            # Take the last 1-3 words of left (the actual name, not "will X win")
            left_words = left.strip().split()
            right_words = right.strip().split()
            # Remove trailing noise words from each side
            name1 = " ".join(left_words[-3:]) if left_words else ""
            name2 = " ".join(right_words[:3]) if right_words else ""
            return name1.strip(), name2.strip()

    return "", ""


def _name_similarity(name: str, candidate: str) -> float:
    """
    Score how well `name` matches `candidate` (both are human-readable strings).

    Checks:
      1. Exact case-insensitive match -> 1.0
      2. One contains the other       -> 0.85
      3. Any word from name appears in candidate -> 0.7 (partial)
      4. SequenceMatcher ratio
    """
    n = name.lower().strip()
    c = candidate.lower().strip()

    if not n or not c:
        return 0.0
    if n == c:
        return 1.0
    if n in c or c in n:
        return 0.85

    # Word-level overlap
    n_words = set(n.split())
    c_words = set(c.split())
    overlap = n_words & c_words
    if overlap:
        return 0.7 * len(overlap) / max(len(n_words), len(c_words))

    return difflib.SequenceMatcher(None, n, c).ratio()


def _order_markets_by_title(
    poly_title: str,
    markets: list[KalshiMarket],
) -> Optional[tuple]:
    """
    Given a Polymarket event title and the two Kalshi markets for the same event,
    return (market_for_combatant1, market_for_combatant2) ordered to match the
    Polymarket title's combatant order.

    Uses yes_sub_title first; falls back to team_code.
    """
    name1, name2 = _extract_combatants(poly_title)
    if not name1 or not name2:
        # No separator found; fall back to arbitrary ordering
        if len(markets) >= 2:
            return markets[0], markets[1]
        return None

    if len(markets) < 2:
        return None

    if len(markets) == 2:
        mA, mB = markets[0], markets[1]
        label_A = mA.yes_sub_title or mA.team_code
        label_B = mB.yes_sub_title or mB.team_code

        score_n1A = _name_similarity(name1, label_A)
        score_n1B = _name_similarity(name1, label_B)
        score_n2A = _name_similarity(name2, label_A)
        score_n2B = _name_similarity(name2, label_B)

        if (score_n1A + score_n2B) >= (score_n1B + score_n2A):
            return mA, mB
        else:
            return mB, mA

    # > 2 markets: greedy
    best1_score, best1 = -1.0, None
    for m in markets:
        label = m.yes_sub_title or m.team_code
        s = _name_similarity(name1, label)
        if s > best1_score:
            best1_score, best1 = s, m
    if not best1:
        return None

    best2_score, best2 = -1.0, None
    for m in markets:
        if m.ticker == best1.ticker:
            continue
        label = m.yes_sub_title or m.team_code
        s = _name_similarity(name2, label)
        if s > best2_score:
            best2_score, best2 = s, m
    if not best2:
        return None

    return best1, best2


# Minimum title overlap score to accept a stage-2 match
_TITLE_SCORE_THRESHOLD = 0.25


def _run_stage2(
    unmatched_games: list[PolymarketGame],
    sport_date_idx: dict[tuple, list[KalshiEvent]],
    used_kalshi: set[str],
) -> list[Pair]:
    """
    Stage 2: title-based matching for games that stage 1 couldn't match.

    Scores candidate (game, event) pairs by title token overlap, then
    greedily assigns 1:1. Ordering is determined by combatant name extraction.
    """
    candidates: list[tuple[float, PolymarketGame, KalshiEvent]] = []

    for game in unmatched_games:
        if not game.title:
            continue
        events = sport_date_idx.get((game.sport, game.date), [])
        for event in events:
            if event.event_ticker in used_kalshi:
                continue
            if len(event.markets) < 2:
                continue
            score = _title_overlap_score(game.title, event.title)
            if score >= _TITLE_SCORE_THRESHOLD:
                candidates.append((score, game, event))

    candidates.sort(key=lambda x: x[0], reverse=True)

    used_poly2: set[str] = set()
    used_kalshi2: set[str] = set()
    pairs: list[Pair] = []

    for score, game, event in candidates:
        if game.slug in used_poly2 or event.event_ticker in used_kalshi2:
            continue
        result = _order_markets_by_title(game.title, event.markets)
        if not result:
            continue
        m1, m2 = result
        used_poly2.add(game.slug)
        used_kalshi2.add(event.event_ticker)
        pairs.append(Pair(
            polymarket_slug=game.slug,
            kalshi_ticker=m1.ticker,
            kalshi_ticker_alt=m2.ticker,
        ))

    return pairs


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------

def match_all(
    poly_slugs: list[str],
    raw_kalshi_markets: list[dict],
) -> list[Pair]:
    """
    Single-stage (stage 1 only) matching. Kept for backward compatibility.
    """
    kalshi_events = build_kalshi_index(raw_kalshi_markets)
    sport_date_idx = _index_by_sport_date(kalshi_events)

    games: list[PolymarketGame] = []
    skipped_not_game = 0
    for slug in poly_slugs:
        game = parse_polymarket_slug(slug)
        if game:
            games.append(game)
        else:
            skipped_not_game += 1

    pairs, unmatched, _ = _run_stage1(games, sport_date_idx)

    print(
        f"  [stage 1] {len(pairs)} matched | "
        f"{len(unmatched)} unmatched | "
        f"{skipped_not_game} non-game slugs skipped"
    )
    return pairs


def match_two_stage(
    poly_event_data: list[dict],
    raw_kalshi_markets: list[dict],
) -> list[Pair]:
    """
    Two-stage matching pipeline.

    poly_event_data: list of {"slug": ..., "title": ...} dicts from Polymarket.

    Stage 1: ticker-code similarity (high confidence, handles most standard sports).
    Stage 2: title name matching (catches UFC/esports where abbreviations diverge).
    """
    kalshi_events = build_kalshi_index(raw_kalshi_markets)
    sport_date_idx = _index_by_sport_date(kalshi_events)

    # Parse all game slugs, carrying titles through
    games: list[PolymarketGame] = []
    skipped_not_game = 0
    for ev in poly_event_data:
        game = parse_polymarket_slug(ev["slug"])
        if game:
            game.title = ev.get("title", "")
            games.append(game)
        else:
            skipped_not_game += 1

    # Stage 1
    pairs_s1, unmatched, used_kalshi = _run_stage1(games, sport_date_idx)
    print(
        f"  [stage 1] {len(pairs_s1)} matched | "
        f"{len(unmatched)} remaining | "
        f"{skipped_not_game} non-game slugs skipped"
    )

    # Stage 2
    pairs_s2 = _run_stage2(unmatched, sport_date_idx, used_kalshi)
    print(
        f"  [stage 2] {len(pairs_s2)} additional matches via title | "
        f"{len(unmatched) - len(pairs_s2)} still unmatched"
    )

    return pairs_s1 + pairs_s2
