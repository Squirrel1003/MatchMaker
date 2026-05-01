"""
Polymarket Gamma API client.

Uses the /events endpoint with parallelized page fetches.
The first page is fetched to establish a baseline, then all remaining
pages are dispatched concurrently using a thread pool.
"""

import sys
import threading
import requests

from config import POLYMARKET_GAMMA_URL, POLYMARKET_SPORTS_TAGS, POLYMARKET_PAGE_SIZE

_SESSION = requests.Session()
_SESSION.headers.update({
    "Accept": "application/json",
    # Exclude brotli to avoid decompression errors in environments without brotli support
    "Accept-Encoding": "gzip, deflate",
})

# Max concurrent page fetches per tag — stays polite to the API
_MAX_CONCURRENT_PAGES = 8


def _fetch_page(tag: str, offset: int) -> list:
    params = {
        "active": "true",
        "closed": "false",
        "tag_slug": tag,
        "limit": POLYMARKET_PAGE_SIZE,
        "offset": offset,
    }
    resp = _SESSION.get(f"{POLYMARKET_GAMMA_URL}/events", params=params, timeout=20)
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, list):
        return data
    return data.get("events", [])


def _fetch_tag(tag: str) -> list[dict]:
    """
    Fetch all events for a single tag slug using parallel page fetches.

    Strategy:
      1. Fetch page 0 to get the first batch and determine if more pages exist.
      2. Speculatively dispatch all subsequent pages concurrently.
      3. Collect results in offset order; stop at the first empty page.
    """
    # Page 0 — establishes whether pagination is needed
    try:
        first_page = _fetch_page(tag, 0)
    except requests.RequestException as exc:
        print(f"  [polymarket] WARNING: failed to fetch tag={tag}: {exc}", file=sys.stderr)
        return []

    if not first_page or len(first_page) < POLYMARKET_PAGE_SIZE:
        return first_page

    # Speculatively fetch remaining pages in parallel
    # Over-estimate: assume at most 100 pages (~10,000 events per tag)
    max_extra_pages = 100
    offsets = [POLYMARKET_PAGE_SIZE * i for i in range(1, max_extra_pages + 1)]

    page_results: dict[int, list] = {0: first_page}
    lock = threading.Lock()
    semaphore = threading.Semaphore(_MAX_CONCURRENT_PAGES)

    def fetch_one(offset: int) -> None:
        with semaphore:
            try:
                page = _fetch_page(tag, offset)
            except requests.RequestException as exc:
                print(f"  [polymarket] WARNING: tag={tag} offset={offset}: {exc}", file=sys.stderr)
                page = []
        with lock:
            page_results[offset] = page

    threads = [threading.Thread(target=fetch_one, args=(off,)) for off in offsets]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # Reassemble in order, stopping at the first short/empty page
    events: list[dict] = list(first_page)
    for offset in offsets:
        page = page_results.get(offset, [])
        if not page:
            break
        events.extend(page)
        if len(page) < POLYMARKET_PAGE_SIZE:
            break

    return events


def fetch_sports_events(tags: list[str] = POLYMARKET_SPORTS_TAGS) -> list[dict]:
    """
    Fetch all active sports events from Polymarket.

    Queries each tag slug with parallelized page fetches and deduplicates by id.
    Returns a flat list of raw event dicts.
    """
    seen: set[str] = set()
    events: list[dict] = []

    for tag in tags:
        for ev in _fetch_tag(tag):
            eid = str(ev.get("id", ev.get("slug", "")))
            if eid and eid not in seen:
                seen.add(eid)
                events.append(ev)

    return events


def extract_event_data(events: list[dict]) -> list[dict]:
    """
    Extract matching metadata from each event object.
    Returns list of {"slug": ..., "title": ..., "start_date_iso": ...} dicts.
    """
    result = []
    for ev in events:
        slug = ev.get("slug", "").strip()
        if slug:
            result.append({
                "slug": slug,
                "title": (ev.get("title") or ev.get("question") or "").strip(),
                "start_date_iso": (ev.get("startDate") or "").strip(),
            })
    return result
