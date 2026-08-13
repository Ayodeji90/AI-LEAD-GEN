"""
LeadFlow AI — Portfolio Matcher
Matches your portfolio projects to company opportunities.
"""
from typing import Optional

from google.genai.types import GenerateContentConfig

from leadflow.models import PortfolioMatch
from leadflow.extractor import llm_generate, parse_llm_json
from leadflow.utils import logger, get_portfolio_summary


MATCHER_PROMPT = """You are a sales strategist helping a freelance AI engineer match their portfolio to a potential client.

FREELANCER'S PORTFOLIO:
{portfolio}

TARGET COMPANY:
- Name: {company_name}
- Industry: {industry}
- Description: {description}
- AI Opportunity Identified: {opportunity}
- Suggested Solution: {suggested_solution}

Which of the freelancer's projects are most relevant to this company and opportunity?
What specific aspects of their experience should they highlight?

Return ONLY valid JSON:

{{
  "matched_projects": ["list of project names from the portfolio that are relevant"],
  "relevance_explanation": "string - Why these projects are relevant to this specific company",
  "talking_points": ["list of 3-4 specific technical talking points the freelancer should mention in outreach"]
}}

Return ONLY the JSON, no markdown."""


async def match_portfolio(
    company_name: str,
    industry: str = "",
    description: str = "",
    opportunity: str = "",
    suggested_solution: str = "",
) -> Optional[PortfolioMatch]:
    """
    Match portfolio projects to a company's AI opportunity.
    Returns a PortfolioMatch or None.
    """
    portfolio_text = get_portfolio_summary()
    if not portfolio_text or portfolio_text == "No portfolio data available.":
        logger.warning("  No portfolio data available for matching")
        return None

    try:
        text = await llm_generate(
            MATCHER_PROMPT.format(
                portfolio=portfolio_text,
                company_name=company_name,
                industry=industry or "Not specified",
                description=description or "Not specified",
                opportunity=opportunity or "Not specified",
                suggested_solution=suggested_solution or "Not specified",
            ),
            GenerateContentConfig(
                temperature=0.2,
                max_output_tokens=4096,
            ),
        )
        if not text:
            return None

        data = parse_llm_json(text)
        if data is None:
            logger.error(f"  Failed to parse match JSON for {company_name}")
            return None
        match = PortfolioMatch(**data)
        logger.info(
            f"  ✓ Portfolio match for {company_name}: "
            f"{', '.join(match.matched_projects)}"
        )
        return match

    except Exception as e:
        logger.error(f"  Portfolio matching failed for {company_name}: {e}")
        return None
