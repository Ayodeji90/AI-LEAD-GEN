"""
LeadFlow AI — Google Sheets Integration
Syncs lead data to a Google Sheet for CRM tracking.
"""
from typing import Optional
from datetime import datetime

import gspread
from google.oauth2.service_account import Credentials

from leadflow.config import settings
from leadflow.models import Lead
from leadflow.utils import logger


# ── Google Sheets Client ──────────────────────────────

_gc: Optional[gspread.Client] = None

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# Column headers for the leads sheet
HEADERS = [
    "ID",
    "Date Found",
    "Company",
    "Source",
    "Industry",
    "Headquarters",
    "Website",
    "Funding Amount",
    "Funding Round",
    "Lead Investors",
    "Founder",
    "Founder Email",
    "CTO",
    "CTO Email",
    "Target Contact",
    "Contact Title",
    "AI Opportunity",
    "Opportunity Score",
    "Suggested Solution",
    "Matched Projects",
    "Talking Points",
    "Email Subject",
    "Email Body",
    "Outreach Status",
    "Follow-up Date",
    "Notes",
    "Article URL",
    "Status",
]


def get_sheets_client() -> Optional[gspread.Client]:
    """Initialize and return the Google Sheets client."""
    global _gc
    if _gc is not None:
        return _gc

    creds_file = settings.GOOGLE_SHEETS_CREDENTIALS_FILE
    if not creds_file or creds_file == "credentials.json":
        # Check if the file actually exists
        from pathlib import Path
        if not Path(creds_file).exists():
            logger.info("  Google Sheets credentials not configured — skipping sync")
            return None

    try:
        creds = Credentials.from_service_account_file(creds_file, scopes=SCOPES)
        _gc = gspread.authorize(creds)
        logger.info("  ✓ Google Sheets client initialized")
        return _gc
    except Exception as e:
        logger.error(f"  Failed to initialize Google Sheets: {e}")
        return None


def get_or_create_sheet() -> Optional[gspread.Spreadsheet]:
    """Get the configured Google Sheet or create the worksheet if needed."""
    gc = get_sheets_client()
    if gc is None:
        return None

    try:
        spreadsheet = gc.open_by_key(settings.GOOGLE_SHEET_ID)

        # Ensure the "Leads" worksheet exists with headers
        try:
            worksheet = spreadsheet.worksheet("Leads")
        except gspread.WorksheetNotFound:
            worksheet = spreadsheet.add_worksheet(title="Leads", rows=1000, cols=len(HEADERS))
            worksheet.append_row(HEADERS)
            logger.info("  ✓ Created 'Leads' worksheet with headers")

        return spreadsheet

    except Exception as e:
        logger.error(f"  Failed to access Google Sheet: {e}")
        return None


def _col_letter(idx: int) -> str:
    """0-indexed column index -> spreadsheet letters (0=A, 25=Z, 26=AA, ...)."""
    letters = ""
    idx += 1
    while idx:
        idx, rem = divmod(idx - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def lead_to_row(lead: Lead) -> list:
    """Convert a Lead object to a row for Google Sheets."""
    return [
        lead.id,
        lead.created_at.strftime("%Y-%m-%d %H:%M") if lead.created_at else "",
        lead.company_name or "",
        lead.source or "finsmes",
        lead.industry or "",
        lead.headquarters or "",
        lead.company_website or "",
        lead.funding_amount or "",
        lead.funding_round or "",
        lead.lead_investors or "",
        lead.founder_name or "",
        lead.founder_email or "",
        lead.cto_name or "",
        lead.cto_email or "",
        lead.target_contact_name or "",
        lead.target_contact_title or "",
        lead.ai_opportunity or "",
        lead.ai_opportunity_score or "",
        lead.suggested_solution or "",
        lead.matched_projects or "",
        lead.talking_points or "",
        lead.outreach_subject or "",
        lead.outreach_email or "",
        lead.outreach_status.value if lead.outreach_status else "not_sent",
        lead.follow_up_date.strftime("%Y-%m-%d") if lead.follow_up_date else "",
        lead.notes or "",
        lead.article_url or "",
        lead.status.value if lead.status else "new",
    ]


def sync_leads_to_sheet(leads: list[Lead]) -> bool:
    """
    Sync a list of leads to the Google Sheet.
    Appends new leads (checks by article_url to avoid duplicates).
    Returns True on success.
    """
    spreadsheet = get_or_create_sheet()
    if spreadsheet is None:
        logger.info("  Google Sheets sync skipped (not configured)")
        return False

    try:
        worksheet = spreadsheet.worksheet("Leads")

        # Get existing article URLs to avoid duplicates
        existing_data = worksheet.get_all_values()
        existing_urls = set()
        if len(existing_data) > 1:
            url_col_idx = HEADERS.index("Article URL")
            for row in existing_data[1:]:  # Skip header row
                if len(row) > url_col_idx:
                    existing_urls.add(row[url_col_idx])

        # Append new leads
        new_rows = []
        for lead in leads:
            if lead.article_url not in existing_urls:
                new_rows.append(lead_to_row(lead))

        if new_rows:
            worksheet.append_rows(new_rows, value_input_option="USER_ENTERED")
            logger.info(f"  ✓ Synced {len(new_rows)} new leads to Google Sheets")
        else:
            logger.info("  No new leads to sync to Google Sheets")

        return True

    except Exception as e:
        logger.error(f"  Google Sheets sync failed: {e}")
        return False


def update_lead_in_sheet(lead: Lead) -> bool:
    """Update an existing lead row in the sheet (matched by article_url)."""
    spreadsheet = get_or_create_sheet()
    if spreadsheet is None:
        return False

    try:
        worksheet = spreadsheet.worksheet("Leads")
        cell = worksheet.find(lead.article_url)
        if cell:
            row_num = cell.row
            new_row = lead_to_row(lead)
            end_col = _col_letter(len(HEADERS) - 1)
            worksheet.update(f"A{row_num}:{end_col}{row_num}", [new_row])
            logger.info(f"  ✓ Updated lead {lead.company_name} in Google Sheets")
            return True
        else:
            # Not found — append as new
            worksheet.append_row(lead_to_row(lead), value_input_option="USER_ENTERED")
            return True
    except Exception as e:
        logger.error(f"  Failed to update lead in sheet: {e}")
        return False
