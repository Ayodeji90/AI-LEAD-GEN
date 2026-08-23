#!/usr/bin/env python3
"""
LeadFlow AI — Remote.co Snapshot Ingest
════════════════════════════════════════

Run the Remote.co pipeline stages against the saved offline snapshots instead
of the live site.

Why this exists: remote.co's Akamai CDN geo-blocks Nigerian egress IPs, so
`morning_pipeline.py --source remote_co` finds nothing from this network. The
repo ships with fresh snapshots (captured on a working network), and this
script pushes those postings through the same extract → enrich → analyze →
match → draft stages so Remote.co leads land in the database/dashboard.

Usage:
    python remote_co_snapshot_ingest.py [listing.html] [job_detail.html]
"""
import asyncio
import sys
from pathlib import Path

from leadflow.config import settings
from leadflow.database import init_db, lead_exists
from leadflow.remote_co import parse_job_list_html, _is_worldwide
from leadflow.utils import logger

from morning_pipeline import (
    step_2_extract,
    step_3_enrich,
    step_4_analyze,
    step_5_match,
    step_6_outreach,
    step_7_sync,
)


def build_scraped_data(jobs) -> list[dict]:
    """
    Mirror RemoteCoScraper.run()'s output shape: prefer the detail-page blob,
    otherwise fall back to listing-derived text (company/title/location) so
    postings still become leads.
    """
    results = []
    for job in jobs:
        # Listing-derived fallback (same format as the scraper's paywall path).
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
    return results


async def main():
    listing_path = sys.argv[1] if len(sys.argv) > 1 else "remote_co_test.html"

    init_db()

    listing_html = Path(listing_path).read_text(encoding="utf-8", errors="ignore")
    jobs = parse_job_list_html(listing_html, settings.REMOTE_CO_BASE_URL)

    if settings.REMOTE_CO_ONLY_WORLDWIDE:
        before = len(jobs)
        jobs = [j for j in jobs if _is_worldwide(j)]
        logger.info(f"Filtered {before - len(jobs)} region-locked postings "
                    f"({len(jobs)} open to worldwide/remote)")

    new_jobs = [j for j in jobs if not lead_exists(j.url)]
    logger.info(f"{len(jobs)} postings parsed, {len(new_jobs)} are new to the database")

    # Note: the repo's saved job-detail snapshot belongs to a different posting
    # than the worldwide survivors, so we deliberately use listing-derived data
    # (company/title/location) rather than risk attaching mismatched content.
    scraped = build_scraped_data(new_jobs)
    if not scraped:
        print("\nNo new Remote.co postings to process (all already in database).")
        return

    print(f"\n[{len(scraped)}] Remote.co postings -> full pipeline run")
    for item in scraped:
        a = item["article"]
        print(f"  - {a.title[:60]} | company={a.company!r}")

    lead_ids = await step_2_extract(scraped)
    if not lead_ids:
        print("\nExtraction produced no leads — aborting.")
        return

    await step_3_enrich(lead_ids)
    await step_4_analyze(lead_ids)
    await step_5_match(lead_ids)
    await step_6_outreach(lead_ids)
    await step_7_sync(lead_ids)

    print("\n✓ Remote.co snapshot ingest complete — review leads in the dashboard")


if __name__ == "__main__":
    asyncio.run(main())
