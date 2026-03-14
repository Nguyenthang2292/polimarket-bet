from __future__ import annotations

from datetime import datetime, timezone

from src.enrichment.prompt_builder import MarketPromptBuilder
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


def test_build_search_prompt_returns_messages_and_search_parameters() -> None:
    event = make_event()
    messages, search_parameters = MarketPromptBuilder.build_search_prompt(
        event=event,
        max_search_results=10,
    )

    assert len(messages) == 2
    assert messages[0]["role"] == "system"
    assert "63.00%" in messages[0]["content"]
    assert "mkt-001" in messages[1]["content"]
    assert "soccer" in messages[1]["content"]
    assert event.resolve_time.isoformat() in messages[1]["content"]

    assert search_parameters["mode"] == "on"
    assert search_parameters["sources"] == [{"type": "x"}, {"type": "web"}]
    assert search_parameters["max_search_results"] == 10
    assert search_parameters["return_citations"] is True


def test_build_extraction_prompt_includes_raw_analysis() -> None:
    raw_analysis = "There is strong sentiment for YES because team form is improving."
    messages = MarketPromptBuilder.build_extraction_prompt(raw_analysis)

    assert len(messages) == 2
    assert messages[0]["role"] == "system"
    assert "Return valid JSON only" in messages[0]["content"]
    assert messages[1] == {"role": "user", "content": raw_analysis}
