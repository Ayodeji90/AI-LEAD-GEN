#!/usr/bin/env python3
"""
LeadFlow AI — Remote.co Offline Scraper / Processor
════════════════════════════════════════════════════

Splits the Remote.co run into two phases so the geo-block and the Freebuff
connection never fight each other:

  PHASE 1 — with the VPN connected (Freebuff is unreachable, run this yourself)
      .venv/bin/python remote_co_offline.py scrape
      → scrapes remote.co live from the US IP and saves remote_co_fresh.json

  PHASE 2 — VPN disconnected, back in Freebuff
      .venv/bin/python remote_co_offline.py process
      → reads remote_co_fresh.json and runs the full pipeline
        (extract → enrich → analyze → match → draft) — Gemini works from any
        network, so no VPN is needed for this half.

Nothing to copy between phases: the JSON file does the handoff.
"""
import asyncio
import json
import os
import sys
import urllib.request
from pathlib import Path

from leadflow.config import settings
from leadflow.database import init_db, lead_exists
from leadflow.models import ArticleData
from leadflow.remote_co import RemoteCoScraper

from morning_pipeline import (
    step_2_extract,
    step_3_enrich,
    step_4_analyze,
    step_5_match,
    step_6_outreach,
    step_7_sync,
)

JSON_PATH = Path("remote_co_fresh.json")

# Strings Akamai puts on its block pages — if any of these appear in the
# response, the current egress IP is denied and scraping would be pointless.
BLOCK_MARKERS = ("access denied", "edgesuite.net", "you don't have permission")


def _egress_ip() -> str:
    """Return the current public IP (what the CDN sees)."""
    try:
        with urllib.request.urlopen("https://api.ipify.org", timeout=8) as r:
            return r.read().decode().strip()
    except Exception:
        return "unknown"


def _test_remote_co() -> str:
    """One fast request to remote.co; returns a status string for the user."""
    url = (
        "https://remote.co/remote-jobs/search"
        "?remoteoptions=100%25+Remote+Work&searchkeyword=AI+Engineer"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            body = r.read(4000).decode("utf-8", "ignore").lower()
            if any(m in body for m in BLOCK_MARKERS):
                return "BLOCKED"
            return "OK"
    except Exception:
        return "UNREACHABLE"


def test_ip():
    """Pre-flight check: is the current IP allowed to see remote.co?"""
    ip = _egress_ip()
    status = _test_remote_co()
    print(f"Your current egress IP: {ip}")
    if status == "OK":
        print("✅ remote.co is reachable from this IP — run 'scrape' now.")
        return
    if status == "BLOCKED":
        print("🚫 Akamai blocks this IP ('Access Denied'). This VPN server's IP is")
        print("   flagged. Switch servers: 'protonvpn disconnect' then")
        print("   'protonvpn connect --country US' (or NL / JP), then re-run:")
        print("       .venv/bin/python remote_co_offline.py test")
        print("   Repeat until it says ✅ (usually 1-4 tries).")
    else:
        print("📡 Can't reach remote.co at all — check the VPN is still connected.")
    sys.exit(1)


def _display_available() -> bool:
    """True when a graphical session exists, so Chrome can open a window.

    Headed real Chrome passes Cloudflare's managed challenge far more
    reliably than headless — VPN/datacenter IPs get hard challenges that
    headless Chrome never auto-solves (exactly what we hit last round).
    Fall back to headless only when there's no display at all (e.g. SSH).
    """
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


async def scrape():
    """Phase 1: live scrape (requires a non-Nigerian egress IP)."""
    headless = not _display_available()
    print("Scraping Remote.co live (keep the VPN connected)...\n")

    # Fast pre-flight: abort in seconds instead of burning 10+ minutes on a
    # scrape that Akamai would block anyway.
    ip = _egress_ip()
    status = _test_remote_co()
    print(f"  Egress IP: {ip} — remote.co: {status}")
    if status != "OK":
        print("  🚫 This IP is blocked. Disconnect, switch to another Proton server")
        print("  (US / NL / JP), and re-run: .venv/bin/python remote_co_offline.py test")
        print("  to find an allowed one first — then run 'scrape' again.")
        sys.exit(1)
    print()
    if not headless:
        print("ℹ A Chrome window will open and close by itself — don't touch or close it.\n")
    else:
        print("ℹ No display detected — running headless. If challenges fail, run this\n"
              "  from a desktop session instead (headed Chrome passes Cloudflare).\n")
    async with RemoteCoScraper(headless=headless) as scraper:
        results = await scraper.run()

    data = [
        {
            "article": r["article"].model_dump(),
            "full_text": r["full_text"],
        }
        for r in results
    ]
    JSON_PATH.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    print(f"\n✅ Saved {len(data)} postings to {JSON_PATH}")
    print("Now you can disconnect the VPN (protonvpn disconnect) and come back to Freebuff.")


async def process():
    """Phase 2: run saved postings through the full pipeline (no VPN needed)."""
    init_db()
    if not JSON_PATH.exists():
        print(f"No {JSON_PATH} found — run 'scrape' first (with the VPN connected).")
        sys.exit(1)

    raw = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    scraped = [
        {
            "article": ArticleData(**item["article"]),
            "full_text": item["full_text"],
            "source": "remote_co",
            "kind": "hiring",
        }
        for item in raw
    ]

    new = [r for r in scraped if not lead_exists(r["article"].url)]
    print(f"{len(scraped)} postings in file, {len(new)} new to the database")

    if not new:
        print("Nothing new to process.")
        return

    lead_ids = await step_2_extract(new)
    if not lead_ids:
        print("Extraction produced no leads — aborting.")
        return

    await step_3_enrich(lead_ids)
    await step_4_analyze(lead_ids)
    await step_5_match(lead_ids)
    await step_6_outreach(lead_ids)
    await step_7_sync(lead_ids)
    print("\n✅ Remote.co processing complete — review the leads in the dashboard")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "scrape"
    if mode == "scrape":
        asyncio.run(scrape())
    elif mode == "process":
        asyncio.run(process())
    elif mode == "test":
        test_ip()
    else:
        print("Usage: .venv/bin/python remote_co_offline.py [scrape|process|test]")
        sys.exit(1)
