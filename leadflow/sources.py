"""
LeadFlow AI — Lead Source Registry
══════════════════════════════════

The pluggable catalog of lead sources. Every source exposes:

* ``key``      — CLI slug (``--source <key>``) and DB ``source`` column value
* ``label``    — human name shown in the dashboard
* ``kind``     — ``"funding"`` (news → extract_lead_data) or ``"hiring"``
                 (job boards → extract_job_lead)
* ``runner``   — how to scrape it (browser scraper or plain-HTTP feed)

Adding a new source is one registry entry plus (for feeds) one function in
``leadflow.feeds``. Browser sources keep their own scraper classes.
"""
import asyncio
from typing import Callable, Optional

from leadflow.config import settings
from leadflow.feeds import (
    fetch_hn_hiring,
    fetch_remotive,
    fetch_remoteok,
    fetch_rss,
    fetch_working_nomads,
)
from leadflow.utils import logger


# ── Registry ───────────────────────────────────────────

# kind: "funding" = startup/funding news · "hiring" = companies hiring roles
SOURCE_REGISTRY: dict[str, dict] = {
    # Browser-based sources (existing scraper classes)
    "finsmes": {"label": "FinSMEs", "kind": "funding", "runner": "browser_finsmes"},
    "remote_co": {"label": "Remote.co", "kind": "hiring", "runner": "browser_remote_co"},
    # Job boards — public JSON APIs, no browser needed
    "remoteok": {"label": "RemoteOK", "kind": "hiring", "runner": "remoteok"},
    "remotive": {"label": "Remotive", "kind": "hiring", "runner": "remotive"},
    "hn_hiring": {"label": "HN Who's Hiring", "kind": "hiring", "runner": "hn_hiring"},
    "working_nomads": {"label": "Working Nomads", "kind": "hiring", "runner": "working_nomads"},
    # Startup funding news — RSS feeds
    "techcrunch": {"label": "TechCrunch", "kind": "funding", "runner": "rss",
                   "rss_url": "https://techcrunch.com/feed"},
    "eu_startups": {"label": "EU-Startups", "kind": "funding", "runner": "rss",
                    "rss_url": "https://www.eu-startups.com/feed/"},
    "tech_eu": {"label": "Tech.eu", "kind": "funding", "runner": "rss",
                "rss_url": "https://tech.eu/feed/"},
    "venturebeat": {"label": "VentureBeat", "kind": "funding", "runner": "rss",
                    "rss_url": "https://venturebeat.com/feed"},
    "sifted": {"label": "Sifted", "kind": "funding", "runner": "rss",
               "rss_url": "https://sifted.eu/feed"},
}


# ── Accessors ──────────────────────────────────────────

def source_keys() -> list[str]:
    """All registered source slugs, in definition order."""
    return list(SOURCE_REGISTRY.keys())


def source_choices() -> list[str]:
    """Valid values for the CLI --source flag."""
    return source_keys() + ["all", "feeds"]


# Browser-based sources — they need Playwright + a good IP reputation, so
# they're excluded from the plain-HTTP 'feeds' preset (geo/Cloudflare blocked
# from many networks).
BROWSER_SOURCES = {"finsmes", "remote_co"}


def feed_source_keys() -> list[str]:
    """Source slugs that scrape over plain HTTP (no browser): the 'feeds' preset."""
    return [k for k in source_keys() if k not in BROWSER_SOURCES]


def source_label(key: str) -> str:
    return SOURCE_REGISTRY.get(key, {}).get("label", key)


def source_kind(key: str) -> str:
    """'funding' or 'hiring' — decides which LLM extractor a lead uses."""
    return SOURCE_REGISTRY.get(key, {}).get("kind", "funding")


def hiring_sources() -> set[str]:
    """Set of source keys whose leads are job postings (not funding news)."""
    return {k for k, v in SOURCE_REGISTRY.items() if v.get("kind") == "hiring"}


# ── Dispatch ───────────────────────────────────────────

def _attach(item: dict, key: str) -> dict:
    """Stamp a scraped item with its source key + kind."""
    item["source"] = key
    item["kind"] = source_kind(key)
    return item


async def _scrape_browser_finsmes(
    query: str = "",
    stop_condition: Optional[Callable[[str], bool]] = None,
    pages: Optional[int] = None,
    first_run: bool = False,
) -> list[dict]:
    """FinSMEs via the Playwright scraper (Chrome + Cloudflare handling)."""
    from leadflow.scraper import FinSMEsScraper

    async with FinSMEsScraper() as scraper:
        if pages:
            scraper.max_pages = pages
        results = await scraper.run(stop_condition=stop_condition)

    # Keyword feed: keep only articles whose title/excerpt matches the query.
    if query.strip():
        from leadflow.feeds import _matches_query

        results = [
            r for r in results
            if _matches_query(
                f"{r['article'].title} {r['article'].excerpt or ''}",
                query,
            )
        ]
        logger.info(f"  FinSMEs: {len(results)} articles match query '{query}'")
    return results


async def _scrape_browser_remote_co(
    stop_condition: Optional[Callable[[str], bool]] = None,
) -> list[dict]:
    """Remote.co via the Playwright scraper (geo-blocked live from Nigeria;
    the offline snapshot path in remote_co_offline.py covers that case).

    A fast HTTP pre-flight skips the browser entirely when the CDN blocks
    this egress IP — otherwise --source all would burn ~30 minutes retrying
    challenges on a site that will never answer.
    """
    import urllib.request

    try:
        req = urllib.request.Request(
            "https://remote.co/", headers={"User-Agent": "Mozilla/5.0"}
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            body = r.read(2000).decode("utf-8", "ignore").lower()
        if "access denied" in body or "edgesuite.net" in body:
            logger.warning(
                "  Remote.co: CDN blocks this IP (geo/reputation block) — "
                "skipping. Use remote_co_offline.py with the VPN for live data."
            )
            return []
    except Exception as e:
        logger.warning(f"  Remote.co: unreachable from this network ({e}) — skipping.")
        return []

    from leadflow.remote_co import RemoteCoScraper

    async with RemoteCoScraper() as scraper:
        return await scraper.run(stop_condition=stop_condition)


_FEED_MAX = {
    "remoteok": settings.FEED_MAX_ITEMS_PER_SOURCE,
    "remotive": settings.FEED_MAX_ITEMS_PER_SOURCE,
    "hn_hiring": settings.FEED_MAX_ITEMS_PER_SOURCE,
    "working_nomads": settings.FEED_MAX_ITEMS_PER_SOURCE,
}


async def scrape_source(
    key: str,
    query: str = "",
    max_items: Optional[int] = None,
    stop_condition: Optional[Callable[[str], bool]] = None,
    pages: Optional[int] = None,
    first_run: bool = False,
) -> list[dict]:
    """
    Scrape one source and return ``[{"article", "full_text", "source", "kind"}]``.

    ``stop_condition(url)`` — skip items already in the database (dedup).
    """
    spec = SOURCE_REGISTRY.get(key)
    if not spec:
        raise ValueError(f"Unknown source: {key}")

    runner = spec["runner"]

    # ── Browser sources ────────────────────────────────
    if runner == "browser_finsmes":
        results = await _scrape_browser_finsmes(
            query=query, stop_condition=stop_condition, pages=pages, first_run=first_run
        )
    elif runner == "browser_remote_co":
        results = await _scrape_browser_remote_co(stop_condition=stop_condition)

    # ── Feed sources ───────────────────────────────────
    else:
        cap = max_items or _FEED_MAX.get(key, settings.FEED_MAX_ITEMS_PER_SOURCE)
        if runner == "remoteok":
            results = await fetch_remoteok(query=query, max_items=cap)
        elif runner == "remotive":
            results = await fetch_remotive(query=query, max_items=cap)
        elif runner == "hn_hiring":
            results = await fetch_hn_hiring(query=query, max_items=cap)
        elif runner == "working_nomads":
            results = await fetch_working_nomads(query=query, max_items=cap)
        elif runner == "rss":
            results = await fetch_rss(spec["rss_url"], query=query, max_items=cap)
        else:
            raise ValueError(f"Unknown runner for source {key}: {runner}")

    # Dedup against the database + stamp source/kind
    kept = []
    for item in results:
        if stop_condition and stop_condition(item["article"].url):
            continue
        kept.append(_attach(item, key))
    if stop_condition:
        logger.info(f"  {key}: {len(kept)}/{len(results)} new after dedup")
    else:
        kept = [_attach(i, key) for i in kept]
    return kept


async def scrape_all_sources(
    query: str = "",
    stop_condition: Optional[Callable[[str], bool]] = None,
    pages: Optional[int] = None,
    first_run: bool = False,
    keys: Optional[list[str]] = None,
) -> list[dict]:
    """Scrape sources (default: every registered one); a failure in one doesn't
    stop the rest. Pass ``keys=feed_source_keys()`` for the 'feeds' preset."""
    all_results: list[dict] = []
    for key in keys or source_keys():
        try:
            results = await scrape_source(
                key, query=query, stop_condition=stop_condition,
                pages=pages, first_run=first_run,
            )
            all_results.extend(results)
        except Exception as e:
            logger.error(f"  Source '{key}' failed: {e} — skipping")
    return all_results


# Small helper so sync contexts (CLI arg parsing) can show the catalog.
def describe_sources() -> str:
    rows = []
    for key, spec in SOURCE_REGISTRY.items():
        rows.append(f"  {key:<15} {spec['label']:<20} ({spec['kind']})")
    return "\n".join(rows)
