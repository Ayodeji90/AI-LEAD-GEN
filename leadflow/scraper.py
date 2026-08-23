"""
LeadFlow AI — FinSMEs Scraper
Uses Playwright to browse FinSMEs and extract funding article data.
Respects robots.txt crawl delay and handles transient Cloudflare challenges.
"""
import asyncio
import shutil
from pathlib import Path
from typing import Optional, Callable

from bs4 import BeautifulSoup
from playwright.async_api import async_playwright, Page, Browser

from leadflow.config import settings
from leadflow.models import ArticleData
from leadflow.utils import logger, clean_text, parse_date


# FinSMEs regional category pages paginate correctly (e.g. /category/usa/page/2),
# while the main homepage /page/2/ redirects back to the homepage. We cycle
# through these categories to backfill history when more than one page is wanted.
CATEGORY_SLUGS = [
    "usa",
    "uk",
    "canada",
    "australia",
    "germany",
    "france",
    "india",
    "israel",
    "italy",
    "financewire",
]

CHALLENGE_TITLES = ("just a moment", "attention required", "checking your browser")
CHALLENGE_MARKERS = ("cf-chl-", "challenge-running", "cf-browser-verification", "turnstile")


class FinSMEsScraper:
    """Scrapes FinSMEs for recent startup funding announcements."""

    def __init__(self, headless: Optional[bool] = None):
        self.base_url = settings.FINSMES_BASE_URL
        self.crawl_delay = settings.CRAWL_DELAY
        self.max_pages = settings.SCRAPE_PAGES
        # Default from settings; callers (e.g. the offline remote.co scrape)
        # can force a visible window, which passes Cloudflare challenges far
        # more reliably than headless.
        self.headless = settings.SCRAPER_HEADLESS if headless is None else headless
        self.browser: Optional[Browser] = None
        self.page: Optional[Page] = None

    async def __aenter__(self):
        """Launch browser on context entry."""
        self.pw = await async_playwright().start()
        launch_kwargs = {
            "headless": self.headless,
            "args": [
                "--no-sandbox",
                "--disable-dev-shm-usage",
                # Removes Playwright's automation flag at the Chromium level
                # (navigator.webdriver etc.), which strict CDN bot checks use
                # to distinguish automated browsers.
                "--disable-blink-features=AutomationControlled",
            ],
        }
        # Prefer a real system Chrome when one is installed: Playwright's
        # headless Chromium is easily fingerprinted and gets stuck on
        # Cloudflare challenges, while real Chrome passes them. Falls back to
        # Playwright's bundled Chromium when no system Chrome is available.
        use_real_chrome = bool(
            shutil.which("google-chrome") or shutil.which("google-chrome-stable")
        )
        if use_real_chrome:
            launch_kwargs["channel"] = "chrome"
        self.browser = await self.pw.chromium.launch(**launch_kwargs)

        context_kwargs = {}
        # Only force a UA when using Playwright's bundled Chromium. Real Chrome
        # sends its own consistent UA string + client hints; overriding them
        # with a stale version (Chrome/120 vs the actual ~150) makes the
        # fingerprint internally inconsistent, which strict CDN bot checks
        # flag as automation and answer with a hard challenge.
        if not use_real_chrome:
            context_kwargs["user_agent"] = (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )

        # Route traffic through a proxy when PROXY_URL is set. This is how we
        # reach sites whose CDN geo-blocks our egress IP (e.g. remote.co/Akamai
        # blocking Nigerian IPs) — point it at a US/EU proxy or a VPN endpoint.
        if settings.PROXY_URL:
            logger.info(f"  Using proxy: {settings.PROXY_URL}")
            context_kwargs["proxy"] = {"server": settings.PROXY_URL}
        self.page = await self.browser.new_page(**context_kwargs)

        # Conceal Playwright automation signals that fingerprinting scripts use
        # to flag automated browsers (navigator.webdriver is the main one).
        await self.page.context.add_init_script(
            """
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
            window.chrome = window.chrome || { runtime: {} };
            """
        )
        return self

    async def __aexit__(self, *args):
        """Close browser on context exit."""
        if self.browser:
            await self.browser.close()
        if self.pw:
            await self.pw.stop()

    async def _wait_crawl_delay(self):
        """Respect robots.txt crawl delay."""
        await asyncio.sleep(self.crawl_delay)

    @staticmethod
    async def _is_challenge_page(page: Page) -> bool:
        """Detect a Cloudflare 'Just a moment...' interstitial."""
        try:
            title = (await page.title() or "").lower()
            if any(t in title for t in CHALLENGE_TITLES):
                return True
            html = await page.content()
            return any(m in html for m in CHALLENGE_MARKERS)
        except Exception:
            return False

    async def _load_with_challenge_retry(self, url: str, wait_ms: int = 3000,
                                         wait_selector: Optional[str] = None) -> bool:
        """
        Navigate to a URL, waiting out transient Cloudflare challenges.
        Returns True if the page loaded real content (challenge resolved or never appeared).

        ``wait_selector`` — when provided, wait for this CSS selector to appear
        instead of the fixed ``wait_ms`` (covers client-side rendered listings
        whose cards only exist after JS hydration).
        """
        for attempt in range(1, 4):
            try:
                # Cookie strategy: keep cookies on the FIRST attempt so a
                # solved challenge's cf_clearance cookie carries over to the
                # next page (otherwise every page re-challenges). On RETRIES,
                # clear cookies — bot-management cookies (__cf_bm) from a stuck
                # session taint it and force a hard challenge, and a fresh
                # session is what passes. (Verified on FinSMEs: fresh sessions
                # load article pages fine.)
                if attempt > 1:
                    try:
                        await self.page.context.clear_cookies()
                    except Exception:
                        pass
                await self.page.goto(url, wait_until="domcontentloaded", timeout=45000)
                await self.page.wait_for_timeout(500)  # quick settle
            except Exception as e:
                logger.error(f"  Failed to load {url}: {e}")
                return False

            if await self._is_challenge_page(self.page):
                logger.info(
                    f"  Challenge detected on {url} (attempt {attempt}/3), waiting for it to resolve..."
                )
                # Give the challenge up to ~60s to auto-solve. Managed
                # challenges in headed real Chrome typically resolve within a
                # few seconds; the loop exits as soon as the page clears.
                resolved = False
                for _ in range(30):
                    await self.page.wait_for_timeout(2000)
                    if not await self._is_challenge_page(self.page):
                        await self.page.wait_for_timeout(1000)  # let content settle
                        resolved = True
                        break
                if resolved:
                    if wait_selector:
                        try:
                            await self.page.wait_for_selector(wait_selector, timeout=15000)
                            await self.page.wait_for_timeout(500)
                        except Exception:
                            await self.page.wait_for_timeout(wait_ms)
                    else:
                        await self.page.wait_for_timeout(wait_ms)
                    return True
                if attempt < 3:
                    await self.page.reload(wait_until="domcontentloaded")
                    continue
            else:
                if wait_selector:
                    try:
                        await self.page.wait_for_selector(wait_selector, timeout=15000)
                        await self.page.wait_for_timeout(500)  # let hydration settle
                    except Exception:
                        await self.page.wait_for_timeout(wait_ms)
                else:
                    await self.page.wait_for_timeout(wait_ms)
                return True

        # Hard failure — dump the offending page so it can be inspected offline
        # (no VPN needed) and we can see exactly what the CDN served.
        try:
            html = await self.page.content()
            Path("scraper_debug_page.html").write_text(html, encoding="utf-8", errors="ignore")
            logger.error(
                f"  Could not bypass challenge for {url} — page saved to "
                f"scraper_debug_page.html (title={await self.page.title()!r}, {len(html)} bytes)"
            )
        except Exception:
            logger.error(f"  Could not bypass challenge for {url} — skipping.")
        return False

    @staticmethod
    def _listing_url(base_url: str, page_num: int) -> str:
        """
        Map a logical page number to a real FinSMEs URL.

        Page 1  -> homepage (all recent articles)
        Page N>1 -> regional category page 2+ (homepage /page/N/ redirects to the
                    homepage, so we cycle through region categories instead).
        """
        if page_num <= 1:
            return base_url
        slug = CATEGORY_SLUGS[(page_num - 2) % len(CATEGORY_SLUGS)]
        cat_page = (page_num - 2) // len(CATEGORY_SLUGS) + 2
        return f"{base_url}/category/{slug}/page/{cat_page}/"

    async def scrape_article_list(self, page_num: int = 1) -> list[ArticleData]:
        """
        Scrape a FinSMEs listing page for article cards.
        Uses the tagDiv theme structure (td_module_wrap) with a link-based fallback.
        """
        url = self._listing_url(self.base_url, page_num)
        logger.info(f"  Scraping article list: {url}")

        if not await self._load_with_challenge_retry(url):
            return []

        html = await self.page.content()
        soup = BeautifulSoup(html, "lxml")
        articles = []

        # Find all article blocks — tagDiv theme structure
        article_elements = (
            soup.select("div.td_module_wrap")
            or soup.select("div.td-block-span12")
            or soup.select("article")
        )

        if not article_elements:
            # Fallback: find all links that look like article URLs
            logger.warning("  No article elements found with standard selectors, trying fallback...")
            for link in soup.select("a[href]"):
                href = link.get("href", "")
                if (
                    self.base_url in href
                    and "/20" in href  # Year pattern in URL
                    and href not in [a.url for a in articles]
                    and link.get_text(strip=True)
                ):
                    articles.append(
                        ArticleData(
                            url=href,
                            title=clean_text(link.get_text()),
                        )
                    )
            return articles[:20]

        for el in article_elements:
            try:
                # Extract title and URL
                title_link = (
                    el.select_one(".entry-title a")
                    or el.select_one(".td-module-title a")
                    or el.select_one("h3 a")
                    or el.select_one("h2 a")
                    or el.select_one("a.td-image-wrap")
                )
                if not title_link:
                    continue

                url = title_link.get("href", "")
                title = clean_text(title_link.get_text() or "")
                if not url or not title:
                    continue

                # Extract date
                date_el = el.select_one(".td-post-date time.entry-date") or el.select_one("time")
                date_str = date_el.get("datetime", date_el.get_text()) if date_el else None

                # Extract excerpt
                excerpt_el = el.select_one(".td-excerpt")
                excerpt = clean_text(excerpt_el.get_text()) if excerpt_el else None

                articles.append(
                    ArticleData(
                        url=url,
                        title=title,
                        date=date_str,
                        excerpt=excerpt,
                    )
                )
            except Exception as e:
                logger.warning(f"  Error parsing article element: {e}")
                continue

        logger.info(f"  Found {len(articles)} articles on page {page_num}")
        return articles

    async def scrape_article_content(self, article_url: str) -> Optional[str]:
        """
        Visit an individual article page and extract the full text content.
        Returns the cleaned article text or None on failure.
        """
        logger.info(f"  Reading article: {article_url}")
        await self._wait_crawl_delay()

        if not await self._load_with_challenge_retry(article_url, wait_ms=2000):
            return None

        html = await self.page.content()
        soup = BeautifulSoup(html, "lxml")

        # Extract article body text
        content_div = (
            soup.select_one("div.td-post-content")
            or soup.select_one("div.tdb-block-inner.td-fix-index")
            or soup.select_one("article .entry-content")
            or soup.select_one("article")
        )

        if not content_div:
            logger.warning(f"  No content div found for {article_url}")
            return None

        # Get all paragraphs
        paragraphs = content_div.find_all("p")
        text_parts = []
        for p in paragraphs:
            text = clean_text(p.get_text())
            if text and len(text) > 20:  # Skip short/empty paragraphs
                text_parts.append(text)

        if not text_parts:
            # Fallback to full text
            text_parts = [clean_text(content_div.get_text())]

        full_text = "\n\n".join(text_parts)
        logger.info(f"  Extracted {len(full_text)} chars of content")
        return full_text

    async def run(self, stop_condition: Optional[Callable[[str], bool]] = None) -> list[dict]:
        """
        Run the full scraping pipeline:
        1. Scrape article listings across multiple pages
        2. Visit each article and extract full text
        3. Return list of {article_data, full_text} dicts
        """
        all_articles: list[ArticleData] = []

        # Step 1: Collect article URLs from listing pages
        for page_num in range(1, self.max_pages + 1):
            articles = await self.scrape_article_list(page_num)
            
            should_stop = False
            if stop_condition:
                for article in articles:
                    if stop_condition(article.url):
                        # We've reached the newest already-processed article, so
                        # don't paginate any further. Do NOT truncate here —
                        # older articles on this same page may still be
                        # unprocessed (e.g. after a run capped by MAX_LEADS_PER_RUN).
                        # Known URLs are dropped below and filtered downstream anyway.
                        should_stop = True
                        break
                articles = [a for a in articles if not stop_condition(a.url)]

            all_articles.extend(articles)

            if should_stop:
                logger.info("  Reached already-processed articles — stopping pagination early.")
                break
                
            if page_num < self.max_pages:
                await self._wait_crawl_delay()

        # Deduplicate by URL
        seen_urls = set()
        unique_articles = []
        for article in all_articles:
            if article.url not in seen_urls:
                seen_urls.add(article.url)
                unique_articles.append(article)
        all_articles = unique_articles[: settings.MAX_LEADS_PER_RUN]

        logger.info(f"  Total unique articles to process: {len(all_articles)}")

        # Step 2: Visit each article and extract content
        results = []
        for article in all_articles:
            full_text = await self.scrape_article_content(article.url)
            if full_text:
                results.append({
                    "article": article,
                    "full_text": full_text,
                })

        logger.info(f"  Successfully scraped {len(results)} articles with content")
        return results
