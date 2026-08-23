"""
LeadFlow AI — Feed-based Lead Sources
═══════════════════════════════════

Plain-HTTP scrapers (public JSON APIs + RSS feeds) that need no browser, no
VPN and no CDN workarounds. This is the winning approach for networks where
Akamai geo-blocks the egress IP (e.g. remote.co) but the JSON/RSS endpoints
of other job boards and funding-news sites stay open.

Every scraper is an async function with the same shape::

    fetch_<source>(query: str, max_items: int) -> list[dict]

returning ``[{"article": ArticleData, "full_text": str}, ...]`` where
``full_text`` is the text blob handed to the LLM extractor (kind-specific:
job postings → ``extract_job_lead``, funding news → ``extract_lead_data``).

The ``query`` is a space-separated keyword feed ("AI engineer",
"embedded systems", ...). Each source filters its items against it
(client-side token match, or a native search param where available);
an empty query returns everything (newest first).
"""
import re
from datetime import datetime
from email.utils import parsedate_to_datetime

import httpx
from bs4 import BeautifulSoup

from leadflow.models import ArticleData
from leadflow.utils import clean_text, logger


# ── Shared helpers ─────────────────────────────────────

async def _fetch_json(url: str, params: dict | None = None) -> object:
    """GET a URL and parse the JSON body (raises on HTTP errors)."""
    async with httpx.AsyncClient(
        follow_redirects=True, timeout=30.0,
        headers={"User-Agent": "Mozilla/5.0 (LeadFlow-AI/1.0)"},
    ) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        return resp.json()


async def _fetch_text(url: str, params: dict | None = None) -> str:
    """GET a URL and return the raw text body."""
    async with httpx.AsyncClient(
        follow_redirects=True, timeout=30.0,
        headers={"User-Agent": "Mozilla/5.0 (LeadFlow-AI/1.0)"},
    ) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        return resp.text


def _matches_query(text: str, query: str) -> bool:
    """True when every whitespace-separated token of ``query`` appears in text.

    Case-insensitive. Long tokens (>= 4 chars) match as substrings ("engineer"
    matches "engineering"). Short tokens ("AI", "RAG") match only as whole
    words — otherwise "ai" would false-positive on "email" / "detail".
    """
    if not query or not query.strip():
        return True
    lower = (text or "").lower()
    tokens = [t for t in re.split(r"\s+", query.strip().lower()) if t]
    for t in tokens:
        if len(t) >= 4:
            if t not in lower:
                return False
        else:
            if not re.search(rf"\b{re.escape(t)}\b", lower):
                return False
    return True


def _is_junk_title(title: str) -> bool:
    """Skip obvious placeholder postings some boards use for testing."""
    t = (title or "").lower()
    return any(x in t for x in ("test job", "test posting", "sample job", "job title"))


def _iso_date(value) -> str:
    """Normalize any common date representation to 'YYYY-MM-DD'."""
    if not value:
        return ""
    if isinstance(value, (int, float)):  # epoch seconds (RemoteOK)
        try:
            return datetime.utcfromtimestamp(int(value)).strftime("%Y-%m-%d")
        except (ValueError, OSError):
            return ""
    s = str(value).strip()
    # ISO-ish "2026-08-12T09:00:00.000Z" / "2026-08-12"
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    if m:
        return m.group(1)
    # RFC 822 "Tue, 12 Aug 2026 15:00:00 +0000"
    try:
        return parsedate_to_datetime(s).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return ""


# ── Job boards (JSON APIs) ─────────────────────────────

async def fetch_remoteok(query: str = "", max_items: int = 10) -> list[dict]:
    """RemoteOK (remoteok.com) — public JSON API, no auth."""
    data = await _fetch_json("https://remoteok.com/api")
    # The API returns a metadata object first (last_updated/legal), then jobs.
    jobs = [j for j in data if isinstance(j, dict) and "slug" in j]
    # Newest postings first (the API order isn't chronological).
    jobs.sort(key=lambda j: j.get("date") or 0, reverse=True)

    out: list[dict] = []
    for job in jobs:
        title = clean_text(job.get("position") or "")
        company = clean_text(job.get("company") or "")
        location = clean_text(job.get("location") or "")
        tags = ", ".join(job.get("tags") or [])
        salary = ""
        if job.get("salary_min") or job.get("salary_max"):
            salary = f" Salary: {job.get('salary_min') or '?'} - {job.get('salary_max') or '?'}."
        text = (
            f"{title} at {company}. Location: {location}. Tags: {tags}.{salary}\n"
            f"{clean_text(job.get('description') or '')}"
        )
        if _is_junk_title(title) or not _matches_query(text, query):
            continue

        out.append({
            "article": ArticleData(
                url=job.get("url") or f"https://remoteok.com/remote-jobs/{job.get('slug')}",
                title=title,
                date=_iso_date(job.get("date")),
                excerpt=f"{company} · {location}",
                company=company,
            ),
            "full_text": text[:6000],
        })
        if len(out) >= max_items:
            break
    logger.info(f"  RemoteOK: {len(out)}/{len(jobs)} postings match")
    return out


async def fetch_remotive(query: str = "", max_items: int = 10) -> list[dict]:
    """Remotive (remotive.com) — public JSON API with a native ``search`` param."""
    params: dict = {"limit": 50}
    if query.strip():
        params["search"] = query.strip()
    data = await _fetch_json("https://remotive.com/api/remote-jobs", params=params)

    out: list[dict] = []
    for job in data.get("jobs", []):
        title = clean_text(job.get("title") or "")
        company = clean_text(job.get("company_name") or "")
        location = clean_text(job.get("candidate_required_location") or "")
        tags = ", ".join(job.get("tags") or [])
        salary = clean_text(job.get("salary") or "")
        text = (
            f"{title} at {company}. Location: {location}. Tags: {tags}."
            f"{' Salary: ' + salary + '.' if salary else ''}\n"
            f"{clean_text(job.get('description') or '')}"
        )
        if not _matches_query(text, query):
            continue

        out.append({
            "article": ArticleData(
                url=job.get("url") or f"https://remotive.com/remote-jobs/{job.get('id')}",
                title=title,
                date=_iso_date(job.get("publication_date")),
                excerpt=f"{company} · {location}",
                company=company,
            ),
            "full_text": text[:6000],
        })
        if len(out) >= max_items:
            break
    logger.info(f"  Remotive: {len(out)} postings match")
    return out


async def fetch_hn_hiring(query: str = "", max_items: int = 10) -> list[dict]:
    """Hacker News 'Who is hiring?' monthly thread via the Algolia API."""
    hits = await _fetch_json(
        "https://hn.algolia.com/api/v1/search_by_date",
        params={"query": "who is hiring", "tags": "story", "hitsPerPage": 25},
    )
    # The real threads are titled 'Ask HN: Who is hiring? (August 2026)' —
    # requiring the '(Month Year)' suffix skips Show-HN posts that merely
    # mention 'who is hiring' in their title but aren't the monthly thread.
    story = next(
        (
            h for h in hits.get("hits", [])
            if re.search(r"who is hiring.*\(\w+ \d{4}\)", h.get("title") or "", re.IGNORECASE)
        ),
        None,
    )
    if not story:
        logger.warning("  HN: no 'Who is hiring' thread found")
        return []

    thread = await _fetch_json(f"https://hn.algolia.com/api/v1/items/{story['objectID']}")

    def flatten(nodes: list) -> list:
        items = []
        for node in nodes or []:
            if node.get("text") and not node.get("deleted"):
                items.append(node)
            items.extend(flatten(node.get("children") or []))
        return items

    out: list[dict] = []
    for comment in flatten(thread.get("children", [])):
        raw = comment.get("text") or ""
        first_line = clean_text(raw.split("\n")[0])[:200]
        if not _matches_query(f"{first_line} {clean_text(raw)}", query):
            continue

        out.append({
            "article": ArticleData(
                url=f"https://news.ycombinator.com/item?id={comment.get('id')}",
                title=first_line or f"HN Who's hiring — {comment.get('author', '')}",
                date=_iso_date(comment.get("created_at")),
                excerpt=clean_text(raw)[:300],
                company=first_line,
            ),
            # Markdown-ish comment text; the LLM extractor handles it fine.
            "full_text": raw[:6000],
        })
        if len(out) >= max_items:
            break
    logger.info(f"  HN Who's hiring: {len(out)} postings match (thread {story['objectID']})")
    return out


async def fetch_working_nomads(query: str = "", max_items: int = 10) -> list[dict]:
    """Working Nomads — public JSON API of remote jobs."""
    data = await _fetch_json("https://www.workingnomads.com/api/exposed_jobs/")

    out: list[dict] = []
    for job in data:
        title = clean_text(job.get("title") or "")
        company = clean_text(job.get("company_name") or job.get("company") or "")
        location = clean_text(job.get("location") or job.get("candidate_required_location") or "")
        category = clean_text(job.get("category") or job.get("tags") or "")
        text = (
            f"{title}.{(' Company: ' + company) if company else ''}"
            f"{(' Location: ' + location) if location else ''}"
            f"{(' Category: ' + category) if category else ''}\n"
            f"{clean_text(job.get('description') or '')}"
        )
        if not _matches_query(text, query):
            continue

        out.append({
            "article": ArticleData(
                url=job.get("url") or "",
                title=title,
                date=_iso_date(job.get("publication_date") or job.get("date")),
                excerpt=f"{company} · {location}" if company else location or None,
                company=company or None,
            ),
            "full_text": text[:6000],
        })
        if len(out) >= max_items:
            break
    logger.info(f"  Working Nomads: {len(out)}/{len(data)} postings match")
    return out


# ── Funding news (RSS feeds) ───────────────────────────

async def fetch_rss(url: str, query: str = "", max_items: int = 15) -> list[dict]:
    """Generic RSS scraper — funding/startup news feeds (TechCrunch, etc.)."""
    xml = await _fetch_text(url)
    soup = BeautifulSoup(xml, "lxml-xml")

    out: list[dict] = []
    for item in soup.find_all("item"):
        title = clean_text(item.title.get_text()) if item.title else ""
        link = item.link.get_text(strip=True) if item.link else ""
        desc = item.description.get_text() if item.description else ""
        content_el = item.find("content:encoded")
        body = content_el.get_text() if content_el else desc
        text = f"{title}\n{clean_text(body)}"
        if not title or not link or not _matches_query(text, query):
            continue

        out.append({
            "article": ArticleData(
                url=link,
                title=title,
                date=_iso_date(item.pubDate.get_text()) if item.pubDate else "",
                excerpt=clean_text(body)[:300],
            ),
            "full_text": text[:6000],
        })
        if len(out) >= max_items:
            break
    logger.info(f"  RSS {url}: {len(out)} items match")
    return out
