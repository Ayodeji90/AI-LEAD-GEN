"""
LeadFlow AI — Remote.co Scraper
════════════════════════════════

Second lead source: companies advertising REMOTE AI/ML roles.

Strategy: a company posting a remote AI Engineer / LLM / RAG role has already
signaled it hires globally and is spending on exactly what we sell. Instead of
applying through the job board, we capture the company + job posting so the
pipeline can enrich decision-makers and draft direct outreach.

The scraper reuses the FinSMEsScraper browser infrastructure (Playwright,
Cloudflare challenge handling, crawl delay). Parsing is split into PURE
functions (``parse_job_list_html`` / ``parse_job_content_html``) so it can be
developed and tested against saved HTML snapshots without the live site:

    python -m leadflow.remote_co remote_co_test.html [remote_co_job.html]

Site structure (verified from saved snapshots, Aug 2026):

* Search results:  https://remote.co/remote-jobs/search?searchkeyword=<kw>&remoteoptions=100%25+Remote+Work&useclocation=true&page=N
* Individual job:  https://remote.co/job-details/<slug>-<uuid>
* Listing cards use hashed ``sc-*`` CSS classes (fragile) but every job links
  its fields with a stable uuid: ``a#job-name-<uuid>``, ``h3#company-name-<uuid>``,
  ``li#100%-remote-work-<uuid>`` … and the card root is ``div#<uuid>``.
* The job DETAIL page paywalls the company name (``company: null``) but carries
  a full ``pageProps`` JSON blob (jobSummary, salary, benefits, ATS, categories).
  The listing page exposes the company name — we carry it over and prepend it
  to the content text so LLM extraction works despite the paywall.
"""
import json
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Optional, Callable
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from playwright.async_api import Page

from leadflow.config import settings
from leadflow.models import ArticleData
from leadflow.scraper import FinSMEsScraper
from leadflow.utils import logger, clean_text


# ── Site structure (verified from saved snapshots) ──

# Search results path + the remote-work filter used on every keyword search.
SEARCH_PATH = "/remote-jobs/search"
REMOTE_OPTIONS_FILTER = "100% Remote Work"

# Badge words that appear inside a job-title link before the real title
# (e.g. "<span>New!</span><span>Today</span>Software Engineer, Digital Workplace").
# "Hot" is deliberately excluded — it can be a legitimate part of a title.
TITLE_BADGES = ("New!", "Today", "Yesterday", "Featured", "Urgent")

# Location markers that indicate a posting is open to candidates anywhere.
WORLDWIDE_MARKERS = (
    "worldwide", "anywhere", "global", "world wide", "all countries",
    "remote - worldwide", "work from anywhere",
)

# US state / territory codes — postings locked to these (e.g. "Remote in IL")
# are NOT reachable by a Nigeria-based freelancer and are dropped by the
# worldwide filter. Multi-country postings ("Remote in Albania, …, Nigeria…")
# contain no state codes and are kept.
US_STATE_CODES = set(
    """AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS
    MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI
    WY DC""".split()
)

# Akamai bot/geo block pages (remote.co's CDN). The base scraper only knows
# Cloudflare markers, so RemoteCoScraper adds these to detect (and retry) the
# "Request Blocked" / "Enable JavaScript and Cookies" pages Akamai serves to
# flagged IPs — which otherwise look like successful loads and yield 0 jobs.
AKAMAI_BLOCK_TITLES = ("access denied", "request blocked", "are you a robot")
AKAMAI_BLOCK_MARKERS = (
    "request blocked",
    "enable javascript and cookies",
    "verify you are human",
    "access to this page has been denied",
    "your ip address has been flagged",
    "checking your browser",
)

# Boilerplate/paywall text on job detail pages that must never leak into the
# content blob sent to the LLM extractor.
CONTENT_NOISE = (
    "company details here",
    "join remote.co to unlock",
    "sign up to unlock",
    "unlock & apply",
    "find a remote job, faster",
    "237,780+ jobs",
    "hand-screened, legit jobs",
    "no ads, scams or junk",
    "find your next remote job",
    "search jobs",
    "remote.co logo",
)


def _is_job_url(href: str, base_url: str) -> bool:
    """True if a link points at an individual job posting (job-details page)."""
    href = href.split("#")[0].split("?")[0]
    if base_url not in href:
        return False
    return "/job-details/" in href


def _clean_title(raw: str) -> str:
    """Strip leading badge words (New!, Today, …) from a job-card title link."""
    title = clean_text(raw)
    for badge in TITLE_BADGES:
        title = title.replace(badge, "").strip()
    # Collapse any doubled separators left behind ("Today·Software…").
    return re.sub(r"\s{2,}", " ", title).strip()


def parse_job_list_html(html: str, base_url: str = "https://remote.co") -> list[ArticleData]:
    """
    Pure parser: extract job postings from a Remote.co search results page.

    Primary method anchors on the stable per-job ids (``a#job-name-<uuid>``
    with its sibling ``h3#company-name-<uuid>`` inside the card root
    ``div#<uuid>``) — immune to the hashed ``sc-*`` theme classes.
    Falls back to a link-based scan if no id-anchored cards are found.
    """
    soup = BeautifulSoup(html, "lxml")
    jobs: list[ArticleData] = []
    seen: set[str] = set()

    for a in soup.select('a[id^="job-name-"]'):
        uuid = (a.get("id") or "")[len("job-name-"):]
        href = a.get("href", "")
        url = urljoin(base_url, href)
        if not _is_job_url(url, base_url):
            continue

        title = _clean_title(a.get_text())
        if not title:
            continue

        # Card root div carries the same uuid; siblings are keyed by it too.
        card = a.find_parent("div", id=uuid)
        company = None
        location = None
        tags: list[str] = []

        if card:
            h3 = card.find("h3", id=f"company-name-{uuid}")
            if h3:
                company = clean_text(h3.get_text()) or None
            # Location span's text starts with "Remote…" (e.g. "Remote in IL").
            for span in card.find_all("span"):
                text = clean_text(span.get_text())
                if text.lower().startswith("remote"):
                    location = text
                    break
            tags = [
                clean_text(li.get_text())
                for li in card.select("ul li")
                if clean_text(li.get_text())
            ]

        excerpt = " · ".join([x for x in ([location] + tags) if x]) or None

        if url not in seen:
            seen.add(url)
            jobs.append(ArticleData(url=url, title=title, company=company, excerpt=excerpt))

    if jobs:
        logger.info(f"  Parsed {len(jobs)} jobs via uuid-linked job cards")
        return jobs

    # Fallback: link-based scan (site theme change safety net)
    logger.warning("  No uuid-linked job cards found — using link-based fallback...")
    for link in soup.select("a[href]"):
        href = link.get("href", "")
        url = urljoin(base_url, href)
        if _is_job_url(url, base_url) and url not in seen:
            text = _clean_title(link.get_text())
            if text:
                seen.add(url)
                jobs.append(ArticleData(url=url, title=text))

    return jobs


def _extract_job_details_json(html: str) -> dict:
    """Pull the embedded pageProps jobDetails object from a job detail page."""
    for m in re.finditer(r"<script[^>]*>(.*?)</script>", html, re.S):
        content = m.group(1).strip()
        if '"jobDetails"' not in content or '"pageProps"' not in content:
            continue
        try:
            data = json.loads(content)
            return data.get("props", {}).get("pageProps", {}).get("jobDetails") or {}
        except (json.JSONDecodeError, AttributeError):
            continue
    return {}


def parse_job_content_html(html: str) -> Optional[str]:
    """
    Pure parser: build a text blob from a Remote.co job detail page.

    Combines the page's detail list (#detail-list-wrapper) with the embedded
    pageProps JSON (jobSummary, salary, benefits, categories, ATS) — the JSON
    survives the company-name paywall, so extraction still has rich context.
    """
    soup = BeautifulSoup(html, "lxml")
    parts: list[str] = []

    h1 = soup.select_one("h1")
    if h1:
        parts.append(f"Job Title: {clean_text(h1.get_text())}")

    # Detail list: <li><p>Label</p><p>Value</p></li> pairs
    for li in soup.select("#detail-list-wrapper li"):
        ps = li.find_all("p")
        if len(ps) >= 2:
            label = clean_text(ps[0].get_text())
            value = clean_text(ps[1].get_text())
            if label and value:
                parts.append(f"{label}: {value}")
        else:
            text = clean_text(li.get_text())
            if text and len(text) > 3:
                parts.append(text)

    # Embedded JSON (survives the sign-up wall)
    jd = _extract_job_details_json(html)
    if jd:
        if jd.get("jobSummary"):
            parts.append(f"Job Summary: {jd['jobSummary']}")
        if jd.get("salaryRange"):
            parts.append(f"Salary: {jd['salaryRange']}")
        if jd.get("displayLocations"):
            parts.append(f"Location: {', '.join(jd['displayLocations'])}")
        if jd.get("remoteOptions"):
            parts.append(f"Remote Options: {', '.join(jd['remoteOptions'])}")
        if jd.get("jobSchedules"):
            parts.append(f"Schedule: {', '.join(jd['jobSchedules'])}")
        if jd.get("jobTypes"):
            parts.append(f"Employment Type: {', '.join(jd['jobTypes'])}")
        cats = [c.get("name") for c in (jd.get("categories") or []) if c.get("name")]
        if cats:
            parts.append(f"Categories: {', '.join(cats)}")
        if jd.get("jobBenefits"):
            parts.append(f"Benefits: {', '.join(jd['jobBenefits'])}")
        if jd.get("ats"):
            parts.append(f"Applicant Tracking System: {jd['ats']}")

    # Drop paywall/marketing boilerplate lines.
    text = "\n".join(parts).strip()
    lines = [ln for ln in text.split("\n") if not _is_noise(ln)]
    text = "\n".join(lines).strip()
    if len(text) > 80:
        return text

    # Fallback: any substantial paragraph on the page
    paras = [clean_text(p.get_text()) for p in soup.find_all("p")]
    paras = [p for p in paras if p and len(p) > 20 and not _is_noise(p)]
    if paras:
        return "\n\n".join(paras)
    return None


def _is_noise(line_or_el) -> bool:
    """True if a line/element is paywall or marketing boilerplate."""
    text = (
        clean_text(line_or_el.get_text())
        if hasattr(line_or_el, "get_text")
        else clean_text(str(line_or_el))
    ).lower()
    return any(n in text for n in CONTENT_NOISE)


def _is_worldwide(job: ArticleData) -> bool:
    """True when a posting is open to remote/worldwide candidates.

    * Explicit worldwide/anywhere/global markers → keep.
    * Postings locked to US states/cities ("Remote in IL", "Remote, US National") → drop.
    * Multi-country postings ("Remote in Albania, …, Nigeria…") → keep.
    * Unknown location → keep (can't prove it's restricted).
    """
    if not job.excerpt:
        return True
    lower = job.excerpt.lower()

    if any(m in lower for m in WORLDWIDE_MARKERS):
        return True

    # "Remote, US National" / "US National" = anywhere in the US only.
    if "us national" in lower:
        return False

    # The location is the text before the first tag separator (" · ").
    location = (job.excerpt.split(" · ")[0] or "").strip()
    if not location:
        return True

    # Postings locked to US states render the codes as standalone CAPS tokens
    # ("Remote in IL", "Remote in Sacramento, CA, Fresno, CA"). Uppercase-only
    # matching avoids false hits on country names ("Andorra"→AR, "Georgia"→GA).
    tokens = re.findall(r"\b[A-Z]{2}\b", location)
    if any(t in US_STATE_CODES for t in tokens):
        return False

    return True


class RemoteCoScraper(FinSMEsScraper):
    """Scrapes Remote.co for companies actively hiring remote AI/ML roles.

    Reuses the FinSMEsScraper browser setup, Cloudflare challenge handling,
    and crawl-delay behaviour.
    """

    def __init__(self, headless: Optional[bool] = None):
        super().__init__(headless=headless)
        self.base_url = settings.REMOTE_CO_BASE_URL
        self.keywords = list(settings.REMOTE_CO_KEYWORDS)
        self.pages_per_keyword = settings.REMOTE_CO_PAGES
        self.max_leads = settings.REMOTE_CO_MAX_LEADS
        self.search_path = SEARCH_PATH

    @staticmethod
    async def _is_challenge_page(page: Page) -> bool:
        """Detect Cloudflare challenges AND Akamai block pages."""
        if await FinSMEsScraper._is_challenge_page(page):
            return True
        try:
            title = (await page.title() or "").lower()
            if any(t in title for t in AKAMAI_BLOCK_TITLES):
                return True
            html = await page.content()
            return any(m in html.lower() for m in AKAMAI_BLOCK_MARKERS)
        except Exception:
            return False

    async def _save_debug_page(self, keyword: str) -> None:
        """
        Dump the current page to disk when a listing yields no jobs, so the
        exact page Akamai served can be inspected after the VPN is off.
        """
        try:
            html = await self.page.content()
            url = self.page.url
            title = await self.page.title()
        except Exception as e:
            logger.error(f"  Could not capture debug page: {e}")
            return
        Path("remote_co_debug_page.html").write_text(html, encoding="utf-8", errors="ignore")
        logger.warning(
            f"  ⚠ 0 jobs for '{keyword}' — saved page to remote_co_debug_page.html "
            f"(url={url!r}, title={title!r}, {len(html)} bytes)"
        )

    # ── URL building ──────────────────────────────────

    def _search_url(self, keyword: str, page_num: int = 1) -> str:
        """
        Build the search URL for a keyword.

        Format verified from a saved results page (Aug 2026):
            /remote-jobs/search?searchkeyword=<kw>&remoteoptions=100%25+Remote+Work&useclocation=true&page=N
        """
        params = {
            "searchkeyword": keyword,
            "remoteoptions": REMOTE_OPTIONS_FILTER,
            "useclocation": "true",
        }
        url = f"{self.base_url}{self.search_path}?{urllib.parse.urlencode(params)}"
        if page_num > 1:
            url += f"&page={page_num}"
        return url

    # ── Listing pages ─────────────────────────────────

    async def scrape_job_list(self, keyword: str, page_num: int = 1) -> list[ArticleData]:
        """Search one keyword and return the job postings found."""
        url = self._search_url(keyword, page_num)
        logger.info(f"  Searching Remote.co: '{keyword}' -> {url}")

        if not await self._load_with_challenge_retry(url, wait_selector="a[id^='job-name-']"):
            return []

        html = await self.page.content()
        jobs = parse_job_list_html(html, self.base_url)

        if not jobs:
            # Something was served that isn't the listing (block page, empty
            # state, or a render that never happened) — save it for diagnosis.
            await self._save_debug_page(keyword)

        if settings.REMOTE_CO_ONLY_WORLDWIDE:
            before = len(jobs)
            jobs = [j for j in jobs if _is_worldwide(j)]
            if len(jobs) != before:
                logger.info(f"  Filtered {before - len(jobs)} region-locked postings for '{keyword}'")

        logger.info(f"  Found {len(jobs)} job postings for '{keyword}'")
        return jobs

    # ── Job detail pages ──────────────────────────────

    async def scrape_job_content(self, job_url: str) -> Optional[str]:
        """Visit an individual job posting and extract the description text."""
        logger.info(f"  Reading job: {job_url}")
        await self._wait_crawl_delay()

        if not await self._load_with_challenge_retry(job_url, wait_ms=2000,
                                                     wait_selector="#detail-list-wrapper"):
            return None

        html = await self.page.content()
        text = parse_job_content_html(html)
        if text:
            logger.info(f"  Extracted {len(text)} chars from {job_url}")
        else:
            logger.warning(f"  No content extracted from {job_url}")
        return text

    # ── Full run ──────────────────────────────────────

    async def run(self, stop_condition: Optional[Callable[[str], bool]] = None) -> list[dict]:
        """
        Run the full Remote.co pipeline:
        1. Search each configured keyword (newest postings)
        2. Deduplicate by URL, drop already-known leads
        3. Visit each job and extract the description

        Returns list of {"article": ArticleData, "full_text": str, "source": "remote_co"}.
        """
        all_jobs: list[ArticleData] = []
        seen: set[str] = set()

        for kw_idx, keyword in enumerate(self.keywords):
            if len(all_jobs) >= self.max_leads:
                break
            for page_num in range(1, self.pages_per_keyword + 1):
                jobs = await self.scrape_job_list(keyword, page_num)
                for job in jobs:
                    if job.url in seen:
                        continue
                    seen.add(job.url)
                    if stop_condition and stop_condition(job.url):
                        continue
                    all_jobs.append(job)
                if len(all_jobs) >= self.max_leads:
                    break
            if len(all_jobs) >= self.max_leads:
                logger.info(f"  Reached Remote.co lead cap ({self.max_leads})")
                break
            # Respect the crawl delay between keyword searches too.
            if kw_idx < len(self.keywords) - 1:
                await self._wait_crawl_delay()

        logger.info(f"  Total unique jobs to process: {len(all_jobs)}")

        results = []
        for job in all_jobs:
            full_text = await self.scrape_job_content(job.url)

            # The detail page paywalls the company name (company: null) but the
            # listing exposed it — prepend it so LLM extraction is reliable.
            # If the detail page returns nothing at all, still emit the job
            # using the listing-derived data so paywalled postings become
            # leads instead of being silently dropped.
            if full_text and job.company:
                full_text = f"Company: {job.company}\n{full_text}"
            elif not full_text and (job.company or job.excerpt):
                full_text = "\n".join(
                    f"{label}: {value}"
                    for label, value in (
                        ("Company", job.company),
                        ("Job Title", job.title),
                        ("Location/Tags", job.excerpt),
                    )
                    if value
                )

            if full_text:
                results.append({
                    "article": job,
                    "full_text": full_text,
                    "source": "remote_co",
                })

        logger.info(f"  Successfully scraped {len(results)} job postings with content")
        return results


# ── Snapshot dev harness ────────────────────────────────────────────────
#   python -m leadflow.remote_co remote_co_test.html [remote_co_job.html]
if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "remote_co_test.html"
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            parsed_jobs = parse_job_list_html(f.read(), settings.REMOTE_CO_BASE_URL)
    except FileNotFoundError:
        print(f"Snapshot not found: {path}")
        sys.exit(1)

    print(f"Parsed {len(parsed_jobs)} jobs from {path}")
    kept = [j for j in parsed_jobs if _is_worldwide(j)]
    print(f"  {len(kept)} survive the worldwide/remote filter ({len(parsed_jobs) - len(kept)} dropped)")
    for j in kept[:20]:
        print(f"  - {j.title[:55]!r} | company={j.company!r} | {j.excerpt}")

    if len(sys.argv) > 2:
        with open(sys.argv[2], encoding="utf-8", errors="ignore") as f:
            body = parse_job_content_html(f.read())
        print(f"\nJob content extracted: {len(body) if body else 0} chars")
        print((body or "")[:800])
