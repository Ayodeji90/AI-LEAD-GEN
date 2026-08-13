"""
LeadFlow AI — Database Module
SQLite database operations with async support.
"""
import asyncio
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import create_engine, select, update, text
from sqlalchemy.orm import Session, sessionmaker

from leadflow.config import settings
from leadflow.models import Base, Lead, LeadStatus, OutreachStatus
from leadflow.utils import logger


# Use synchronous SQLite for simplicity in V1
# (async can be added later if needed for the API)
_sync_url = settings.DATABASE_URL.replace("sqlite+aiosqlite", "sqlite")
engine = create_engine(_sync_url, echo=False)
SessionLocal = sessionmaker(bind=engine)


# Columns added after the initial schema was shipped.
# init_db() runs a lightweight ALTER TABLE migration so existing
# databases pick them up without losing data.
_ADDITIONAL_COLUMNS = {
    "suggested_solution": "TEXT",
    "talking_points": "TEXT",
}


def init_db():
    """Create all tables if they don't exist, then run lightweight migrations."""
    Base.metadata.create_all(engine)
    _migrate()


def _migrate():
    """Add any missing columns to existing tables (SQLite ALTER TABLE)."""
    try:
        with get_session() as session:
            existing = {
                row[1]
                for row in session.execute(text("PRAGMA table_info(leads)")).fetchall()
            }
            for col, col_type in _ADDITIONAL_COLUMNS.items():
                if col not in existing:
                    session.execute(
                        text(f"ALTER TABLE leads ADD COLUMN {col} {col_type}")
                    )
                    logger.info(f"  Migration: added column leads.{col}")
            session.commit()
    except Exception as e:
        logger.warning(f"  Migration check failed (ignoring): {e}")


TERMINAL_STATUSES = {
    LeadStatus.DRAFTED,
    LeadStatus.SENT,
    LeadStatus.REPLIED,
    LeadStatus.CLOSED,
}

def get_session() -> Session:
    """Get a new database session."""
    return SessionLocal()


def lead_exists(article_url: str) -> bool:
    """Check if a lead with this article URL already exists."""
    with get_session() as session:
        result = session.execute(
            select(Lead.id).where(Lead.article_url == article_url)
        )
        return result.scalar() is not None


def create_lead(
    article_url: str,
    article_title: str,
    article_date: Optional[datetime] = None,
    raw_article_text: Optional[str] = None,
    **kwargs,
) -> Lead:
    """Create a new lead record."""
    with get_session() as session:
        lead = Lead(
            article_url=article_url,
            article_title=article_title,
            article_date=article_date,
            raw_article_text=raw_article_text,
            company_name=kwargs.get("company_name", "Unknown"),
            **{k: v for k, v in kwargs.items() if k != "company_name"},
        )
        session.add(lead)
        session.commit()
        session.refresh(lead)
        return lead


def update_lead(lead_id: int, **kwargs) -> Lead:
    """Update a lead record with new data."""
    with get_session() as session:
        lead = session.get(Lead, lead_id)
        if lead is None:
            raise ValueError(f"Lead {lead_id} not found")
        for key, value in kwargs.items():
            if hasattr(lead, key):
                setattr(lead, key, value)
        lead.updated_at = datetime.now(timezone.utc)
        session.commit()
        session.refresh(lead)
        return lead


def get_leads_by_status(status: LeadStatus, limit: int = 100) -> list[Lead]:
    """Get leads filtered by pipeline status."""
    with get_session() as session:
        result = session.execute(
            select(Lead)
            .where(Lead.status == status)
            .order_by(Lead.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


def get_leads_by_source(
    source: str, status: Optional[LeadStatus] = None, limit: int = 200
) -> list[Lead]:
    """Get leads filtered by lead source (e.g. 'finsmes' / 'remote_co')."""
    with get_session() as session:
        query = select(Lead).where(Lead.source == source)
        if status is not None:
            query = query.where(Lead.status == status)
        result = session.execute(query.order_by(Lead.created_at.desc()).limit(limit))
        return list(result.scalars().all())


def get_leads_needing_processing(source: Optional[str] = None, limit: int = 100) -> list[Lead]:
    """
    Get leads that still need pipeline work — i.e. anything not yet fully
    processed (status not in the terminal set: drafted/sent/replied/closed).
    Used by --skip-scrape to resume enrichment/analysis/matching/outreach
    from wherever each lead left off.
    """
    with get_session() as session:
        query = select(Lead).where(
            Lead.status.not_in([s.value for s in TERMINAL_STATUSES])
        )
        if source and source != "all":
            query = query.where(Lead.source == source)
        result = session.execute(query.order_by(Lead.created_at.desc()).limit(limit))
        return list(result.scalars().all())


def get_all_leads(limit: int = 200) -> list[Lead]:
    """Get all leads, newest first."""
    with get_session() as session:
        result = session.execute(
            select(Lead).order_by(Lead.created_at.desc()).limit(limit)
        )
        return list(result.scalars().all())


def has_any_leads() -> bool:
    """Check if the database has any leads at all."""
    with get_session() as session:
        result = session.execute(select(Lead.id).limit(1))
        return result.scalar() is not None


def get_lead(lead_id: int) -> Optional[Lead]:
    """Get a single lead by ID."""
    with get_session() as session:
        return session.get(Lead, lead_id)


def get_today_leads() -> list[Lead]:
    """Get leads created today."""
    today_start = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    with get_session() as session:
        result = session.execute(
            select(Lead)
            .where(Lead.created_at >= today_start)
            .order_by(Lead.created_at.desc())
        )
        return list(result.scalars().all())


def get_pipeline_stats() -> dict:
    """Get counts of leads by status."""
    with get_session() as session:
        stats = {}
        for status in LeadStatus:
            count = session.execute(
                select(Lead.id).where(Lead.status == status)
            ).all()
            stats[status.value] = len(count)
        stats["total"] = sum(stats.values())
        return stats
