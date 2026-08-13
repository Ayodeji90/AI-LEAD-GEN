"""
LeadFlow AI — Personalized Outreach Generator
Generates highly personalized cold emails using all gathered intelligence.
"""
from typing import Optional

from google.genai.types import GenerateContentConfig

from leadflow.models import OutreachDraft
from leadflow.extractor import llm_generate, parse_llm_json
from leadflow.utils import logger, load_portfolio


OUTREACH_PROMPT = """You are a world-class cold email copywriter for a freelance AI/ML engineer. Your emails are known for being:
- Short (under 150 words)
- Highly personalized (showing you've done research)
- Value-first (leading with what you can do for THEM)
- Conversational (not salesy or formal)
- Specific (mentioning exact opportunities, not vague "AI services")

FREELANCER:
- Name: {freelancer_name}
- Title: {freelancer_title}

TARGET COMPANY:
- Company: {company_name}
- Industry: {industry}
- Description: {description}
- Recently raised: {funding_amount} ({funding_round})
- Headquarters: {headquarters}

ACTIVE HIRING SIGNAL (role they are currently hiring for, if any):
{job_title}

AI OPPORTUNITY IDENTIFIED:
{opportunity}

SUGGESTED SOLUTION:
{suggested_solution}

RELEVANT PORTFOLIO PROJECTS:
{matched_projects}

TALKING POINTS:
{talking_points}

CONTACT:
- Name: {contact_name}
- Title: {contact_title}

OUTREACH STYLE GUIDELINES:
{style_guidelines}

Write a personalized cold email to this contact. The email should:
1. Open with a genuine, specific observation about their company (NOT "Dear Sir/Madam")
2. If an ACTIVE HIRING SIGNAL is provided (job_title is not "None"), open by naturally referencing the role they are hiring for — e.g. "I noticed you're hiring an AI Engineer..." — then pivot to how you can help. Do NOT mention a job posting if job_title is "None".
3. Mention one specific AI opportunity you noticed for their product
4. Briefly reference 1-2 relevant projects you've built (with specifics, not just names)
5. End with a soft call to action (not "schedule a call" — more like "happy to share how this could work")
6. Be under 150 words in the body
7. Have a compelling subject line

Return ONLY valid JSON:

{{
  "subject": "string - Email subject line",
  "body": "string - The full email body text",
  "personalization_notes": "string - Brief notes on what was personalized and why"
}}

Return ONLY the JSON, no markdown."""


async def generate_outreach(
    company_name: str,
    industry: str = "",
    description: str = "",
    funding_amount: str = "",
    funding_round: str = "",
    headquarters: str = "",
    opportunity: str = "",
    suggested_solution: str = "",
    matched_projects: str = "",
    talking_points: str = "",
    contact_name: str = "",
    contact_title: str = "",
    job_title: str = "",
) -> Optional[OutreachDraft]:
    """
    Generate a personalized outreach email draft.
    Returns an OutreachDraft or None.
    """
    portfolio = load_portfolio()
    profile = portfolio.get("profile", {})
    outreach_style = portfolio.get("outreach_style", {})

    style_guidelines = ""
    if outreach_style:
        style_guidelines = f"Tone: {outreach_style.get('tone', 'Professional')}\n"
        style_guidelines += f"Approach: {outreach_style.get('approach', 'Lead with value')}\n"
        avoid = outreach_style.get("avoid", [])
        if avoid:
            style_guidelines += f"Avoid: {', '.join(avoid)}"

    try:
        text = await llm_generate(
            OUTREACH_PROMPT.format(
                freelancer_name=profile.get("name", "Solaja Ayodeji"),
                freelancer_title=profile.get("title", "AI/ML Engineer"),
                company_name=company_name,
                industry=industry or "Not specified",
                description=description or "Not specified",
                funding_amount=funding_amount or "Not specified",
                funding_round=funding_round or "Not specified",
                headquarters=headquarters or "Not specified",
                job_title=job_title or "None",
                opportunity=opportunity or "Not specified",
                suggested_solution=suggested_solution or "Not specified",
                matched_projects=matched_projects or "Not specified",
                talking_points=talking_points or "Not specified",
                contact_name=contact_name or "the team",
                contact_title=contact_title or "",
                style_guidelines=style_guidelines or "Professional but warm",
            ),
            GenerateContentConfig(
                temperature=0.7,  # More creative for email writing
                max_output_tokens=4096,
            ),
        )
        if not text:
            return None

        data = parse_llm_json(text)
        if data is None:
            logger.error(f"  Failed to parse outreach JSON for {company_name}")
            return None
        draft = OutreachDraft(**data)
        logger.info(f"  ✓ Outreach drafted for {company_name}: \"{draft.subject}\"")
        return draft

    except Exception as e:
        logger.error(f"  Outreach generation failed for {company_name}: {e}")
        return None
