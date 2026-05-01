from dataclasses import dataclass, field


@dataclass
class PolymarketGame:
    slug: str        # "lol-sk-th-2026-03-29"
    sport: str       # "lol"
    team1: str       # "sk"  (first in slug)
    team2: str       # "th"  (second in slug)
    date: str        # "2026-03-29"
    title: str = "" # "UFC 313: Israel Adesanya vs. Joe Pyfer"


@dataclass
class KalshiMarket:
    ticker: str          # "KXLOLGAME-26MAR29THSK-SK"
    event_ticker: str    # "KXLOLGAME-26MAR29THSK"
    team_code: str       # "SK"
    series: str          # "KXLOLGAME"
    sport: str           # "lol"
    date: str            # "2026-03-29"
    yes_sub_title: str = ""  # "Israel Adesanya" — fighter/team name for this side


@dataclass
class KalshiEvent:
    event_ticker: str
    series: str
    sport: str
    date: str
    title: str = ""  # "Israel Adesanya vs. Joe Pyfer"
    markets: list = field(default_factory=list)  # list[KalshiMarket]


@dataclass
class Pair:
    polymarket_slug: str
    kalshi_ticker: str              # matches team1 from polymarket slug
    kalshi_ticker_alt: str          # matches team2 from polymarket slug
    event_start_unix: int | None = None  # Unix seconds for event start, or None
