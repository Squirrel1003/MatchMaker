"""
MatchMaker – Polymarket / Kalshi sports market pairing pipeline.

Usage:
    python main.py

Output:
    pairs.json  — matched market pairs in the example.json format
"""

import sys

import env_loader  # noqa: F401  — auto-loads .env before any client imports

from clients.polymarket import fetch_sports_events, extract_event_data
from clients.kalshi import fetch_all_game_markets
from matcher import match_two_stage
from enricher import enrich_with_start_times
from output import write_pairs


def main() -> None:
    print("=== MatchMaker: Polymarket × Kalshi Sports Pairing ===\n")

    # ------------------------------------------------------------------ #
    # 1. Fetch Kalshi first (sequential, rate-limit safe), then Polymarket
    #    (parallel pages). Running both simultaneously caused Kalshi 429s.
    # ------------------------------------------------------------------ #
    print("Fetching Kalshi markets...")
    try:
        kalshi_markets = fetch_all_game_markets()
    except Exception as exc:
        print(f"ERROR: Could not fetch Kalshi markets: {exc}", file=sys.stderr)
        sys.exit(1)
    print(f"  {len(kalshi_markets)} total Kalshi markets fetched")

    print("Fetching Polymarket events...")
    try:
        poly_events = fetch_sports_events()
    except Exception as exc:
        print(f"ERROR: Could not fetch Polymarket events: {exc}", file=sys.stderr)
        sys.exit(1)

    event_data = extract_event_data(poly_events)
    print(f"  {len(poly_events)} events fetched, {len(event_data)} slugs extracted\n")

    if not kalshi_markets:
        print("WARNING: No Kalshi markets returned. Check series tickers in config.py.")

    # ------------------------------------------------------------------ #
    # 2. Match and output
    # ------------------------------------------------------------------ #
    print("Matching markets...")
    pairs = match_two_stage(event_data, kalshi_markets)

    # ------------------------------------------------------------------ #
    # 3. Enrich pairs with event start times (Unix seconds)
    # ------------------------------------------------------------------ #
    print("Looking up event start times...")
    enrich_with_start_times(pairs, event_data, kalshi_markets)

    print()
    write_pairs(pairs)

    if not pairs:
        print(
            "\nNo pairs found. This could mean:\n"
            "  • No active game markets exist on both platforms right now\n"
            "  • The sport mapping in config.py needs updating\n"
            "  • Run with verbose logging to inspect parsed slugs and tickers"
        )


if __name__ == "__main__":
    main()
