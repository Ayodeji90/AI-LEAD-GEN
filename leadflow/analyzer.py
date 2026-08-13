"""
LeadFlow AI — AI Opportunity Detection
Analyzes companies to identify specific AI/ML implementation opportunities.
"""
from typing import Optional

from google.genai.types import GenerateContentConfig

from leadflow.models import AIOpportunity
from leadflow.extractor import llm_generate, parse_llm_json
from leadflow.utils import logger


OPPORTUNITY_PROMPT = """You are an AI solutions consultant who specializes in identifying how AI and machine learning can solve real business problems for startups.

COMPANY PROFILE:
- Name: {company_name}
- Industry: {industry}
- Description: {description}
- Headquarters: {headquarters}
- Website: {website}
- Funding: {funding_amount} ({funding_round})
- Use of Funds: {use_of_funds}
- Customers: {customers}

FULL ARTICLE:
{article_text}

Based on this company's business model, product, industry, and growth stage, identify ONE specific, high-value AI/ML opportunity that would help them.

Think about:
1. What manual processes could be automated with AI?
2. Could RAG (Retrieval-Augmented Generation) help their users access information better?
3. Could NLP improve their product (search, summarization, translation)?
4. Could computer vision help (document processing, visual inspection)?
5. Could AI agents automate workflows for their customers?
6. Could predictive analytics improve their operations?

Be SPECIFIC about the opportunity — not generic "add AI to improve things."

Return ONLY valid JSON:

{{
  "opportunity": "string - One specific AI opportunity described in 2-3 sentences",
  "score": number - How relevant/impactful this opportunity is (1-10, where 10 = perfect fit),
  "reasoning": "string - Why this opportunity makes sense for their business",
  "suggested_solution": "string - What the technical solution would look like (1-2 sentences)"
}}

Return ONLY the JSON, no markdown."""


async def detect_opportunity(
    company_name: str,
    industry: str = "",
    description: str = "",
    headquarters: str = "",
    website: str = "",
    funding_amount: str = "",
    funding_round: str = "",
    use_of_funds: str = "",
    customers: str = "",
    article_text: str = "",
) -> Optional[AIOpportunity]:
    """
    Analyze a company and detect the best AI/ML opportunity.
    Returns an AIOpportunity object or None.
    """
    try:
        text = await llm_generate(
            OPPORTUNITY_PROMPT.format(
                company_name=company_name,
                industry=industry or "Not specified",
                description=description or "Not specified",
                headquarters=headquarters or "Not specified",
                website=website or "Not specified",
                funding_amount=funding_amount or "Not specified",
                funding_round=funding_round or "Not specified",
                use_of_funds=use_of_funds or "Not specified",
                customers=customers or "Not specified",
                article_text=article_text[:3000] if article_text else "Not available",
            ),
            GenerateContentConfig(
                temperature=0.3,
                max_output_tokens=4096,
            ),
        )
        if not text:
            return None

        data = parse_llm_json(text)
        if data is None:
            logger.error(f"  Failed to parse opportunity JSON for {company_name}")
            return None
        opportunity = AIOpportunity(**data)
        logger.info(
            f"  ✓ Opportunity for {company_name}: "
            f"score={opportunity.score}/10 — {opportunity.opportunity[:80]}..."
        )
        return opportunity

    except Exception as e:
        logger.error(f"  Opportunity detection failed for {company_name}: {e}")
        return None
