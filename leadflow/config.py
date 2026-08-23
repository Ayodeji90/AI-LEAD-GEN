"""
LeadFlow AI — Configuration Module
Centralized settings loaded from environment variables.
"""
import os
from pathlib import Path
from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    """Application settings loaded from .env file."""

    # --- Paths ---
    BASE_DIR: Path = Path(__file__).resolve().parent.parent
    PORTFOLIO_PATH: Path | None = Field(default=None)

    # --- LLM ---
    GEMINI_API_KEY: str = ""
    # gemini-2.5-flash was deprecated for new users (404). We default to an
    # explicit flash model and keep a fallback chain in case the primary model
    # is unavailable (503 high-demand) or deprecated.
    GEMINI_MODEL: str = "gemini-3.5-flash"
    GEMINI_FALLBACK_MODELS: list[str] = ["gemini-3.1-flash-lite", "gemini-flash-latest"]
    # Free-tier flash models allow ~5 requests/min; the pipeline throttles all
    # Gemini calls to this many per minute to avoid 429 quota errors.
    GEMINI_RATE_LIMIT_PER_MINUTE: int = 4

    # --- Enrichment ---
    HUNTER_API_KEY: str = ""

    # --- Google Sheets ---
    GOOGLE_SHEETS_CREDENTIALS_FILE: str = "credentials.json"
    GOOGLE_SHEET_ID: str = ""

    # --- Scraping ---
    SCRAPE_PAGES: int = 3
    CRAWL_DELAY: int = 10
    MAX_LEADS_PER_RUN: int = 50
    FINSMES_BASE_URL: str = "https://www.finsmes.com"

    # Run the browser headless (True) or with a visible window (False).
    # Headed mode with real Chrome passes Cloudflare's managed challenges
    # much more reliably: datacenter/VPN IPs get hard challenges that never
    # auto-solve in headless Chrome. Set SCRAPER_HEADLESS=false in .env when
    # scraping from a machine with a display (e.g. the remote.co VPN run).
    SCRAPER_HEADLESS: bool = True

    # Optional HTTP(S) proxy for all Playwright scraping, e.g.
    # PROXY_URL=http://user:pass@us-proxy.example.com:8080
    # Needed when the target site's CDN is unreachable from your network
    # (e.g. remote.co/Akamai geo-blocks Nigerian egress IPs).
    PROXY_URL: str = ""

    # --- Remote.co (second lead source) ---
    REMOTE_CO_BASE_URL: str = "https://remote.co"
    # High-intent keywords — companies hiring for these roles are closest to
    # our AI/ML freelance positioning. List syntax in .env: JSON array.
    REMOTE_CO_KEYWORDS: list[str] = [
        "AI Engineer",
        "LLM",
        "RAG",
        "LangChain",
        "LangGraph",
        "AI Agent",
        "FastAPI",
        "Generative AI",
        "NLP",
        "Prompt Engineer",
    ]
    # Listing pages to check per keyword (page 1 = newest postings).
    REMOTE_CO_PAGES: int = 1
    # Max Remote.co leads captured per run (each consumes Gemini quota).
    REMOTE_CO_MAX_LEADS: int = 10
    # Max items per run for the plain-HTTP feed sources (RemoteOK, Remotive,
    # HN Who's Hiring, Working Nomads). Each lead consumes Gemini quota.
    FEED_MAX_ITEMS_PER_SOURCE: int = 10
    # Max items per run for the RSS funding-news feeds (TechCrunch, etc.).
    RSS_MAX_ITEMS_PER_SOURCE: int = 15
    # Only keep postings tagged remote/worldwide when the site exposes a
    # location tag; postings with an unknown location are kept anyway.
    REMOTE_CO_ONLY_WORLDWIDE: bool = True

    # --- Database ---
    DATABASE_URL: str = "sqlite+aiosqlite:///./leadflow.db"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"

    def model_post_init(self, __context):
        if self.PORTFOLIO_PATH is None:
            self.PORTFOLIO_PATH = self.BASE_DIR / "portfolio.yaml"


settings = Settings()
