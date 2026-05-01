KALSHI_BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"
POLYMARKET_GAMMA_URL = "https://gamma-api.polymarket.com"

# Maps Polymarket sport slug prefix -> primary Kalshi series ticker.
# Each key is the leading token of a Polymarket game slug (e.g. "nba" in "nba-bos-mia-2026-04-01").
SPORT_MAP = {
    # Traditional sports
    "lol":   "KXLOLGAME",
    "ufc":   "KXUFCFIGHT",
    "nba":   "KXNBAGAME",
    "nfl":   "KXNFLGAME",
    "nhl":   "KXNHLGAME",
    "mlb":   "KXMLBGAME",
    "mls":   "KXMLSGAME",
    # Tennis — ATP and WTA are distinct Polymarket prefixes
    "atp":   "KXATPMATCH",
    "wta":   "KXWTAMATCH",
    # Cricket — Polymarket uses "crint" for international T20 matches
    "crint": "KXCRICKETT20IMATCH",
    # CS2 / CS:GO — Polymarket uses "csgo" prefix
    "csgo":  "KXCSGOGAME",
    # Valorant — Polymarket uses "val" prefix
    "val":   "KXVALORANT",
    # Dota 2
    "dota2": "KXDOTA2GAME",
}

# Additional Kalshi series that belong to the same sport as a SPORT_MAP entry
# but aren't the primary series. All of these are fetched and indexed; Kalshi
# events from these series are matched to Polymarket slugs via the mapped sport.
ADDITIONAL_SERIES: dict[str, str] = {
    # Tennis: both set-winner and match-winner series cover ATP/WTA matches
    "KXATPSETWINNER": "atp",
    "KXWTAMATCH":      "wta",
    "KXWTAMATCH":     "wta",
    # Cricket: multiple formats and competitions
    "KXT20MATCH":     "crint",
    "KXIPLGAME":      "crint",
    # CS2: legacy series (KXCSGOGAME) + current active series (KXCS2GAME), both map to "csgo"
    "KXCS2GAME":      "csgo",
    "KXCSGOGAME":     "csgo",  # override auto-derived "cs" from the removed SPORT_MAP entry
}

# Reverse map: Kalshi series ticker -> Polymarket sport prefix.
# Built from both SPORT_MAP and ADDITIONAL_SERIES so every fetched series
# resolves to a known prefix.
SERIES_TO_SPORT: dict[str, str] = {
    **{v: k for k, v in SPORT_MAP.items()},
    **ADDITIONAL_SERIES,
}

# All Kalshi game series to query (primary + additional, deduplicated).
KNOWN_GAME_SERIES = sorted(set(SPORT_MAP.values()) | set(ADDITIONAL_SERIES.keys()))

# Polymarket sports tag slugs to fetch (deduplicated events).
# Sub-category tags are included because not all events carry the top-level
# "sports" tag — e.g. tennis events may only be tagged "tennis".
POLYMARKET_SPORTS_TAGS = ["sports", "tennis", "cricket", "esports"]

# Month abbreviation to number for parsing Kalshi date codes
MONTH_MAP = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4,
    "MAY": 5, "JUN": 6, "JUL": 7, "AUG": 8,
    "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}

# Polymarket team code -> canonical Kalshi team code, for cases where the two
# platforms use irreconcilably different abbreviations for the same team.
# Keys are lowercase Polymarket slug tokens; values are uppercase Kalshi codes.
TEAM_CODE_ALIASES = {
    # NHL
    "mon": "MTL",   # Montreal Canadiens (Polymarket: city abbrev, Kalshi: team abbrev)
    "cal": "CGY",   # Calgary Flames     (Polymarket: city abbrev, Kalshi: team abbrev)
    "las": "VGK",   # Vegas Golden Knights (Polymarket: "las" Vegas, Kalshi: VGK initials)
}

# Fuzzy match threshold: minimum SequenceMatcher ratio to accept a team match
FUZZY_THRESHOLD = 0.55

# Pagination sizes
POLYMARKET_PAGE_SIZE = 100
KALSHI_PAGE_SIZE = 200

OUTPUT_FILE = "pairs.json"

# ---------------------------------------------------------------------------
# Start-time enrichment configuration
# ---------------------------------------------------------------------------

# ESPN's public scoreboard API. No authentication required.
ESPN_BASE_URL = "https://site.api.espn.com/apis/site/v2"

# Maps Polymarket sport prefix -> ESPN URL path for that sport's scoreboard.
# Each ESPN scoreboard URL is built as: {ESPN_BASE_URL}/sports/{path}/scoreboard?dates={YYYYMMDD}
ESPN_SPORT_MAP = {
    "mlb":   "baseball/mlb",
    "nhl":   "hockey/nhl",
    "nba":   "basketball/nba",
    "mls":   "soccer/usa.1",
    "nfl":   "football/nfl",
    "ufc":   "mma/ufc",
    "atp":   "tennis/atp",
    "wta":   "tennis/wta",
    "crint": "cricket/8048",  # IPL only; international T20 may not resolve
}

# PandaScore esports API. Bearer token auth required.
PANDASCORE_BASE_URL = "https://api.pandascore.co"

# Maps Polymarket sport prefix -> PandaScore game path.
# Each upcoming-matches URL is built as: {PANDASCORE_BASE_URL}/{game}/matches/upcoming
PANDASCORE_GAME_MAP = {
    "lol":   "lol",
    "csgo":  "csgo",
    "dota2": "dota2",
    "val":   "valorant",
}
