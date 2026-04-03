from __future__ import annotations

import asyncio
import threading
import traceback
from datetime import datetime, timezone
from typing import Any, Callable

import dearpygui.dearpygui as dpg

from src.gui.event_bus import AppEventBus
from src.gui.panels.base import BasePanel


class PipelinePanel(BasePanel):
    def __init__(self, bus: AppEventBus) -> None:
        super().__init__(bus, tag="panel_pipeline")

    def build(self, visible: bool = True) -> None:
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("PIPELINE TEST PANEL", color=(123, 237, 159))
            dpg.add_separator()
            dpg.add_spacer(height=8)

            dpg.add_button(label="Run Ingestion", callback=self._run_ingestion, width=220)
            dpg.add_spacer(height=4)
            dpg.add_button(label="Run Enrichment (uses Grok API)", callback=self._run_enrichment, width=220)
            dpg.add_spacer(height=4)

            dpg.add_text("Scoring inputs:", color=(150, 150, 150))
            dpg.add_input_text(label="market_id", tag="score_market_id", default_value="test-market-001", width=240)
            dpg.add_input_float(label="implied_prob_market", tag="score_ipm", default_value=0.55, width=240)
            dpg.add_input_float(label="implied_prob_grok", tag="score_ipg", default_value=0.65, width=240)
            dpg.add_input_float(label="agreement_ratio", tag="score_ar", default_value=0.75, width=240)
            dpg.add_input_float(label="source_quality", tag="score_sq", default_value=0.8, width=240)
            dpg.add_input_float(label="signal_stability", tag="score_ss", default_value=0.75, width=240)
            dpg.add_input_float(label="liquidity", tag="score_liq", default_value=50000.0, width=240)
            dpg.add_button(label="Run Scoring", callback=self._run_scoring, width=220)
            dpg.add_spacer(height=4)

            dpg.add_text("Risk Gate inputs:", color=(150, 150, 150))
            dpg.add_input_int(label="open_positions", tag="rg_positions", default_value=0, width=240)
            dpg.add_input_float(label="daily_loss_pct", tag="rg_loss", default_value=0.0, width=240)
            dpg.add_input_float(label="spread", tag="rg_spread", default_value=0.01, width=240)
            dpg.add_input_float(label="liquidity", tag="rg_liq", default_value=50000.0, width=240)
            dpg.add_button(label="Run Risk Gate", callback=self._run_risk_gate, width=220)
            dpg.add_spacer(height=4)
            dpg.add_button(label="Run Full Pipeline (dry run)", callback=self._run_full_pipeline, width=220)
            dpg.add_spacer(height=8)

            dpg.add_text("Output:", color=(150, 150, 150))
            dpg.add_input_text(
                tag="pipeline_output",
                multiline=True,
                readonly=True,
                width=-1,
                height=220,
            )
            dpg.add_button(label="Clear", callback=lambda *_: dpg.set_value("pipeline_output", ""))

        self._bus.subscribe("LOG_LINE", self._on_log_line)

    def _append_output(self, line: str) -> None:
        ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
        current = dpg.get_value("pipeline_output") or ""
        dpg.set_value("pipeline_output", current + f"[{ts}] {line}\n")

    def _on_log_line(self, payload: dict[str, Any]) -> None:
        message = payload.get("message")
        if message:
            self._append_output(str(message))

    def _run_in_thread(self, fn: Callable[[], None]) -> None:
        threading.Thread(target=fn, daemon=True).start()

    def _run_ingestion(self, *_args) -> None:
        def task() -> None:
            try:
                from src.ingestion.worker import run_ingestion_cycle

                class MockPublisher:
                    def __init__(self) -> None:
                        self.results: list[Any] = []

                    def publish(self, event: Any) -> None:
                        self.results.append(event)

                mock_pub = MockPublisher()
                count = asyncio.run(run_ingestion_cycle(publisher=mock_pub))
                self._bus.publish(
                    "LOG_LINE",
                    {"level": "info", "message": f"ingestion complete: {count} markets published"},
                )
                for result in mock_pub.results[:5]:
                    market_id = getattr(result, "market_id", str(result))
                    self._bus.publish(
                        "LOG_LINE",
                        {"level": "info", "message": f"  market: {market_id}"},
                    )
            except Exception:
                self._bus.publish("LOG_LINE", {"level": "error", "message": traceback.format_exc()})

        self._run_in_thread(task)

    def _run_enrichment(self, *_args) -> None:
        def task() -> None:
            try:
                from src.config import settings
                from src.enrichment.data_gatherer import DataGatherer
                from src.enrichment.enrichment_service import EnrichmentService
                from src.enrichment.gemini_text_client import GeminiTextClient
                from src.enrichment.grok_client import GrokClient
                from src.enrichment.pytrends_adapter import PyTrendsAdapter
                from src.enrichment.serp_client import SerpApiClient
                from src.enrichment.signal_extractor import SignalExtractor
                from src.events.schemas import MarketCandidateEvent

                class MockPublisher:
                    def publish(self, event: Any) -> None:
                        pass

                event = MarketCandidateEvent(
                    market_id="test-market-001",
                    condition_id="test-condition-001",
                    token_yes="token-yes",
                    token_no="token-no",
                    sport="soccer",
                    spread=0.01,
                    liquidity=50000.0,
                    volume=100000.0,
                    resolve_time=datetime(2026, 12, 31, tzinfo=timezone.utc),
                    implied_prob_yes=0.55,
                )
                grok_client = GrokClient(
                    api_key=settings.grok_api_key,
                    base_url=settings.grok_base_url,
                    timeout=settings.grok_timeout,
                    max_retries=settings.grok_max_retries,
                )
                if not settings.gemini_text_api_key:
                    raise ValueError("GEMINI_TEXT_API_KEY is required for enrichment extraction")
                gemini_client = GeminiTextClient(
                    api_key=settings.gemini_text_api_key,
                    model=settings.gemini_text_model,
                )
                serp_client = SerpApiClient(
                    api_key=settings.serpapi_api_key,
                    max_results=settings.serpapi_max_results,
                    timeout=settings.serpapi_timeout,
                )
                pytrends_adapter = PyTrendsAdapter(
                    alpha_api_key=settings.google_trends_alpha_api_key,
                    alpha_bearer_token=settings.google_trends_alpha_bearer_token,
                )
                data_gatherer = DataGatherer(
                    serp_client=serp_client,
                    grok_client=grok_client,
                    pytrends_adapter=pytrends_adapter,
                    gemini_client=gemini_client,
                    grok_search_max_results=settings.grok_search_max_results,
                    serp_min_results_for_primary=settings.serpapi_min_results_for_primary,
                    serp_min_relevance_for_primary=settings.serpapi_min_relevance_for_primary,
                )
                service = EnrichmentService(
                    data_gatherer=data_gatherer,
                    extractor=SignalExtractor(gemini_client=gemini_client),
                    publisher=MockPublisher(),
                )
                result = asyncio.run(service.process(event))
                self._bus.publish("LOG_LINE", {"level": "info", "message":
                    f"enrichment: status={result.enrichment_status} "
                    f"agreement={result.agreement_ratio} "
                    f"confidence={result.confidence_score}"})
            except Exception:
                self._bus.publish("LOG_LINE", {"level": "error", "message": traceback.format_exc()})

        self._run_in_thread(task)

    def _run_scoring(self, *_args) -> None:
        # Capture all DPG values on main thread before dispatching background thread (DPG is not thread-safe)
        market_id = dpg.get_value("score_market_id")
        ipm = dpg.get_value("score_ipm")
        ipg = dpg.get_value("score_ipg")
        ar = dpg.get_value("score_ar")
        sq = dpg.get_value("score_sq")
        ss = dpg.get_value("score_ss")
        liq = dpg.get_value("score_liq")

        def task() -> None:
            try:
                from src.scoring.engine import ScoringEngine

                result = ScoringEngine().compute(
                    market_id=market_id,
                    implied_prob_market=ipm,
                    implied_prob_grok=ipg,
                    agreement_ratio=ar,
                    source_quality=sq,
                    signal_stability=ss,
                    liquidity=liq,
                )
                self._bus.publish(
                    "LOG_LINE",
                    {
                        "level": "info",
                        "message": (
                            f"scoring: edge={result.edge_score:.4f} "
                            f"confidence={result.final_confidence:.4f} "
                            f"passes_gate={result.passes_gate} side={result.side}"
                        ),
                    },
                )
            except Exception:
                self._bus.publish("LOG_LINE", {"level": "error", "message": traceback.format_exc()})

        self._run_in_thread(task)

    def _run_risk_gate(self, *_args) -> None:
        # Capture all DPG values on main thread before dispatching background thread (DPG is not thread-safe)
        open_positions = dpg.get_value("rg_positions")
        daily_loss = dpg.get_value("rg_loss")
        spread = dpg.get_value("rg_spread")
        liquidity = dpg.get_value("rg_liq")

        def task() -> None:
            try:
                from src.config import settings
                from src.db.models import RiskProfileConfig
                from src.risk.gate import RiskGate

                profile = RiskProfileConfig(
                    name=str(settings.risk_profile),
                    max_loss_day_pct=5.0,
                    max_stake_trade_pct=2.0,
                    max_open_positions=5,
                    kelly_fraction=0.25,
                    kelly_cap_pct=3.0,
                )
                result = RiskGate().evaluate(
                    profile=profile,
                    current_open_positions=open_positions,
                    daily_loss_pct=daily_loss,
                    spread=spread,
                    liquidity=liquidity,
                )
                if result.approved:
                    status = "APPROVED"
                    level = "info"
                else:
                    status = f"REJECTED: {result.rejection_reason}"
                    level = "warning"
                self._bus.publish("LOG_LINE", {"level": level, "message": f"risk gate: {status}"})
            except Exception:
                self._bus.publish("LOG_LINE", {"level": "error", "message": traceback.format_exc()})

        self._run_in_thread(task)

    def _run_full_pipeline(self, *_args) -> None:
        # Capture scoring inputs on main thread
        market_id = dpg.get_value("score_market_id")
        ipm = dpg.get_value("score_ipm")
        spread = dpg.get_value("rg_spread")
        liquidity = dpg.get_value("score_liq")

        def task() -> None:
            try:
                from src.config import settings
                from src.db.models import RiskProfileConfig
                from src.risk.gate import RiskGate
                from src.scoring.engine import ScoringEngine

                original_dry_run = settings.dry_run
                settings.dry_run = True
                try:
                    self._bus.publish("LOG_LINE", {"level": "info", "message": "--- Full Pipeline (dry run) ---"})

                    score = ScoringEngine().compute(
                        market_id=market_id,
                        implied_prob_market=ipm,
                        implied_prob_grok=dpg.get_value("score_ipg") if False else 0.65,  # use stored value
                        agreement_ratio=0.75,
                        source_quality=0.8,
                        signal_stability=0.75,
                        liquidity=liquidity,
                    )
                    self._bus.publish("LOG_LINE", {"level": "info", "message":
                        f"[1/3] scoring: edge={score.edge_score:.4f} passes_gate={score.passes_gate}"})

                    profile = RiskProfileConfig(
                        name=str(settings.risk_profile),
                        max_loss_day_pct=5.0,
                        max_stake_trade_pct=2.0,
                        max_open_positions=5,
                        kelly_fraction=0.25,
                        kelly_cap_pct=3.0,
                    )
                    gate = RiskGate().evaluate(
                        profile=profile,
                        current_open_positions=0,
                        daily_loss_pct=0.0,
                        spread=spread,
                        liquidity=liquidity,
                    )
                    self._bus.publish("LOG_LINE", {"level": "info" if gate.approved else "warning", "message":
                        f"[2/3] risk gate: {'APPROVED' if gate.approved else 'REJECTED: ' + gate.rejection_reason}"})

                    if score.passes_gate and gate.approved:
                        self._bus.publish("LOG_LINE", {"level": "info", "message":
                            f"[3/3] decision: ENTER {score.side} (dry_run=True — no real order)"})
                    else:
                        self._bus.publish("LOG_LINE", {"level": "info", "message":
                            "[3/3] decision: SKIP"})
                finally:
                    settings.dry_run = original_dry_run
            except Exception:
                self._bus.publish("LOG_LINE", {"level": "error", "message": traceback.format_exc()})

        self._run_in_thread(task)
