"""
LeadFlow AI — Company & Contact Enrichment
Enriches leads with founder/CTO info, LinkedIn, and company data.
Uses Hunter.io API and web search.
"""
from typing import Optional

import httpx

from leadflow.config import settings
from leadflow.utils import logger
from leadflow.extractor import llm_generate, parse_llm_json

from google.genai.types import GenerateContentConfig


# ── Hunter.io Enrichment ──────────────────────────────

async def hunter_domain_search(domain: str) -> dict:
    """
    Use Hunter.io to find contacts and company info for a domain.
    Returns dict with emails and company metadata.
    """
    if not settings.HUNTER_API_KEY:
        logger.debug("  Hunter API key not configured, skipping")
        return {}

    url = "https://api.hunter.io/v2/domain-search"
    params = {
        "domain": domain,
        "api_key": settings.HUNTER_API_KEY,
        "limit": 10,
    }

    async with httpx.AsyncClient() as client:
        try:
            response = await client.get(url, params=params, timeout=15)
            if response.status_code == 200:
                data = response.json().get("data", {})
                logger.info(f"  ✓ Hunter found {len(data.get('emails', []))} contacts for {domain}")
                return data
            else:
                logger.warning(f"  Hunter API returned {response.status_code} for {domain}")
                return {}
        except Exception as e:
            logger.error(f"  Hunter API error: {e}")
            return {}


async def hunter_email_finder(domain: str, first_name: str, last_name: str) -> Optional[str]:
    """Find a specific person's email using Hunter.io."""
    if not settings.HUNTER_API_KEY:
        return None

    url = "https://api.hunter.io/v2/email-finder"
    params = {
        "domain": domain,
        "first_name": first_name,
        "last_name": last_name,
        "api_key": settings.HUNTER_API_KEY,
    }

    async with httpx.AsyncClient() as client:
        try:
            response = await client.get(url, params=params, timeout=15)
            if response.status_code == 200:
                email = response.json().get("data", {}).get("email")
                if email:
                    logger.info(f"  ✓ Found email for {first_name} {last_name}: {email}")
                return email
        except Exception as e:
            logger.error(f"  Hunter email finder error: {e}")
    return None


# ── LLM-Based Enrichment ─────────────────────────────

ENRICHMENT_PROMPT = """You are a business intelligence analyst. Based on the following company information, help me find or infer contact details for outreach.

COMPANY INFO:
- Name: {company_name}
- Description: {company_description}
- Headquarters: {headquarters}
- Industry: {industry}
- Website: {website}
- Founder: {founder_name}
- CTO: {cto_name}
- Article text excerpt: {article_excerpt}

Based on this information, provide your best assessment:

{{
  "company_linkedin_url": "string - LinkedIn company page URL pattern (e.g., https://linkedin.com/company/company-name) or null",
  "founder_linkedin_search": "string - Best LinkedIn search query to find the founder, or null if founder name unknown",
  "cto_linkedin_search": "string - Best LinkedIn search query to find the CTO, or null if CTO name unknown",
  "target_contact": "string - Who would be the best person to contact for AI/ML services (founder, CTO, or other title)",
  "target_contact_title": "string - Their likely title",
  "additional_context": "string - Any additional business intelligence observations"
}}

Return ONLY valid JSON, no markdown."""


async def enrich_with_llm(
    company_name: str,
    company_description: str = "",
    headquarters: str = "",
    industry: str = "",
    website: str = "",
    founder_name: str = "",
    cto_name: str = "",
    article_excerpt: str = "",
) -> dict:
    """Use LLM to infer LinkedIn URLs and identify best contact targets."""
    try:
        text = await llm_generate(
            ENRICHMENT_PROMPT.format(
                company_name=company_name,
                company_description=company_description or "N/A",
                headquarters=headquarters or "N/A",
                industry=industry or "N/A",
                website=website or "N/A",
                founder_name=founder_name or "N/A",
                cto_name=cto_name or "N/A",
                article_excerpt=article_excerpt[:1000] if article_excerpt else "N/A",
            ),
            GenerateContentConfig(
                temperature=0.1,
                max_output_tokens=4096,
            ),
        )
        if not text:
            return {}

        data = parse_llm_json(text)
        if data is None:
            logger.error(f"  Failed to parse enrichment JSON for {company_name}")
            return {}
        logger.info(f"  ✓ LLM enrichment complete for {company_name}")
        return data

    except Exception as e:
        logger.error(f"  LLM enrichment failed for {company_name}: {e}")
        return {}


# ── Main Enrichment Pipeline ──────────────────────────

async def enrich_lead(lead_data: dict) -> dict:
    """
    Run the full enrichment pipeline for a single lead.
    Combines Hunter.io + LLM analysis.

    Args:
        lead_data: Dict with company info from extraction.

    Returns:
        Dict with enriched contact and company data.
    """
    company_name = lead_data.get("company_name", "")
    website = lead_data.get("company_website", "")
    enrichment = {}

    # Step 1: Hunter.io domain search (if website available)
    if website:
        # Extract domain from URL
        domain = website.replace("https://", "").replace("http://", "").split("/")[0]
        hunter_data = await hunter_domain_search(domain)

        if hunter_data:
            enrichment["company_linkedin"] = hunter_data.get("linkedin")
            enrichment["company_twitter"] = hunter_data.get("twitter")

            # Find key contacts from Hunter results
            emails = hunter_data.get("emails", [])
            for email_entry in emails:
                position = (email_entry.get("position") or "").lower()
                if any(t in position for t in ["cto", "chief technology", "head of engineering", "vp engineering"]):
                    enrichment["cto_email"] = email_entry.get("value")
                    enrichment["cto_name"] = enrichment.get("cto_name") or (
                        f"{email_entry.get('first_name', '')} {email_entry.get('last_name', '')}".strip()
                    )
                elif any(t in position for t in ["ceo", "founder", "co-founder", "chief executive"]):
                    enrichment["founder_email"] = email_entry.get("value")
                    enrichment["founder_name"] = enrichment.get("founder_name") or (
                        f"{email_entry.get('first_name', '')} {email_entry.get('last_name', '')}".strip()
                    )

            # If we have a founder name but need their email
            founder = lead_data.get("founder_name", "")
            if founder and not enrichment.get("founder_email"):
                parts = founder.split()
                if len(parts) >= 2:
                    email = await hunter_email_finder(domain, parts[0], parts[-1])
                    if email:
                        enrichment["founder_email"] = email

    # Step 2: LLM-based enrichment for LinkedIn and context
    llm_data = await enrich_with_llm(
        company_name=company_name,
        company_description=lead_data.get("company_description", ""),
        headquarters=lead_data.get("headquarters", ""),
        industry=lead_data.get("industry", ""),
        website=website,
        founder_name=lead_data.get("founder_name", "") or enrichment.get("founder_name", ""),
        cto_name=lead_data.get("cto_name", "") or enrichment.get("cto_name", ""),
        article_excerpt=lead_data.get("article_excerpt", ""),
    )

    if llm_data:
        enrichment["company_linkedin"] = enrichment.get("company_linkedin") or llm_data.get("company_linkedin_url")
        enrichment["target_contact_name"] = llm_data.get("target_contact")
        enrichment["target_contact_title"] = llm_data.get("target_contact_title")

    return enrichment
