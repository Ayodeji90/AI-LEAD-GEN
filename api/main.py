"""
LeadFlow AI — FastAPI Application
Web dashboard and API for managing leads.
"""
import csv
import io
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, Request, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from leadflow.database import (
    init_db,
    get_all_leads,
    get_pipeline_stats,
    get_lead,
    get_leads_by_status,
    get_leads_by_source,
    update_lead,
)
from leadflow.models import LeadStatus, OutreachStatus
from leadflow.sources import source_keys

# ── App Setup ──────────────────────────────────────────

app = FastAPI(
    title="LeadFlow AI",
    description="AI-Powered Lead Generation Dashboard",
    version="1.1.0",
)

BASE_DIR = Path(__file__).resolve().parent
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")


@app.on_event("startup")
async def startup():
    init_db()


# ── Helpers ────────────────────────────────────────────

def _leads_for_status(status: str | None, source: str | None = None, limit: int = 200):
    """Resolve optional status + source filters into a lead list."""
    if source and source != "all":
        status_enum = None
        if status and status != "all":
            try:
                status_enum = LeadStatus(status)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Invalid status: {status}")
        return get_leads_by_source(source, status=status_enum, limit=limit)
    if not status or status == "all":
        return get_all_leads(limit=limit)
    try:
        return get_leads_by_status(LeadStatus(status), limit=limit)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid status: {status}")


def _lead_to_dict(lead) -> dict:
    """Serialize a Lead to a JSON-friendly dict."""
    return {
        "id": lead.id,
        "company_name": lead.company_name,
        "industry": lead.industry,
        "headquarters": lead.headquarters,
        "funding_amount": lead.funding_amount,
        "funding_round": lead.funding_round,
        "ai_opportunity": lead.ai_opportunity,
        "ai_opportunity_score": lead.ai_opportunity_score,
        "suggested_solution": lead.suggested_solution,
        "matched_projects": lead.matched_projects,
        "talking_points": lead.talking_points,
        "outreach_subject": lead.outreach_subject,
        "source": lead.source or "finsmes",
        "status": lead.status.value if lead.status else None,
        "created_at": lead.created_at.isoformat() if lead.created_at else None,
    }


# ── Dashboard Routes ───────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, status: str = None, source: str = None):
    """Main dashboard showing all leads, optionally filtered by status/source."""
    try:
        leads = _leads_for_status(status, source)
    except HTTPException:
        leads = get_all_leads(limit=100)
        status = None

    stats = get_pipeline_stats()

    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "leads": leads,
            "stats": stats,
            "current_status": status or "all",
            "current_source": source or "all",
            "statuses": [s.value for s in LeadStatus],
            "sources": source_keys(),
        },
    )


@app.get("/lead/{lead_id}", response_class=HTMLResponse)
async def lead_detail(request: Request, lead_id: int):
    """Detailed view of a single lead."""
    lead = get_lead(lead_id)
    if not lead:
        return HTMLResponse("<h1>Lead not found</h1>", status_code=404)

    return templates.TemplateResponse(
        "lead_detail.html",
        {
            "request": request,
            "lead": lead,
            "statuses": [s.value for s in LeadStatus],
        },
    )


# ── API Routes ─────────────────────────────────────────

@app.get("/api/leads")
async def api_leads(status: str = None, source: str = None, limit: int = 100):
    """Get leads as JSON, optionally filtered by status/source."""
    leads = _leads_for_status(status, source, limit=limit)
    return {
        "count": len(leads),
        "leads": [_lead_to_dict(l) for l in leads],
    }


@app.get("/api/leads/export")
async def api_leads_export(status: str = None, source: str = None):
    """Export leads to CSV, optionally filtered by status/source."""
    leads = _leads_for_status(status, source)

    columns = [
        "id", "source", "company_name", "industry", "headquarters", "company_website",
        "funding_amount", "funding_round", "lead_investors", "founder_name",
        "founder_email", "cto_name", "cto_email", "target_contact_name",
        "target_contact_title", "ai_opportunity", "ai_opportunity_score",
        "suggested_solution", "matched_projects", "talking_points",
        "outreach_subject", "outreach_email", "status", "article_url",
    ]

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns)
    writer.writeheader()
    for lead in leads:
        writer.writerow(
            {
                col: (getattr(lead, col) or "") for col in columns
            }
        )

    filename = f"leads_{datetime.now().strftime('%Y%m%d')}.csv"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/stats")
async def api_stats():
    """Get pipeline statistics."""
    return get_pipeline_stats()


class StatusUpdate(BaseModel):
    status: str


@app.post("/api/leads/{lead_id}/status")
async def api_update_status(lead_id: int, payload: StatusUpdate):
    """Update a lead's status (e.g. mark as sent/replied/closed)."""
    lead = get_lead(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    try:
        new_status = LeadStatus(payload.status)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid status: {payload.status}")

    kwargs: dict = {"status": new_status}

    # Keep the outreach pipeline status in sync + schedule follow-ups
    if new_status == LeadStatus.SENT:
        kwargs["outreach_status"] = OutreachStatus.SENT
        kwargs["follow_up_date"] = datetime.now(timezone.utc) + timedelta(days=3)
    elif new_status == LeadStatus.REPLIED:
        kwargs["outreach_status"] = OutreachStatus.REPLIED
    elif new_status == LeadStatus.CLOSED:
        kwargs["outreach_status"] = OutreachStatus.CLOSED

    updated = update_lead(lead_id, **kwargs)
    return {
        "id": updated.id,
        "status": updated.status.value if updated.status else None,
        "outreach_status": updated.outreach_status.value if updated.outreach_status else None,
        "follow_up_date": updated.follow_up_date.isoformat() if updated.follow_up_date else None,
    }
