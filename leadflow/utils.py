"""
LeadFlow AI — Shared Utilities
Common helpers used across modules.
"""
import re
import html
import yaml
import logging
from pathlib import Path
from datetime import datetime
from typing import Optional

from rich.console import Console
from rich.logging import RichHandler

from leadflow.config import settings


# ── Logging ────────────────────────────────────────────

console = Console()

logging.basicConfig(
    level=logging.INFO,
    format="%(message)s",
    handlers=[RichHandler(console=console, rich_tracebacks=True)],
)

logger = logging.getLogger("leadflow")


# ── Portfolio Loading ──────────────────────────────────

_portfolio_cache: Optional[dict] = None


def load_portfolio() -> dict:
    """Load and cache the portfolio configuration."""
    global _portfolio_cache
    if _portfolio_cache is not None:
        return _portfolio_cache

    portfolio_path = settings.PORTFOLIO_PATH
    if not portfolio_path.exists():
        logger.warning(f"Portfolio file not found at {portfolio_path}")
        return {}

    with open(portfolio_path, "r") as f:
        _portfolio_cache = yaml.safe_load(f)
    return _portfolio_cache


def get_portfolio_summary() -> str:
    """Get a formatted text summary of the portfolio for LLM context."""
    portfolio = load_portfolio()
    if not portfolio:
        return "No portfolio data available."

    lines = []
    profile = portfolio.get("profile", {})
    lines.append(f"Name: {profile.get('name', 'N/A')}")
    lines.append(f"Title: {profile.get('title', 'N/A')}")
    lines.append(f"Tagline: {profile.get('tagline', 'N/A')}")
    lines.append("")

    # Skills
    skills = portfolio.get("skills", {})
    if skills.get("primary"):
        lines.append(f"Primary Skills: {', '.join(skills['primary'])}")
    lines.append("")

    # Projects
    projects = portfolio.get("projects", [])
    for proj in projects:
        lines.append(f"Project: {proj['name']}")
        lines.append(f"  Description: {proj.get('description', 'N/A')}")
        lines.append(f"  Tech: {', '.join(proj.get('technologies', []))}")
        lines.append(f"  Industries: {', '.join(proj.get('industries', []))}")
        lines.append(f"  Capabilities: {', '.join(proj.get('capabilities', []))}")
        lines.append("")

    # Value props
    value_props = portfolio.get("value_propositions", [])
    if value_props:
        lines.append("Value Propositions:")
        for vp in value_props:
            lines.append(f"  - {vp}")

    return "\n".join(lines)


# ── Text Helpers ───────────────────────────────────────

def clean_text(text: str) -> str:
    """Clean scraped text: normalize whitespace, strip HTML artifacts."""
    text = html.unescape(text or "")  # &#x2F; → /, &amp; → &, …
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def parse_funding_amount(amount_str: str) -> Optional[float]:
    """
    Parse funding amount strings like '$9.5M', '$2.5B', '$500K' into floats (USD).
    Returns None if parsing fails.
    """
    if not amount_str:
        return None

    amount_str = amount_str.strip().replace(",", "").replace(" ", "")

    multipliers = {
        "K": 1_000,
        "M": 1_000_000,
        "B": 1_000_000_000,
    }

    match = re.search(r"\$?([\d.]+)\s*([KMB])?", amount_str, re.IGNORECASE)
    if not match:
        return None

    value = float(match.group(1))
    suffix = (match.group(2) or "").upper()
    return value * multipliers.get(suffix, 1)


def parse_date(date_str: str) -> Optional[datetime]:
    """Try multiple date formats to parse a date string."""
    formats = [
        "%B %d, %Y",      # August 5, 2026
        "%b %d, %Y",      # Aug 5, 2026
        "%Y-%m-%d",        # 2026-08-05
        "%m/%d/%Y",        # 08/05/2026
        "%d %B %Y",        # 5 August 2026
        "%d %b %Y",        # 5 Aug 2026
    ]
    date_str = date_str.strip()
    for fmt in formats:
        try:
            return datetime.strptime(date_str, fmt)
        except ValueError:
            continue
    return None


def truncate(text: str, max_length: int = 200) -> str:
    """Truncate text to max_length with ellipsis."""
    if len(text) <= max_length:
        return text
    return text[: max_length - 3] + "..."
