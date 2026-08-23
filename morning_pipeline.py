#!/usr/bin/env python3
"""
LeadFlow AI — Morning Pipeline
═══════════════════════════════

Your daily AI-powered lead generation pipeline.
Run this every morning to automatically:

  1. Scrape FinSMEs for newly funded startups
  2. Extract structured data with AI
  3. Enrich with founder/CTO contacts
  4. Detect AI opportunities
  5. Match your portfolio
  6. Generate personalized outreach emails
  7. Save everything to SQLite + Google Sheets

Usage:
    python morning_pipeline.py                          # FinSMEs pipeline (default)
    python morning_pipeline.py --source remoteok        # RemoteOK job board
    python morning_pipeline.py --source all             # Every registered source
    python morning_pipeline.py --source all --query "AI engineer"
                                                        # Keyword feed across all sources
    python morning_pipeline.py --source techcrunch --query fintech
                                                        # Funding news filtered by topic
    python morning_pipeline.py --pages 2                # Custom page count (FinSMEs)
    python morning_pipeline.py --skip-scrape            # Re-process existing leads

Sources: finsmes, remote_co, remoteok, remotive, hn_hiring, working_nomads,
         techcrunch, eu_startups, tech_eu, venturebeat, sifted,
         'feeds' (all except the browser-based sources), or 'all'.
"""
import asyncio
import sys
import time
import argparse
from datetime import datetime, timezone

from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn
from rich.table import Table
from rich import box

from leadflow.config import settings
from leadflow.database import (
    init_db,
    lead_exists,
    create_lead,
    update_lead,
    get_leads_needing_processing,
    has_any_leads,
)
from leadflow.models import LeadStatus, PipelineResult
from leadflow.sources import (
    scrape_source,
    scrape_all_sources,
    source_choices,
    source_kind,
    source_label,
    hiring_sources,
)
from leadflow.extractor import extract_lead_data, extract_job_lead
from leadflow.enricher import enrich_lead
from leadflow.analyzer import detect_opportunity
from leadflow.matcher import match_portfolio
from leadflow.outreach import generate_outreach
from leadflow.sheets import sync_leads_to_sheet
from leadflow.utils import logger, parse_date, parse_funding_amount

console = Console()


def print_banner():
    """Print the LeadFlow AI startup banner."""
    banner = """
[bold cyan]╔═══════════════════════════════════════════════════╗
║                                                   ║
║   ██╗     ███████╗ █████╗ ██████╗ ███████╗██╗     ║
║   ██║     ██╔════╝██╔══██╗██╔══██╗██╔════╝██║     ║
║   ██║     █████╗  ███████║██║  ██║█████╗  ██║     ║
║   ██║     ██╔══╝  ██╔══██║██║  ██║██╔══╝  ██║     ║
║   ███████╗███████╗██║  ██║██████╔╝██║     ███████╗║
║   ╚══════╝╚══════╝╚═╝  ╚═╝╚═════╝ ╚═╝     ╚══════╝║
║                                                   ║
║          [bold yellow]AI-Powered Lead Generation[/bold yellow]             ║
║              [dim]v1.0 — Morning Pipeline[/dim]             ║
║                                                   ║
╚═══════════════════════════════════════════════════╝[/bold cyan]
"""
    console.print(banner)
    console.print(f"  [dim]Started at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}[/dim]\n")


async def step_1_scrape_source(source: str, query: str, pages: int, first_run: bool) -> list[dict]:
    """Step 1: scrape one lead source (or all), filtered by the keyword feed."""
    console.print(f"\n[bold blue]━━━ Step 1: Scraping {source_label(source)} ━━━[/bold blue]")
    if query.strip():
        console.print(f"  [dim]Keyword feed: '{query}'[/dim]")

    if source == "all":
        results = await scrape_all_sources(
            query=query, stop_condition=lead_exists,
            pages=pages, first_run=first_run,
        )
    elif source == "feeds":
        # The 'feeds' preset: every source except the browser-based ones
        # (FinSMEs, Remote.co) — plain-HTTP feeds that work from any network.
        from leadflow.sources import feed_source_keys
        results = await scrape_all_sources(
            query=query, stop_condition=lead_exists,
            pages=pages, first_run=first_run,
            keys=feed_source_keys(),
        )
    else:
        results = await scrape_source(
            source, query=query, stop_condition=lead_exists,
            pages=pages, first_run=first_run,
        )

    for r in results:
        if lead_exists(r["article"].url):
            logger.info(f"  ⊘ Skipping (already exists): {r['article'].title[:60]}...")

    console.print(f"\n  [green]✓ Found {len(results)} new items[/green]")
    return results


async def step_2_extract(scraped_data: list[dict]) -> list[int]:
    """Step 2: Extract structured data from articles using LLM."""
    console.print("\n[bold blue]━━━ Step 2: Extracting Lead Data (AI) ━━━[/bold blue]")

    lead_ids = []

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        console=console,
    ) as progress:
        task = progress.add_task("Extracting...", total=len(scraped_data))

        for item in scraped_data:
            article = item["article"]
            full_text = item["full_text"]
            source = item.get("source", "finsmes")
            kind = item.get("kind", source_kind(source))

            try:
                if kind == "hiring":
                    extracted = await extract_job_lead(full_text)
                else:
                    extracted = await extract_lead_data(full_text)

                if extracted:
                    lead = create_lead(
                        article_url=article.url,
                        article_title=extracted.job_title or article.title,
                        article_date=parse_date(article.date) if article.date else None,
                        raw_article_text=full_text,
                        source=source,
                        company_name=extracted.company_name,
                        company_description=extracted.company_description,
                        headquarters=extracted.headquarters,
                        industry=extracted.industry,
                        company_website=extracted.company_website,
                        funding_amount=extracted.funding_amount,
                        funding_amount_usd=parse_funding_amount(extracted.funding_amount) if extracted.funding_amount else None,
                        funding_round=extracted.funding_round,
                        lead_investors=extracted.lead_investors,
                        other_investors=extracted.other_investors,
                        total_raised=extracted.total_raised,
                        use_of_funds=extracted.use_of_funds,
                        founder_name=extracted.founder_name,
                        cto_name=extracted.cto_name,
                        status=LeadStatus.NEW,
                    )
                    lead_ids.append(lead.id)
                else:
                    logger.warning(f"  ✗ Extraction returned nothing for: {article.title[:60]}")
            except Exception as e:
                logger.error(f"  ✗ Extraction failed for {article.title[:60]}: {e}")

            progress.advance(task)

    console.print(f"\n  [green]✓ Extracted {len(lead_ids)} leads[/green]")
    return lead_ids


async def step_3_enrich(lead_ids: list[int]) -> int:
    """Step 3: Enrich leads with contact information."""
    console.print("\n[bold blue]━━━ Step 3: Enriching Contacts ━━━[/bold blue]")

    enriched_count = 0

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        console=console,
    ) as progress:
        task = progress.add_task("Enriching...", total=len(lead_ids))

        for lead_id in lead_ids:
            try:
                from leadflow.database import get_lead
                lead = get_lead(lead_id)
                # Only advance leads that are at the enrichment stage
                if not lead or lead.status != LeadStatus.NEW:
                    continue

                enrichment = await enrich_lead({
                    "company_name": lead.company_name,
                    "company_description": lead.company_description,
                    "headquarters": lead.headquarters,
                    "industry": lead.industry,
                    "company_website": lead.company_website,
                    "founder_name": lead.founder_name,
                    "cto_name": lead.cto_name,
                    "article_excerpt": (lead.raw_article_text or "")[:500],
                })

                if enrichment:
                    update_lead(
                        lead_id,
                        company_linkedin=enrichment.get("company_linkedin"),
                        founder_email=enrichment.get("founder_email") or lead.founder_email,
                        founder_name=enrichment.get("founder_name") or lead.founder_name,
                        cto_email=enrichment.get("cto_email") or lead.cto_email,
                        cto_name=enrichment.get("cto_name") or lead.cto_name,
                        target_contact_name=enrichment.get("target_contact_name"),
                        target_contact_title=enrichment.get("target_contact_title"),
                        status=LeadStatus.ENRICHED,
                    )
                    enriched_count += 1

            except Exception as e:
                logger.error(f"  ✗ Enrichment failed for lead {lead_id}: {e}")

            progress.advance(task)

    console.print(f"\n  [green]✓ Enriched {enriched_count} leads[/green]")
    return enriched_count


async def step_4_analyze(lead_ids: list[int]) -> int:
    """Step 4: Detect AI opportunities for each lead."""
    console.print("\n[bold blue]━━━ Step 4: Detecting AI Opportunities ━━━[/bold blue]")

    analyzed_count = 0

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        console=console,
    ) as progress:
        task = progress.add_task("Analyzing...", total=len(lead_ids))

        for lead_id in lead_ids:
            try:
                from leadflow.database import get_lead
                lead = get_lead(lead_id)
                # Only advance leads that finished enrichment
                if not lead or lead.status != LeadStatus.ENRICHED:
                    continue

                opportunity = await detect_opportunity(
                    company_name=lead.company_name,
                    industry=lead.industry or "",
                    description=lead.company_description or "",
                    headquarters=lead.headquarters or "",
                    website=lead.company_website or "",
                    funding_amount=lead.funding_amount or "",
                    funding_round=lead.funding_round or "",
                    use_of_funds=lead.use_of_funds or "",
                    article_text=lead.raw_article_text or "",
                )

                if opportunity:
                    update_lead(
                        lead_id,
                        ai_opportunity=opportunity.opportunity,
                        ai_opportunity_score=opportunity.score,
                        suggested_solution=opportunity.suggested_solution,
                        status=LeadStatus.ANALYZED,
                    )
                    analyzed_count += 1

            except Exception as e:
                logger.error(f"  ✗ Analysis failed for lead {lead_id}: {e}")

            progress.advance(task)

    console.print(f"\n  [green]✓ Analyzed {analyzed_count} leads for AI opportunities[/green]")
    return analyzed_count


async def step_5_match(lead_ids: list[int]) -> int:
    """Step 5: Match portfolio projects to each lead."""
    console.print("\n[bold blue]━━━ Step 5: Matching Portfolio ━━━[/bold blue]")

    matched_count = 0

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        console=console,
    ) as progress:
        task = progress.add_task("Matching...", total=len(lead_ids))

        for lead_id in lead_ids:
            try:
                from leadflow.database import get_lead
                lead = get_lead(lead_id)
                # Only advance leads that finished analysis
                if not lead or lead.status != LeadStatus.ANALYZED:
                    continue

                match = await match_portfolio(
                    company_name=lead.company_name,
                    industry=lead.industry or "",
                    description=lead.company_description or "",
                    opportunity=lead.ai_opportunity or "",
                )

                if match:
                    update_lead(
                        lead_id,
                        matched_projects=", ".join(match.matched_projects),
                        portfolio_match=match.relevance_explanation,
                        talking_points=", ".join(match.talking_points),
                        status=LeadStatus.MATCHED,
                    )
                    matched_count += 1

            except Exception as e:
                logger.error(f"  ✗ Matching failed for lead {lead_id}: {e}")

            progress.advance(task)

    console.print(f"\n  [green]✓ Matched portfolio to {matched_count} leads[/green]")
    return matched_count


async def step_6_outreach(lead_ids: list[int]) -> int:
    """Step 6: Generate personalized outreach emails."""
    console.print("\n[bold blue]━━━ Step 6: Generating Outreach Emails ━━━[/bold blue]")

    drafted_count = 0

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        console=console,
    ) as progress:
        task = progress.add_task("Drafting emails...", total=len(lead_ids))

        for lead_id in lead_ids:
            try:
                from leadflow.database import get_lead
                lead = get_lead(lead_id)
                # Only advance leads that finished portfolio matching
                if not lead or lead.status != LeadStatus.MATCHED:
                    continue

                # For job-board leads the article_title is the role they're
                # actively hiring for — surface it as a hiring signal in the email.
                job_title = lead.article_title if (lead.source or "") in hiring_sources() else ""

                draft = await generate_outreach(
                    company_name=lead.company_name,
                    industry=lead.industry or "",
                    description=lead.company_description or "",
                    funding_amount=lead.funding_amount or "",
                    funding_round=lead.funding_round or "",
                    headquarters=lead.headquarters or "",
                    opportunity=lead.ai_opportunity or "",
                    suggested_solution=lead.suggested_solution or "",
                    matched_projects=lead.matched_projects or "",
                    talking_points=lead.talking_points or "",
                    contact_name=lead.target_contact_name or lead.founder_name or "",
                    contact_title=lead.target_contact_title or "",
                    job_title=job_title,
                )

                if draft:
                    update_lead(
                        lead_id,
                        outreach_subject=draft.subject,
                        outreach_email=draft.body,
                        status=LeadStatus.DRAFTED,
                    )
                    drafted_count += 1

            except Exception as e:
                logger.error(f"  ✗ Outreach generation failed for lead {lead_id}: {e}")

            progress.advance(task)

    console.print(f"\n  [green]✓ Drafted {drafted_count} personalized emails[/green]")
    return drafted_count


async def step_7_sync(lead_ids: list[int]) -> bool:
    """Step 7: Sync all leads to Google Sheets."""
    console.print("\n[bold blue]━━━ Step 7: Syncing to Google Sheets ━━━[/bold blue]")

    from leadflow.database import get_lead
    leads = [get_lead(lid) for lid in lead_ids if get_lead(lid) is not None]
    leads = [l for l in leads if l is not None]

    if leads:
        success = sync_leads_to_sheet(leads)
        if success:
            console.print(f"\n  [green]✓ Synced {len(leads)} leads to Google Sheets[/green]")
        else:
            console.print(f"\n  [yellow]⚠ Google Sheets sync skipped or failed[/yellow]")
        return success
    return False


def print_summary(result: PipelineResult, lead_ids: list[int]):
    """Print a beautiful summary of the pipeline run."""
    console.print("\n")

    # Summary panel
    summary = Table(box=box.ROUNDED, title="Pipeline Summary", title_style="bold cyan")
    summary.add_column("Metric", style="bold")
    summary.add_column("Count", justify="right")

    summary.add_row("Articles Found", str(result.articles_found))
    summary.add_row("Leads Extracted", str(result.leads_extracted))
    summary.add_row("Leads Enriched", str(result.leads_enriched))
    summary.add_row("Opportunities Detected", str(result.opportunities_detected))
    summary.add_row("Portfolios Matched", str(result.portfolios_matched))
    summary.add_row("Emails Drafted", str(result.emails_drafted))
    summary.add_row("Duration", f"{result.duration_seconds:.1f}s")

    if result.errors:
        summary.add_row("Errors", f"[red]{len(result.errors)}[/red]")

    console.print(summary)

    # Lead details table
    if lead_ids:
        from leadflow.database import get_lead
        details = Table(
            box=box.SIMPLE_HEAVY,
            title="\nToday's Leads",
            title_style="bold green",
        )
        details.add_column("#", style="dim", width=4)
        details.add_column("Company", style="bold", max_width=25)
        details.add_column("Funding", max_width=15)
        details.add_column("Industry", max_width=15)
        details.add_column("AI Score", justify="center", max_width=8)
        details.add_column("Projects Matched", max_width=30)
        details.add_column("Status", max_width=10)

        for lid in lead_ids[:20]:  # Show first 20
            lead = get_lead(lid)
            if not lead:
                continue

            score = ""
            if lead.ai_opportunity_score:
                score_val = lead.ai_opportunity_score
                if score_val >= 7:
                    score = f"[green]{score_val}/10[/green]"
                elif score_val >= 4:
                    score = f"[yellow]{score_val}/10[/yellow]"
                else:
                    score = f"[red]{score_val}/10[/red]"

            details.add_row(
                str(lead.id),
                lead.company_name or "—",
                lead.funding_amount or "—",
                lead.industry or "—",
                score or "—",
                lead.matched_projects or "—",
                lead.status.value if lead.status else "—",
            )

        console.print(details)

    console.print("\n[bold green]✓ Pipeline complete![/bold green]")
    console.print("[dim]Review your leads and personalize the emails before sending.[/dim]\n")


async def run_pipeline(pages: int = None, skip_scrape: bool = False, source: str = "finsmes", query: str = ""):
    """Run the full morning pipeline for the selected lead source(s)."""
    start_time = time.time()
    result = PipelineResult()

    # Init database
    init_db()

    if skip_scrape:
        # Re-process existing leads that haven't been fully drafted yet.
        # Each step only advances leads at its own stage, so a run resumes
        # from wherever each lead left off.
        console.print("[yellow]Skipping scraping — re-processing existing leads...[/yellow]")
        # Respect the --source flag: skip-scrape resumes only the selected source
        # unless 'all' (which resumes every lead still in progress).
        existing_leads = get_leads_needing_processing(source=source)
        lead_ids = [l.id for l in existing_leads]
        result.articles_found = len(lead_ids)
        result.leads_extracted = len(lead_ids)
    else:
        # Check for first run
        first_run = not has_any_leads()

        target_pages = pages
        if target_pages is None:
            if first_run:
                target_pages = 25
            else:
                target_pages = settings.SCRAPE_PAGES

        # Step 1: Scrape the selected source(s), filtered by the keyword feed
        scraped: list[dict] = await step_1_scrape_source(source, query, target_pages, first_run)
        result.articles_found = len(scraped)

        if not scraped:
            console.print("\n[yellow]No new leads found. Pipeline complete.[/yellow]")
            return result

        # Step 2: Extract
        lead_ids = await step_2_extract(scraped)
        result.leads_extracted = len(lead_ids)

    if not lead_ids:
        console.print("\n[yellow]No leads to process. Pipeline complete.[/yellow]")
        return result

    # Step 3: Enrich
    result.leads_enriched = await step_3_enrich(lead_ids)

    # Step 4: Analyze
    result.opportunities_detected = await step_4_analyze(lead_ids)

    # Step 5: Match
    result.portfolios_matched = await step_5_match(lead_ids)

    # Step 6: Outreach
    result.emails_drafted = await step_6_outreach(lead_ids)

    # Step 7: Sync to Sheets
    await step_7_sync(lead_ids)

    # Done
    result.duration_seconds = time.time() - start_time
    print_summary(result, lead_ids)
    return result


def main():
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="LeadFlow AI — Morning Lead Generation Pipeline"
    )
    parser.add_argument(
        "--pages",
        type=int,
        default=None,
        help=f"Number of FinSMEs pages to scrape (default: {settings.SCRAPE_PAGES})",
    )
    parser.add_argument(
        "--skip-scrape",
        action="store_true",
        help="Skip scraping and continue processing existing leads from their current stage",
    )
    parser.add_argument(
        "--source",
        choices=source_choices(),
        default="finsmes",
        help=(
            "Lead source(s) to scrape: finsmes (default), remote_co, remoteok, "
            "remotive, hn_hiring, working_nomads, techcrunch, eu_startups, "
            "tech_eu, venturebeat, sifted, or all"
        ),
    )
    parser.add_argument(
        "--query",
        default="",
        help=(
            "Keyword feed to filter leads by, e.g. \"AI engineer\", "
            "\"embedded systems\" or \"fintech\". Every source keeps only "
            "items matching all tokens. Empty = everything."
        ),
    )

    args = parser.parse_args()

    print_banner()

    # Validate config
    if not settings.GEMINI_API_KEY or settings.GEMINI_API_KEY == "your_gemini_api_key_here":
        console.print("[bold red]ERROR: GEMINI_API_KEY not configured![/bold red]")
        console.print("Copy .env.example to .env and add your Gemini API key.")
        sys.exit(1)

    asyncio.run(
        run_pipeline(
            pages=args.pages,
            skip_scrape=args.skip_scrape,
            source=args.source,
            query=args.query,
        )
    )


if __name__ == "__main__":
    main()
