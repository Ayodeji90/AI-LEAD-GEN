"""
LeadFlow AI — LLM-Powered Data Extraction
Uses Google Gemini to extract structured lead data from raw article text.
"""
import asyncio
import json
import re
import time
from typing import Optional

from google import genai
from google.genai.types import GenerateContentConfig

from leadflow.config import settings
from leadflow.models import ExtractedLead
from leadflow.utils import logger


# ── Gemini Client ──────────────────────────────────────

_client: Optional[genai.Client] = None

# Enforce a conservative global throttle across ALL pipeline LLM calls so
# batch runs don't trip the 429 quota error. Tunable via
# GEMINI_RATE_LIMIT_PER_MINUTE in .env.
_rate_limit_lock: Optional[asyncio.Lock] = None
_last_request_ts = 0.0


async def rate_limit():
    """Wait so we never exceed GEMINI_RATE_LIMIT_PER_MINUTE requests per 60s window."""
    global _rate_limit_lock, _last_request_ts
    if _rate_limit_lock is None:
        # Created lazily on first use so it binds to the active event loop.
        _rate_limit_lock = asyncio.Lock()
    min_interval = 60.0 / max(1, settings.GEMINI_RATE_LIMIT_PER_MINUTE)
    async with _rate_limit_lock:
        now = time.monotonic()
        wait = min_interval - (now - _last_request_ts)
        if wait > 0:
            logger.debug(f"  Rate limiting: waiting {wait:.1f}s before next LLM call")
            await asyncio.sleep(wait)
        _last_request_ts = time.monotonic()


def get_client() -> genai.Client:
    """Get or create the Gemini API client."""
    global _client
    if _client is None:
        _client = genai.Client(api_key=settings.GEMINI_API_KEY)
    return _client


async def llm_generate(prompt: str, config: GenerateContentConfig) -> Optional[str]:
    """
    Run a Gemini generation with rate limiting + model fallback.

    Tries the configured model first, then the fallback list, when a model is
    deprecated (404), over quota (429), or temporarily unavailable (503).
    Returns the trimmed response text, or None if every model failed.
    """
    await rate_limit()
    client = get_client()
    models = [settings.GEMINI_MODEL, *settings.GEMINI_FALLBACK_MODELS]
    last_error: Optional[str] = None

    for model in models:
        try:
            response = client.models.generate_content(model=model, contents=prompt, config=config)
            text = (response.text or "").strip()
            if text:
                logger.debug(f"  LLM response received from {model}")
                return text
            last_error = "Empty response"
        except Exception as e:
            last_error = f"{type(e).__name__}: {str(e)[:150]}"
            logger.warning(f"  Model {model} failed ({last_error}) — trying next model...")

    logger.error(f"  All LLM models failed for this request: {last_error}")
    return None


def _repair_json(text: str) -> str:
    """Patch common LLM truncation issues (unclosed braces / unterminated string)."""
    opens, closes = text.count("{"), text.count("}")
    if closes < opens:
        text = text + "}" * (opens - closes)
    if text.count('"') % 2 == 1:
        text = text + '"'
    opens, closes = text.count("{"), text.count("}")
    if closes < opens:
        text = text + "}" * (opens - closes)
    return text


def parse_llm_json(text: str) -> Optional[dict]:
    """
    Extract and parse a JSON object from an LLM response.

    Tolerates markdown fences, prose before/after the JSON, and common
    truncation. Returns a dict, or None if no valid JSON could be found.
    """
    if not text:
        return None
    text = text.strip()
    # Strip markdown fences (```json ... ```)
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    if text.startswith("json"):
        text = text[4:].strip()

    start = text.find("{")
    if start == -1:
        return None
    end = text.rfind("}")
    if end == -1:
        candidate = text[start:]
    else:
        candidate = text[start : end + 1]

    for attempt in (candidate, _repair_json(candidate)):
        try:
            return json.loads(attempt)
        except json.JSONDecodeError:
            continue
    return None


# ── Extraction ─────────────────────────────────────────

EXTRACTION_PROMPT = """You are a data extraction specialist. Extract structured information from this startup funding announcement article.

ARTICLE TEXT:
---
{article_text}
---

Extract the following fields. If a field is not mentioned in the article, use null.
Return ONLY valid JSON with these exact keys:

{{
  "company_name": "string - The startup/company name",
  "company_description": "string - What the company does (1-2 sentences)",
  "headquarters": "string - City, State/Country location",
  "industry": "string - Primary industry/sector (e.g., HealthTech, FinTech, SaaS, AI, Logistics)",
  "company_website": "string - Company website URL if mentioned",
  "funding_amount": "string - Amount raised (e.g., '$9.5M')",
  "funding_round": "string - Round type (e.g., 'Series A', 'Seed', 'Series B')",
  "lead_investors": "string - Lead investor(s) names, comma-separated",
  "other_investors": "string - Other participating investors, comma-separated",
  "total_raised": "string - Total amount raised to date if mentioned",
  "use_of_funds": "string - How the company plans to use the funding",
  "founder_name": "string - Founder/CEO name if mentioned",
  "cto_name": "string - CTO/Head of Engineering name if mentioned",
  "customers": "string - Notable customers/clients if mentioned"
}}

IMPORTANT: Return ONLY the JSON object, no markdown formatting, no code blocks, no explanation."""


async def extract_lead_data(article_text: str) -> Optional[ExtractedLead]:
    """
    Use Gemini to extract structured lead data from article text.
    Returns an ExtractedLead or None on failure.
    """
    if not article_text or len(article_text) < 50:
        logger.warning("  Article text too short for extraction")
        return None

    try:
        text = await llm_generate(
            EXTRACTION_PROMPT.format(article_text=article_text[:5000]),
            GenerateContentConfig(
                temperature=0.1,
                # Gemini 3.x flash models are thinking models — they consume
                # a large part of the token budget on chain-of-thought, so a
                # generous budget is needed to avoid truncated JSON.
                max_output_tokens=4096,
            ),
        )
        if not text:
            return None

        data = parse_llm_json(text)
        if data is None:
            logger.error("  Failed to parse LLM response as JSON")
            return None
        lead = ExtractedLead(**data)
        logger.info(f"  ✓ Extracted: {lead.company_name} | {lead.funding_amount} {lead.funding_round}")
        return lead

    except Exception as e:
        logger.error(f"  Extraction failed: {e}")
        return None


# ── Job-board extraction (Remote.co) ────────────────────────

JOB_EXTRACTION_PROMPT = """You are a data extraction specialist. Extract company information from this REMOTE JOB POSTING.

JOB POSTING TEXT:
---
{job_text}
---

The company is hiring for an AI/ML related role. Extract the following fields ABOUT THE COMPANY posting the job (not the job listing itself). If a field is not mentioned in the posting, use null.
Return ONLY valid JSON with these exact keys:

{{
  "company_name": "string - The company hiring",
  "company_description": "string - What the company does (1-2 sentences, from the posting)",
  "headquarters": "string - Role/company location (e.g., 'Remote / Worldwide', 'San Francisco, CA')",
  "industry": "string - Primary industry (e.g., SaaS, FinTech, HealthTech, AI, E-commerce)",
  "company_website": "string - Company website URL if mentioned",
  "job_title": "string - The exact job title being hired for"
}}

IMPORTANT: Return ONLY the JSON object, no markdown formatting, no code blocks, no explanation."""


async def extract_job_lead(job_text: str) -> Optional[ExtractedLead]:
    """
    Extract company + role data from a Remote.co job posting.
    Returns an ExtractedLead (funding fields stay null) or None.
    """
    if not job_text or len(job_text) < 50:
        logger.warning("  Job text too short for extraction")
        return None

    try:
        text = await llm_generate(
            JOB_EXTRACTION_PROMPT.format(job_text=job_text[:5000]),
            GenerateContentConfig(
                temperature=0.1,
                max_output_tokens=4096,
            ),
        )
        if not text:
            return None

        data = parse_llm_json(text)
        if data is None:
            logger.error("  Failed to parse job LLM response as JSON")
            return None
        lead = ExtractedLead(**data)
        logger.info(
            f"  ✓ Extracted job lead: {lead.company_name} | hiring {lead.job_title} | {lead.headquarters}"
        )
        return lead

    except Exception as e:
        logger.error(f"  Job extraction failed: {e}")
        return None
