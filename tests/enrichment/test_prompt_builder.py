from __future__ import annotations

from datetime import datetime, timezone

from src.enrichment.prompt_builder import MarketPromptBuilder
from src.enrichment.pytrends_adapter import TrendContext
from src.enrichment.serp_client import SerpResult
from src.events.schemas import MarketCandidateEvent


def make_event() -> MarketCandidateEvent:
    return MarketCandidateEvent(
        market_id="mkt-001",
        condition_id="cond-001",
        token_yes="0xYES",
        token_no="0xNO",
        sport="soccer",
        spread=0.02,
        liquidity=1000.0,
        volume=500.0,
        resolve_time=datetime(2026, 4, 1, tzinfo=timezone.utc),
        implied_prob_yes=0.63,
    )


def test_build_synthesis_prompt_with_serp_results() -> None:
    event = make_event()
    trend_context = TrendContext(
        keywords=["soccer"],
        summary="Google Trends (last 3 months): soccer - peak 90 at 2026-03-22, current 61",
        is_empty=False,
    )
    serp_results = [
        SerpResult(
            title="Key striker ruled out",
            snippet="Coach confirms injury in pre-match conference.",
            source="ESPN",
            link="https://example.com/news/1",
            published_date="2026-03-30",
        ),
    ]

    prompt = MarketPromptBuilder.build_synthesis_prompt(
        event=event,
        serp_results=serp_results,
        trend_context=trend_context,
        grok_narrative=None,
    )

    assert "Primary source data (SerpAPI snippets)" in prompt
    assert "[1] Key striker ruled out (ESPN, 2026-03-30)" in prompt
    assert "Trend context:" in prompt
    assert "Market implied YES probability: 63.00%" in prompt


def test_build_synthesis_prompt_with_grok_narrative_fallback() -> None:
    event = make_event()
    trend_context = TrendContext(
        keywords=["soccer"],
        summary="No trend data available.",
        is_empty=True,
    )

    prompt = MarketPromptBuilder.build_synthesis_prompt(
        event=event,
        serp_results=[],
        trend_context=trend_context,
        grok_narrative="Fallback narrative from Grok.",
        source_used="grok",
    )

    assert "Primary source data (Grok fallback narrative)" in prompt
    assert "Fallback narrative from Grok." in prompt
    assert "No trend data available." in prompt


def test_build_gemini_search_prompt_mentions_google_grounding() -> None:
    prompt = MarketPromptBuilder.build_gemini_search_prompt(make_event())

    assert "Google Search grounding" in prompt
    assert "Do not output JSON." in prompt


def test_build_synthesis_prompt_with_gemini_grounded_narrative() -> None:
    event = make_event()
    trend_context = TrendContext(
        keywords=["soccer"],
        summary="No trend data available.",
        is_empty=True,
    )

    prompt = MarketPromptBuilder.build_synthesis_prompt(
        event=event,
        serp_results=[],
        trend_context=trend_context,
        grok_narrative="Grounded Gemini narrative.",
        source_used="gemini_search",
    )

    assert "Primary source data (Gemini Search grounded narrative)" in prompt
    assert "Grounded Gemini narrative." in prompt


def test_synthesis_prompt_market_probability_labeled_reference_only() -> None:
    """The market-implied probability must be labelled as 'reference only' so
    Gemini does not treat it as a Bayesian prior and anchor its estimate."""
    event = make_event()
    trend_context = TrendContext(keywords=[], summary="No trend data available.", is_empty=True)
    prompt = MarketPromptBuilder.build_synthesis_prompt(
        event=event,
        serp_results=[],
        trend_context=trend_context,
        grok_narrative=None,
    )
    assert "reference only" in prompt
    assert "Market implied YES probability: 63.00%" in prompt


def test_synthesis_prompt_instructions_warn_against_anchoring() -> None:
    """Instruction #3 must explicitly tell Gemini NOT to default to the
    market price when evidence is weak."""
    event = make_event()
    trend_context = TrendContext(keywords=[], summary="No trend data available.", is_empty=True)
    prompt = MarketPromptBuilder.build_synthesis_prompt(
        event=event,
        serp_results=[],
        trend_context=trend_context,
        grok_narrative=None,
    )
    assert "Do not anchor" in prompt
    assert "market-implied probability" in prompt


def test_build_synthesis_prompt_with_trend_only() -> None:
    event = make_event()
    trend_context = TrendContext(
        keywords=["soccer"],
        summary="Google Trends (last 3 months): soccer - peak 90 at 2026-03-22, current 61",
        is_empty=False,
    )

    prompt = MarketPromptBuilder.build_synthesis_prompt(
        event=event,
        serp_results=[],
        trend_context=trend_context,
        grok_narrative=None,
    )

    assert "No news snippets available. Use only trend context." in prompt
    assert "Google Trends (last 3 months): soccer - peak 90 at 2026-03-22, current 61" in prompt
