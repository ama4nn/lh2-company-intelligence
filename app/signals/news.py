"""Signal 3: recent third-party coverage.

Sources are GDELT (an open news database) and Hacker News' public search API. We do not use the
Google News or Bing News feeds: both state that they are for personal, non-commercial use only.
"""

import re
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import UTC, datetime, timedelta

from app.http import FetchError, get_json
from app.signals import SignalResult, Snippet, mentions

KIND = "news"
MAX_ITEMS = 8
MAX_SECONDS = 12


def collect(name: str, domain: str) -> SignalResult:
    """Both sources share one time limit. Whatever has not answered by then counts as unavailable,
    because a slow news site should not hold up a company."""
    sources = {"GDELT": _gdelt, "Hacker News": _hacker_news}
    pool = ThreadPoolExecutor(max_workers=len(sources))
    searches = {label: pool.submit(search, name, domain) for label, search in sources.items()}
    wait(searches.values(), timeout=MAX_SECONDS)
    pool.shutdown(wait=False, cancel_futures=True)

    items, errors = [], []
    for label, search in searches.items():
        try:
            items += search.result(timeout=0)
        except TimeoutError:
            errors.append(f"{label}: no answer within {MAX_SECONDS} seconds")
        except FetchError as exc:
            errors.append(f"{label}: {exc}")
    unique = {}
    for item in sorted(items, key=lambda i: i["date"], reverse=True):
        unique.setdefault(re.sub(r"\W+", "", item["title"].lower())[:60], item)
    snippets = [
        Snippet(f"{i['date']} | {i['title']} | {i['source']}", i["url"], KIND)
        for i in list(unique.values())[:MAX_ITEMS]
    ]
    note = "; ".join(errors) or None
    if snippets:
        return SignalResult(KIND, "ok", snippets, note, meta={"items": len(unique)})
    if errors:  # finding nothing means little when one source could not be asked
        return SignalResult(KIND, "error", error=note)
    return SignalResult(KIND, "empty", error="no recent coverage found")


def _gdelt(name: str, domain: str) -> list[dict]:
    params = {
        "query": f'"{name}" sourcelang:english', "mode": "artlist", "format": "json",
        "maxrecords": 25, "timespan": "3months", "sort": "datedesc",
    }
    url = "https://api.gdeltproject.org/api/v2/doc/doc"
    try:
        data = get_json(url, params=params, timeout=MAX_SECONDS)
    except FetchError as exc:
        if "429" not in str(exc):
            raise
        time.sleep(6)  # GDELT allows one request every five seconds
        data = get_json(url, params=params, timeout=MAX_SECONDS)
    return [
        {"date": f"{a['seendate'][:4]}-{a['seendate'][4:6]}-{a['seendate'][6:8]}",
         "title": " ".join(a["title"].split()), "source": a["domain"], "url": a["url"]}
        for a in (data or {}).get("articles", [])
        if mentions(name, a["title"]) and not a["domain"].endswith(domain)
    ]


def _hacker_news(name: str, domain: str) -> list[dict]:
    since = int((datetime.now(UTC) - timedelta(days=365)).timestamp())
    data = get_json(
        "https://hn.algolia.com/api/v1/search_by_date",
        params={"query": f'"{name}"', "tags": "story", "hitsPerPage": 30,
                "numericFilters": f"created_at_i>{since}"},
        timeout=MAX_SECONDS,
    )
    items = []
    for hit in (data or {}).get("hits", []):
        title, link = hit.get("title") or "", hit.get("url") or ""
        # Short names such as 'G2' mean many things, so those need a link to the company's site.
        clear = len(name) >= 6 and (hit.get("points") or 0) >= 5
        if mentions(name, title) and (domain in link or clear):
            items.append({
                "date": hit["created_at"][:10], "title": " ".join(title.split()),
                "source": f"Hacker News, {hit.get('points') or 0} points",
                "url": f"https://news.ycombinator.com/item?id={hit['objectID']}",
            })
    return items
