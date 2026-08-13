"""
LeadFlow AI — Data Models
SQLAlchemy ORM models + Pydantic schemas for the lead pipeline.
"""
import enum
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field
from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    Float,
    DateTime,
    Enum as SAEnum,
    Boolean,
    create_engine,
)
from sqlalchemy.orm import declarative_base, Session

Base = declarative_base()


# ── Enums ──────────────────────────────────────────────

class LeadStatus(str, enum.Enum):
    NEW = "new"
    ENRICHED = "enriched"
    ANALYZED = "analyzed"
    MATCHED = "matched"
    DRAFTED = "drafted"
    SENT = "sent"
    REPLIED = "replied"
    CLOSED = "closed"


class OutreachStatus(str, enum.Enum):
    NOT_SENT = "not_sent"
    SENT = "sent"
    REPLIED = "replied"
    FOLLOW_UP = "follow_up"
    CLOSED = "closed"


# ── SQLAlchemy Models ──────────────────────────────────

class Lead(Base):
    """Core lead record — one per funded startup."""
    __tablename__ = "leads"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # --- Source ---
    article_url = Column(String(500), unique=True, nullable=False)
    article_title = Column(String(500))
    article_date = Column(DateTime)
    source = Column(String(100), default="finsmes")

    # --- Company Info ---
    company_name = Column(String(300), nullable=False)
    company_description = Column(Text)
    company_website = Column(String(500))
    company_linkedin = Column(String(500))
    headquarters = Column(String(300))
    industry = Column(String(200))

    # --- Funding ---
    funding_amount = Column(String(100))
    funding_amount_usd = Column(Float)
    funding_round = Column(String(100))
    lead_investors = Column(Text)
    other_investors = Column(Text)
    total_raised = Column(String(100))
    use_of_funds = Column(Text)

    # --- Contacts ---
    founder_name = Column(String(300))
    founder_linkedin = Column(String(500))
    founder_email = Column(String(300))
    cto_name = Column(String(300))
    cto_linkedin = Column(String(500))
    cto_email = Column(String(300))
    target_contact_name = Column(String(300))
    target_contact_title = Column(String(200))
    target_contact_email = Column(String(300))
    target_contact_linkedin = Column(String(500))

    # --- AI Analysis ---
    ai_opportunity = Column(Text)
    ai_opportunity_score = Column(Float)
    suggested_solution = Column(Text)
    portfolio_match = Column(Text)
    matched_projects = Column(Text)
    talking_points = Column(Text)

    # --- Outreach ---
    outreach_email = Column(Text)
    outreach_subject = Column(String(500))
    outreach_status = Column(SAEnum(OutreachStatus), default=OutreachStatus.NOT_SENT)
    follow_up_date = Column(DateTime)

    # --- Metadata ---
    status = Column(SAEnum(LeadStatus), default=LeadStatus.NEW)
    raw_article_text = Column(Text)
    notes = Column(Text)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<Lead(id={self.id}, company='{self.company_name}', status='{self.status}')>"


# ── Pydantic Schemas ───────────────────────────────────

class ArticleData(BaseModel):
    """Raw data scraped from a listing page (FinSMEs article or Remote.co job)."""
    url: str
    title: str
    date: Optional[str] = None
    excerpt: Optional[str] = None
    # Used by Remote.co job cards: company name / location hint when the
    # listing exposes them (location hint goes in excerpt).
    company: Optional[str] = None


class ExtractedLead(BaseModel):
    """Structured data extracted from article text by the LLM."""
    company_name: str
    company_description: Optional[str] = None
    headquarters: Optional[str] = None
    industry: Optional[str] = None
    company_website: Optional[str] = None
    funding_amount: Optional[str] = None
    funding_round: Optional[str] = None
    lead_investors: Optional[str] = None
    other_investors: Optional[str] = None
    total_raised: Optional[str] = None
    use_of_funds: Optional[str] = None
    founder_name: Optional[str] = None
    cto_name: Optional[str] = None
    customers: Optional[str] = None
    # Job-board sources (Remote.co): the role being hired for.
    job_title: Optional[str] = None


class EnrichedContact(BaseModel):
    """Contact info gathered during enrichment."""
    name: Optional[str] = None
    title: Optional[str] = None
    email: Optional[str] = None
    linkedin: Optional[str] = None


class AIOpportunity(BaseModel):
    """AI opportunity analysis for a lead."""
    opportunity: str
    score: float = Field(ge=0, le=10, description="How relevant is this opportunity (0-10)")
    reasoning: str
    suggested_solution: str


class PortfolioMatch(BaseModel):
    """Result of matching portfolio to a lead."""
    matched_projects: list[str]
    relevance_explanation: str
    talking_points: list[str]


class OutreachDraft(BaseModel):
    """Generated outreach email draft."""
    subject: str
    body: str
    personalization_notes: str


class PipelineResult(BaseModel):
    """Summary of a pipeline run."""
    articles_found: int = 0
    leads_extracted: int = 0
    leads_enriched: int = 0
    opportunities_detected: int = 0
    portfolios_matched: int = 0
    emails_drafted: int = 0
    errors: list[str] = Field(default_factory=list)
    duration_seconds: float = 0.0
