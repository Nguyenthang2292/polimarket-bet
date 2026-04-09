from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from src.gui.event_bus import AppEventBus
from src.hedge.models import HedgeMarket
from src.hedge.models import compute_hrs, map_recommendation_label
from src.hedge.research import HedgeResearchError, HedgeResearchOrchestrator, parse_meta_judge_payload


def test_hrs_formula_basic() -> None:
    assert compute_hrs(1.0, 0.0) == pytest.approx(0.60)
    assert compute_hrs(0.0, 1.0) == pytest.approx(0.40)
    assert compute_hrs(0.5, 0.5) == pytest.approx(0.50)


def test_recommendation_mapping_by_hrs_and_worst_case() -> None:
    assert map_recommendation_label(worst_case_net=-0.01, hrs=0.99) == "No Hedge"
    assert map_recommendation_label(worst_case_net=0.10, hrs=0.60) == "Strong Hedge"
    assert map_recommendation_label(worst_case_net=0.10, hrs=0.50) == "Marginal Hedge"
    assert map_recommendation_label(worst_case_net=0.10, hrs=0.10) == "Hedge Exists"


def test_meta_judge_parse_valid_json() -> None:
    payload = """
    {
      "weights": {
        "grok": 0.5,
        "gemini_search": 0.3,
        "serpapi": 0.2
      },
      "uncertainty_score": 0.7,
      "mispricing_symmetry": 0.4,
      "p_gemini_a": 0.56,
      "p_gemini_b": 0.44,
      "confidence": 0.72
    }
    """
    (
        weights,
        uncertainty,
        symmetry,
        source_details,
        gemini_a,
        gemini_b,
        gemini_confidence,
    ) = parse_meta_judge_payload(payload)
    assert weights == {"grok": 0.5, "gemini_search": 0.3, "serpapi": 0.2}
    assert uncertainty == pytest.approx(0.7)
    assert symmetry == pytest.approx(0.4)
    assert gemini_a == pytest.approx(0.56)
    assert gemini_b == pytest.approx(0.44)
    assert gemini_confidence == pytest.approx(0.72)
    assert source_details == {}


def test_meta_judge_parse_valid_json_with_source_details() -> None:
    payload = """
    {
      "weights": {"grok": 0.5, "gemini_search": 0.3, "serpapi": 0.2},
      "source_details": {
        "grok": {"winner": "Yes", "confidence": 0.8},
        "gemini_search": {"winner": "No", "confidence": 0.6},
        "serpapi": {"winner": "", "confidence": 0.3}
      },
      "uncertainty_score": 0.7,
      "mispricing_symmetry": 0.4,
      "p_gemini_a": 0.55,
      "p_gemini_b": 0.45,
      "confidence": 0.67
    }
    """
    weights, uncertainty, symmetry, source_details, gemini_a, gemini_b, gemini_confidence = parse_meta_judge_payload(payload)
    assert weights == {"grok": 0.5, "gemini_search": 0.3, "serpapi": 0.2}
    assert source_details["grok"] == {"winner": "Yes", "confidence": pytest.approx(0.8)}
    assert source_details["gemini_search"]["winner"] == "No"
    assert source_details["serpapi"]["winner"] == ""
    assert uncertainty == pytest.approx(0.7)
    assert symmetry == pytest.approx(0.4)
    assert gemini_a == pytest.approx(0.55)
    assert gemini_b == pytest.approx(0.45)
    assert gemini_confidence == pytest.approx(0.67)


def test_meta_judge_parse_malformed_json_fail_closed() -> None:
    with pytest.raises(HedgeResearchError):
        parse_meta_judge_payload("not-json-at-all")


def test_meta_judge_parse_missing_fields_fail_closed() -> None:
    with pytest.raises(HedgeResearchError):
        parse_meta_judge_payload('{"weights":{"grok":0.5,"gemini_search":0.5}}')


def _market() -> HedgeMarket:
    return HedgeMarket(
        input_link="https://polymarket.com/event/test-market",
        market_id="mkt-test",
        slug="test-market",
        question="Pavel Kotov vs Hamad Medjedovic",
        outcome_labels=("Pavel Kotov", "Hamad Medjedovic"),
        outcome_token_ids={"Pavel Kotov": "tok-a", "Hamad Medjedovic": "tok-b"},
        outcome_prices={"Pavel Kotov": 0.55, "Hamad Medjedovic": 0.45},
        is_live=True,
        closed=False,
    )


@pytest.mark.asyncio
async def test_serpapi_retries_with_fallback_queries() -> None:
    class _Serp:
        def __init__(self) -> None:
            self.queries: list[str] = []

        async def search_news(self, query: str) -> list[SimpleNamespace]:
            self.queries.append(query)
            if len(self.queries) == 1:
                return []
            return [SimpleNamespace(title="Preview", snippet="Edge found")]

    serp = _Serp()
    orchestrator = HedgeResearchOrchestrator(
        bus=AppEventBus(),
        grok_client=None,
        gemini_client=None,
        serp_client=serp,
    )

    text, meta = await orchestrator._run_serpapi(_market())

    assert len(serp.queries) >= 2
    assert "Preview" in text
    assert meta["results_count"] == 1
    assert meta["query_used"] == serp.queries[1]


@pytest.mark.asyncio
async def test_serpapi_zero_results_returns_metadata() -> None:
    class _Serp:
        async def search_news(self, _query: str) -> list[SimpleNamespace]:
            return []

    orchestrator = HedgeResearchOrchestrator(
        bus=AppEventBus(),
        grok_client=None,
        gemini_client=None,
        serp_client=_Serp(),
    )

    text, meta = await orchestrator._run_serpapi(_market())

    assert text == ""
    assert meta["results_count"] == 0
    assert isinstance(meta.get("attempted_queries"), list)
    assert len(meta["attempted_queries"]) >= 1


def test_probability_normalization_and_anchor_clamp_by_hrs() -> None:
    orchestrator = HedgeResearchOrchestrator(
        bus=AppEventBus(),
        grok_client=None,
        gemini_client=None,
        serp_client=None,
    )

    norm_a, norm_b, note = orchestrator._normalize_prob_pair(0.9, 0.9)
    assert norm_a == pytest.approx(0.5)
    assert norm_b == pytest.approx(0.5)
    assert note is not None

    low_hrs_a, low_hrs_b, low_note = orchestrator._anchor_model_probabilities(
        market_prob_a=0.55,
        gemini_prob_a=0.90,
        hrs=0.0,
    )
    assert low_hrs_a == pytest.approx(0.58)
    assert low_hrs_b == pytest.approx(0.42)
    assert low_note is not None

    high_hrs_a, high_hrs_b, high_note = orchestrator._anchor_model_probabilities(
        market_prob_a=0.55,
        gemini_prob_a=0.90,
        hrs=1.0,
    )
    assert high_hrs_a == pytest.approx(0.70)
    assert high_hrs_b == pytest.approx(0.30)
    assert high_note is not None


@pytest.mark.asyncio
async def test_run_sources_raises_gemini_inner_timeout_before_global_timeout() -> None:
    class _Grok:
        async def chat_complete_with_tools(self, **_kwargs: object) -> str:
            await asyncio.sleep(0.01)
            return "grok-ok"

    class _Gemini:
        async def complete_with_search(self, _prompt: str) -> str:
            await asyncio.sleep(5.0)
            return "gemini-ok"

    class _Serp:
        async def search_news(self, _query: str) -> list[SimpleNamespace]:
            await asyncio.sleep(0.01)
            return []

    orchestrator = HedgeResearchOrchestrator(
        bus=AppEventBus(),
        grok_client=_Grok(),
        gemini_client=_Gemini(),
        serp_client=_Serp(),
        source_timeout_seconds=1.3,
    )

    with pytest.raises(
        HedgeResearchError,
        match=r"Research source 'gemini_search' failed: Gemini Search timed out after",
    ):
        await orchestrator._run_sources(_market())


@pytest.mark.asyncio
async def test_run_sources_uses_gemini_fallback_when_search_times_out() -> None:
    class _Grok:
        async def chat_complete_with_tools(self, **_kwargs: object) -> str:
            await asyncio.sleep(0.01)
            return "grok-ok"

    class _Gemini:
        def __init__(self) -> None:
            self.search_calls = 0
            self.complete_calls = 0

        async def complete_with_search(self, _prompt: str) -> str:
            self.search_calls += 1
            await asyncio.sleep(5.0)
            return "gemini-search-ok"

        async def complete(self, _prompt: str) -> str:
            self.complete_calls += 1
            await asyncio.sleep(0.01)
            return "gemini-fallback-ok"

    class _Serp:
        async def search_news(self, _query: str) -> list[SimpleNamespace]:
            await asyncio.sleep(0.01)
            return []

    gemini = _Gemini()
    orchestrator = HedgeResearchOrchestrator(
        bus=AppEventBus(),
        grok_client=_Grok(),
        gemini_client=gemini,
        serp_client=_Serp(),
        source_timeout_seconds=1.3,
    )

    outputs = await orchestrator._run_sources(_market())

    assert outputs["grok"] == "grok-ok"
    assert outputs["gemini_search"] == "gemini-fallback-ok"
    assert gemini.search_calls >= 1
    assert gemini.complete_calls == 1


@pytest.mark.asyncio
async def test_run_sources_uses_gemini_fallback_when_search_errors() -> None:
    class _Grok:
        async def chat_complete_with_tools(self, **_kwargs: object) -> str:
            await asyncio.sleep(0.01)
            return "grok-ok"

    class _Gemini:
        def __init__(self) -> None:
            self.search_calls = 0
            self.complete_calls = 0

        async def complete_with_search(self, _prompt: str) -> str:
            self.search_calls += 1
            raise RuntimeError("search pipeline failed")

        async def complete(self, _prompt: str) -> str:
            self.complete_calls += 1
            return "gemini-fallback-ok"

    class _Serp:
        async def search_news(self, _query: str) -> list[SimpleNamespace]:
            await asyncio.sleep(0.01)
            return []

    gemini = _Gemini()
    orchestrator = HedgeResearchOrchestrator(
        bus=AppEventBus(),
        grok_client=_Grok(),
        gemini_client=gemini,
        serp_client=_Serp(),
        source_timeout_seconds=1.3,
    )

    outputs = await orchestrator._run_sources(_market())

    assert outputs["gemini_search"] == "gemini-fallback-ok"
    assert gemini.search_calls >= 1
    assert gemini.complete_calls == 1
