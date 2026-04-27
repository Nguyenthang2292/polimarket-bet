from __future__ import annotations

import asyncio
import logging
from collections import deque
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from src.ingestion.gamma_client import PolymarketGammaClient
from src.wallet_copy.repository import WalletCopyRepository

from .agents import ArbitrageAgent, CopycatAgent, NewsAgent, ReaderAgent, SniperAgent, WhaleAgent
from .alert_throttler import Alert, AlertSeverity, AlertThrottler, EVENT_SEVERITY
from .base_agent import BaseAgent
from .capital_tracker import CapitalTracker
from .coverage_tracker import CoverageTracker
from .ensemble_voter import EnsembleVoter
from .execution_gateway import ExecutionGateway
from .event_bus import EventBus
from .focus_aware_provider import FocusAwareProvider
from .gemini_client import GeminiAgentClient
from .health_monitor import HealthMonitor
from .models import AgentRuntimeConfig, MultiAgentConfig, SignalEvent
from .overlap_coordinator import OverlapCoordinator
from .providers.arbitrage_signal_provider import ArbitrageSignalProvider
from .providers.copycat_signal_provider import CopycatSignalProvider
from .providers.news_market_provider import NewsMarketProvider
from .providers.sniper_signal_provider import SniperSignalProvider
from .providers.whale_data_provider import WhaleDataProvider
from .shared_market_pool import SharedMarketPool
from .signal_history_repo import SignalHistoryRepository
from .signal_store import SignalStore

AgentFactory = Callable[[str, AgentRuntimeConfig], BaseAgent]


class _PassiveAgent(BaseAgent):
    async def evaluate(self):  # type: ignore[override]
        return None


class AgentOrchestrator:
    POSITION_RECONCILE_INTERVAL_SECONDS = 30.0
    POSITION_MISSING_POLLS_THRESHOLD = 3
    POSITION_MIN_OPEN_SECONDS = 120.0

    def __init__(
        self,
        config: MultiAgentConfig,
        *,
        agent_factory: AgentFactory | None = None,
        signal_repo: SignalHistoryRepository | None = None,
        gemini_client: GeminiAgentClient | None = None,
        telegram_notifier: object | None = None,
        stop_event: asyncio.Event | None = None,
        execution_gateway: ExecutionGateway | None = None,
        open_positions_provider: object | None = None,
    ) -> None:
        self._config = config
        self._logger = logging.getLogger("multi_agent.orchestrator")
        self._stop_event = stop_event or asyncio.Event()
        self._event_bus = EventBus()
        self._gemini_client = gemini_client
        self._telegram_notifier = telegram_notifier
        self._recent_signals: deque[dict[str, Any]] = deque(maxlen=500)
        self._recent_consensus: deque[dict[str, Any]] = deque(maxlen=200)
        self._alert_throttler: AlertThrottler | None = (
            AlertThrottler(telegram_notifier) if telegram_notifier is not None else None
        )
        self._alert_flusher_task: asyncio.Task[None] | None = None
        self._agent_factory = agent_factory or self._default_agent_factory
        self._tasks: list[asyncio.Task[None]] = []
        self._agent_tasks: dict[str, asyncio.Task[None]] = {}
        self._paused_agents: set[str] = set()
        self._open_positions_provider = open_positions_provider
        self._position_missing_polls: dict[str, int] = {}
        self._focus_context_provider: object = None  # stored at start() for resume
        self._setup_providers()
        self._setup_agents()
        self._setup_voter(signal_repo=signal_repo, execution_gateway=execution_gateway)
        self._setup_overlap()
        self._setup_hooks()

    def _setup_providers(self) -> None:
        gamma_timeout = max(float(self._config.overlap.shared_pool.timeout_seconds), 1.0)
        self._gamma_client = PolymarketGammaClient(timeout=gamma_timeout)
        self._wcopy_repo = WalletCopyRepository()
        self._shared_market_pool = SharedMarketPool(
            gamma_client=self._gamma_client,
            config=self._config.overlap.shared_pool,
        )
        self._news_market_provider = NewsMarketProvider(gamma_client=self._gamma_client)
        self._copycat_provider = CopycatSignalProvider(event_bus=self._event_bus)
        self._arbitrage_provider = ArbitrageSignalProvider(gamma_client=self._gamma_client)
        self._whale_provider = WhaleDataProvider(
            repository=self._wcopy_repo,
            gamma_client=self._gamma_client,
        )
        self._sniper_provider = SniperSignalProvider(gamma_client=self._gamma_client)
        self._coverage_tracker = CoverageTracker(retention_seconds=7_200)

    def _setup_agents(self) -> None:
        total_capital = max(0.0, float(getattr(self._config, "total_capital", 0.0)))
        if total_capital > 0.0:
            budgets: dict[str, float] = {name: total_capital for name in self._config.agents}
            budgets["ensemble"] = total_capital
        else:
            budgets = {name: cfg.budget_limit for name, cfg in self._config.agents.items()}
            budgets["ensemble"] = self._config.ensemble.ensemble_budget
        self._capital_tracker = CapitalTracker(budgets)
        self._agents = self._build_agents()
        self._health_monitor = HealthMonitor(self._agents)

    def _setup_voter(
        self,
        *,
        signal_repo: SignalHistoryRepository | None,
        execution_gateway: ExecutionGateway | None,
    ) -> None:
        signal_store = SignalStore(
            strategy=self._config.ensemble.signal_window_strategy,
            decay_factor=self._config.ensemble.rolling_decay_factor,
        )
        self._signal_repo = signal_repo or SignalHistoryRepository(
            table_name=self._config.dynamodb.table_name,
            region=self._config.dynamodb.region,
            signal_ttl_days=self._config.dynamodb.signal_ttl_days,
        )
        self._ensemble = EnsembleVoter(
            event_bus=self._event_bus,
            capital_tracker=self._capital_tracker,
            health_monitor=self._health_monitor,
            signal_store=signal_store,
            signal_repo=self._signal_repo,
            config=self._config.ensemble,
            coverage_tracker=self._coverage_tracker,
            overlap_config=self._config.overlap,
            execution_gateway=execution_gateway,
            decision_listener=self._record_consensus,
            alert_callback=self._submit_alert_event,
        )
        self._event_bus.subscribe("agent_signal", self._record_signal_event)

    def _setup_overlap(self) -> None:
        provider_by_agent = {
            "news_reader": self._news_market_provider,
            "arbitrage": self._arbitrage_provider,
            "whale_hunter": self._whale_provider,
            "sniper": self._sniper_provider,
            "copycat": self._copycat_provider,
        }
        providers = [
            provider
            for agent_name, provider in provider_by_agent.items()
            if self._config.agents.get(agent_name) is not None
            and self._config.agents[agent_name].enabled
            and isinstance(provider, FocusAwareProvider)
        ]
        self._overlap_coordinator: OverlapCoordinator | None = None
        if self._config.overlap.enabled:
            self._overlap_coordinator = OverlapCoordinator(
                providers=providers,
                focus_size=self._config.overlap.focus_size,
                dynamic_focus_enabled=self._config.overlap.dynamic_focus_enabled,
                focus_score_threshold=self._config.overlap.focus_score_threshold,
                max_focus_size=self._config.overlap.max_focus_size,
                min_focus_size=self._config.overlap.min_focus_size,
                provider_timeout_seconds=self._config.overlap.provider_timeout_seconds,
                min_candidate_sources=self._config.overlap.min_candidate_sources,
                source_weights=self._config.overlap.source_weights,
                domain_pools=self._config.overlap.domain_pools,
                shared_market_pool=self._shared_market_pool if self._config.overlap.shared_pool.enabled else None,
            )

    def _setup_hooks(self) -> None:
        if self._gemini_client is not None and hasattr(self._gemini_client, "set_event_hook"):
            try:
                self._gemini_client.set_event_hook(self._on_gemini_event)
            except Exception:
                self._logger.debug("gemini_event_hook_bind_failed", exc_info=True)

    def _default_agent_factory(self, name: str, cfg: AgentRuntimeConfig) -> BaseAgent:
        if name == "news_reader":
            return NewsAgent(
                interval=cfg.interval_seconds,
                config=cfg,
                gemini_client=self._gemini_client,
                market_provider=self._news_market_provider,
                name=name,
            )
        if name == "reader":
            return ReaderAgent(
                interval=cfg.interval_seconds,
                config=cfg,
                gemini_client=self._gemini_client,
                context_provider=None,
                name=name,
            )
        if name == "whale_hunter":
            return WhaleAgent(
                interval=cfg.interval_seconds,
                config=cfg,
                gemini_client=self._gemini_client,
                whale_data_provider=self._whale_provider,
                name=name,
            )
        if name == "sniper":
            return SniperAgent(
                interval=cfg.interval_seconds,
                config=cfg,
                gemini_client=self._gemini_client,
                signal_engine=None,
                raw_signal_provider=self._sniper_provider,
                name=name,
            )
        if name == "arbitrage":
            return ArbitrageAgent(
                interval=cfg.interval_seconds,
                config=cfg,
                gemini_client=self._gemini_client,
                raw_signal_provider=self._arbitrage_provider,
                name=name,
            )
        if name == "copycat":
            return CopycatAgent(
                interval=cfg.interval_seconds,
                config=cfg,
                gemini_client=self._gemini_client,
                raw_signal_provider=self._copycat_provider,
                name=name,
            )
        return _PassiveAgent(name=name, interval=cfg.interval_seconds, config=cfg)

    def _build_agents(self) -> list[BaseAgent]:
        agents: list[BaseAgent] = []
        for name, agent_cfg in self._config.agents.items():
            if not agent_cfg.enabled:
                continue
            agent = self._agent_factory(name, agent_cfg)
            if hasattr(agent, "set_status_change_hook"):
                try:
                    agent.set_status_change_hook(self._on_agent_status_changed)
                except Exception:
                    self._logger.debug("bind_status_hook_failed agent=%s", name, exc_info=True)
            agents.append(agent)
        return agents

    def _create_agent_task(self, agent: BaseAgent) -> asyncio.Task[None]:
        return asyncio.create_task(
            agent.run_loop(
                self._event_bus,
                stop_event=self._stop_event,
                focus_context_provider=self._build_focus_context,
                coverage_tracker=self._coverage_tracker if self._overlap_coordinator else None,
                fallback_allow_uncoordinated=self._config.overlap.fallback_allow_uncoordinated,
            ),
            name=f"multi_agent.{agent.name}",
        )

    def get_agent(self, name: str) -> BaseAgent | None:
        target = str(name or "").strip().lower()
        if not target:
            return None
        for agent in self._agents:
            if agent.name.lower() == target:
                return agent
        return None

    async def start(self) -> None:
        if self._tasks:
            return
        self._stop_event.clear()
        self._logger.info("starting orchestrator with %s agents", len(self._agents))
        if self._alert_throttler is not None:
            self._alert_flusher_task = asyncio.create_task(
                self._alert_throttler.run_flusher(self._stop_event),
                name="multi_agent.alert_flusher",
            )
            self._tasks.append(self._alert_flusher_task)
        if self._overlap_coordinator is not None:
            await self._overlap_coordinator.refresh()
            self._tasks.append(
                asyncio.create_task(
                    self._run_overlap_refresh_loop(),
                    name="multi_agent.overlap_refresh",
                )
            )
        if self._open_positions_provider is not None:
            self._tasks.append(
                asyncio.create_task(
                    self._run_open_positions_reconcile_loop(),
                    name="multi_agent.position_reconcile",
                )
            )
        for agent in self._agents:
            task = self._create_agent_task(agent)
            self._tasks.append(task)
            self._agent_tasks[agent.name] = task

    async def stop(self) -> None:
        if not self._tasks:
            return
        self._stop_event.set()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        self._agent_tasks.clear()
        self._position_missing_polls.clear()
        self._alert_flusher_task = None
        self._logger.info("orchestrator stopped")

    def pause_agent(self, name: str) -> bool:
        """Cancel a running agent task. Returns True if the agent was found and running."""
        target = str(name or "").strip().lower()
        agent = self.get_agent(target)
        if agent is None:
            return False
        task = self._agent_tasks.pop(target, None)
        if task is not None and not task.done():
            task.cancel()
        self._paused_agents.add(target)
        self._logger.info("agent_paused name=%s", target)
        return True

    def resume_agent(self, name: str) -> bool:
        """Restart a paused agent task. Returns True if the agent was found."""
        target = str(name or "").strip().lower()
        agent = self.get_agent(target)
        if agent is None:
            return False
        self._paused_agents.discard(target)
        existing = self._agent_tasks.get(target)
        if existing is not None and not existing.done():
            return True
        task = self._create_agent_task(agent)
        self._agent_tasks[target] = task
        self._tasks.append(task)
        self._logger.info("agent_resumed name=%s", target)
        return True

    def get_paused_agents(self) -> frozenset[str]:
        return frozenset(self._paused_agents)

    def is_stopped(self) -> bool:
        return self._stop_event.is_set()

    def pause_all(self) -> int:
        """Pause all running agents. Returns count paused."""
        count = 0
        for agent in self._agents:
            if self.pause_agent(agent.name):
                count += 1
        return count

    def resume_all(self) -> int:
        """Resume all paused agents. Returns count resumed."""
        count = 0
        for agent in self._agents:
            if agent.name.lower() in self._paused_agents:
                if self.resume_agent(agent.name):
                    count += 1
        return count

    def reset_capital(self, name: str | None = None) -> None:
        """Reset deployed capital for one agent or all (name=None)."""
        if name is None or str(name).strip().lower() == "all":
            self._capital_tracker.reset()
            self._logger.info("capital_reset_all")
        else:
            self._capital_tracker.reset(str(name).strip().lower())
            self._logger.info("capital_reset name=%s", name)

    def apply_live_config(self, agent_name: str, param: str, value: object) -> None:
        target = str(agent_name or "").strip().lower()
        key = str(param or "").strip()
        if target not in self._config.agents:
            raise ValueError(f"Unknown agent: {target}")
        cfg = self._config.agents[target]
        if key == "budget_limit":
            cfg.budget_limit = float(value)
            budgets = getattr(self._capital_tracker, "_budgets", {})
            if isinstance(budgets, dict):
                budgets[target] = float(value)
            return
        if key == "gemini_filter":
            cfg.gemini_filter = bool(value)
            return
        if key == "signal_ttl_seconds":
            cfg.signal_ttl_seconds = max(int(value), 1)
            return
        if key == "enable_search":
            cfg.enable_search = bool(value)
            return
        raise ValueError(f"Unsupported live config param: {key}")

    async def force_evaluate(self, name: str, *, timeout_sec: float = 30.0) -> str | None:
        """Force an agent to evaluate immediately and publish the signal.

        Returns a summary string on success, None if no signal was produced.
        Raises TimeoutError if the agent takes longer than timeout_sec.
        """
        target = str(name or "").strip().lower()
        self._logger.info("force_evaluate_start agent=%s timeout_sec=%.1f", target, timeout_sec)
        agent = self.get_agent(target)
        if agent is None:
            self._logger.info("force_evaluate_done agent=%s result=error reason=not_found", target)
            raise ValueError(f"Agent not found: {name!r}")

        try:
            signal = await asyncio.wait_for(agent.evaluate(), timeout=timeout_sec)
        except Exception:
            self._logger.info("force_evaluate_done agent=%s result=error", target)
            raise
        if signal is None:
            self._logger.info("force_evaluate_done agent=%s result=none", target)
            return None

        await self._event_bus.publish(
            SignalEvent(agent_name=agent.name, signal=signal)
        )
        self._logger.info(
            "force_evaluate_done agent=%s result=signal market=%s direction=%s confidence=%.4f size=%.4f",
            target,
            signal.market_id,
            signal.direction.value,
            signal.confidence,
            signal.size,
        )
        return (
            f"market={signal.market_id} direction={signal.direction.value} "
            f"confidence={signal.confidence:.2f} size={signal.size:.4f}"
        )

    def get_recent_signals(self, *, name: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        target = str(name or "").strip().lower()
        out: list[dict[str, Any]] = []
        for item in reversed(self._recent_signals):
            if target and item.get("agent_name") != target:
                continue
            out.append(dict(item))
            if len(out) >= max(int(limit), 1):
                break
        return out

    def get_recent_consensus(self, *, limit: int = 20) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for item in reversed(self._recent_consensus):
            out.append(dict(item))
            if len(out) >= max(int(limit), 1):
                break
        return out

    def get_performance(self, *, window: str = "24h") -> dict[str, dict[str, float]]:
        now = datetime.now(timezone.utc)
        window_lut = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}
        horizon = window_lut.get(str(window).strip().lower(), timedelta(hours=24))
        cutoff = now - horizon

        perf: dict[str, dict[str, float]] = {}
        for name in self._config.agents:
            perf[name] = {
                "signals": 0.0,
                "avg_confidence": 0.0,
                "avg_size": 0.0,
            }
        for item in self._recent_signals:
            ts = item.get("timestamp")
            if not isinstance(ts, datetime) or ts < cutoff:
                continue
            agent_name = str(item.get("agent_name") or "")
            if agent_name not in perf:
                continue
            perf[agent_name]["signals"] += 1.0
            perf[agent_name]["avg_confidence"] += float(item.get("confidence") or 0.0)
            perf[agent_name]["avg_size"] += float(item.get("size") or 0.0)

        for stats in perf.values():
            count = stats["signals"]
            if count <= 0:
                continue
            stats["avg_confidence"] /= count
            stats["avg_size"] /= count
        return perf

    def get_agent_config(self, name: str) -> AgentRuntimeConfig | None:
        """Return the static runtime config for an agent by name."""
        return self._config.agents.get(str(name or "").strip().lower())

    def get_status(self) -> dict[str, object]:
        capital = {
            name: asdict(status) for name, status in self._capital_tracker.get_status().items()
        }
        return {
            "agents": self._health_monitor.get_health_report(),
            "capital": capital,
            "active_consensuses": sorted(self._ensemble.active_markets),
            "recent_consensus": self.get_recent_consensus(limit=5),
        }

    @property
    def event_bus(self) -> EventBus:
        return self._event_bus

    async def _record_signal_event(self, event: SignalEvent) -> None:
        signal = event.signal
        self._recent_signals.append(
            {
                "agent_name": str(event.agent_name).strip().lower(),
                "market_id": signal.market_id,
                "direction": signal.direction.value,
                "confidence": float(signal.confidence),
                "size": float(signal.size),
                "timestamp": signal.timestamp,
            }
        )

    async def _record_consensus(self, decision: object) -> None:
        market_id = str(getattr(decision, "market_id", "")).strip()
        direction_obj = getattr(decision, "direction", "")
        direction = getattr(direction_obj, "value", str(direction_obj))
        contributing_agents = list(getattr(decision, "contributing_agents", []) or [])
        timestamp = getattr(decision, "timestamp", datetime.now(timezone.utc))
        if not isinstance(timestamp, datetime):
            timestamp = datetime.now(timezone.utc)
        self._recent_consensus.append(
            {
                "market_id": market_id,
                "direction": str(direction),
                "avg_confidence": float(getattr(decision, "avg_confidence", 0.0)),
                "ensemble_size": float(getattr(decision, "ensemble_size", 0.0)),
                "contributing_agents": [str(name) for name in contributing_agents],
                "timestamp": timestamp,
            }
        )

    def _status_alert_event_type(self, status: str) -> str:
        normalized = str(status).upper().strip()
        if normalized == "FAILED":
            return "agent_failed"
        if normalized == "DEGRADED":
            return "agent_degraded"
        return "agent_recovered"

    def _status_title(self, status: str) -> str:
        normalized = str(status).upper().strip()
        if normalized == "FAILED":
            return "Agent failed"
        if normalized == "DEGRADED":
            return "Agent degraded"
        return "Agent recovered"

    def _on_agent_status_changed(self, agent_name: str, old_status: object, new_status: object) -> None:
        if old_status == new_status:
            return
        event_type = self._status_alert_event_type(str(new_status))
        title = self._status_title(str(new_status))
        detail = f"agent={agent_name} old={old_status} new={new_status}"
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(
                self._submit_alert_event(event_type, title, detail),
                name=f"multi_agent.alert.{agent_name}",
            )
        except RuntimeError:
            return

    async def _on_gemini_event(self, event_type: str, detail: str) -> None:
        await self._submit_alert_event(event_type, "Gemini runtime", detail)

    async def _submit_alert_event(self, event_type: str, title: str, detail: str) -> None:
        throttler = self._alert_throttler
        if throttler is None:
            return
        severity = EVENT_SEVERITY.get(str(event_type).strip(), AlertSeverity.INFO)
        await throttler.submit(
            Alert(
                event_type=str(event_type).strip(),
                severity=severity,
                title=str(title).strip(),
                detail=str(detail).strip(),
                dedupe_key=str(event_type).strip(),
            )
        )

    async def _run_overlap_refresh_loop(self) -> None:
        if self._overlap_coordinator is None:
            return
        interval = max(self._config.overlap.focus_refresh_seconds, 1)
        while not self._stop_event.is_set():
            await self._overlap_coordinator.refresh()
            focus_set = self._overlap_coordinator.focus_set
            coverage_ratio = self._coverage_tracker.market_coverage_ratio(
                focus_set,
                within_seconds=self._config.overlap.coverage_window_seconds,
            )
            quota_ratio = self._coverage_tracker.agent_quota_satisfaction_ratio(
                agent_names=[agent.name for agent in self._agents],
                focus_market_ids=focus_set,
                per_agent_focus_quota=self._config.overlap.per_agent_focus_quota,
                within_seconds=self._config.overlap.coverage_window_seconds,
            )
            self._logger.info(
                "overlap_focus_size=%s overlap_market_coverage_ratio=%.4f overlap_agent_quota_satisfaction_ratio=%.4f",
                len(focus_set),
                coverage_ratio,
                quota_ratio,
            )
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=float(interval))
            except asyncio.TimeoutError:
                continue

    async def _run_open_positions_reconcile_loop(self) -> None:
        interval = max(float(self.POSITION_RECONCILE_INTERVAL_SECONDS), 1.0)
        while not self._stop_event.is_set():
            await self._reconcile_active_positions_once()
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
            except asyncio.TimeoutError:
                continue

    async def _reconcile_active_positions_once(self) -> None:
        open_market_ids = await self._fetch_open_market_ids_once()
        if open_market_ids is None:
            return
        active_market_ids = self._ensemble.active_markets
        for market_id in list(self._position_missing_polls):
            if market_id not in active_market_ids:
                self._position_missing_polls.pop(market_id, None)

        now = datetime.now(timezone.utc)
        for market_id in sorted(active_market_ids):
            if market_id in open_market_ids:
                self._position_missing_polls.pop(market_id, None)
                continue

            opened_at = self._ensemble.market_opened_at(market_id)
            if opened_at is not None:
                open_age = max((now - opened_at).total_seconds(), 0.0)
                if open_age < float(self.POSITION_MIN_OPEN_SECONDS):
                    continue

            misses = int(self._position_missing_polls.get(market_id, 0)) + 1
            self._position_missing_polls[market_id] = misses
            if misses < int(self.POSITION_MISSING_POLLS_THRESHOLD):
                continue

            released = await self._ensemble.close_market_position(
                market_id,
                source="positions_api_missing",
            )
            if released:
                self._position_missing_polls.pop(market_id, None)

    async def _fetch_open_market_ids_once(self) -> set[str] | None:
        provider = self._open_positions_provider
        if provider is None:
            return set()
        sync_positions = getattr(provider, "sync_positions", None)
        if not callable(sync_positions):
            self._logger.warning("open_positions_provider_missing_sync_positions")
            return None
        try:
            positions = await asyncio.to_thread(sync_positions)
        except Exception:
            self._logger.warning("open_positions_provider_sync_failed", exc_info=True)
            return None

        last_sync_error = getattr(provider, "last_sync_error", None)
        if isinstance(last_sync_error, str) and last_sync_error.strip():
            self._logger.warning("open_positions_provider_last_error=%s", last_sync_error.strip())
            return None

        if not isinstance(positions, list):
            self._logger.warning("open_positions_provider_invalid_payload")
            return None

        out: set[str] = set()
        for row in positions:
            market_id = self._extract_open_market_id(row)
            if market_id:
                out.add(market_id)
        return out

    @staticmethod
    def _extract_open_market_id(payload: object) -> str:
        market_id = ""
        if isinstance(payload, dict):
            market_id = str(payload.get("market_id") or payload.get("condition_id") or "").strip()
        else:
            market_id = str(
                getattr(payload, "market_id", None) or getattr(payload, "condition_id", "") or ""
            ).strip()
        return market_id

    def _build_focus_context(self, agent_name: str) -> dict[str, object]:
        if self._overlap_coordinator is None:
            return {}

        target = str(agent_name).strip().lower()
        if not target:
            return {}
        eligible = self._eligible_focus_markets(target)
        configured_quota = int(self._config.overlap.per_agent_focus_quota)
        quota = len(eligible) if configured_quota <= 0 else min(len(eligible), configured_quota)
        return {
            "focus_set": frozenset(self._overlap_coordinator.focus_set),
            "focus_markets": tuple(eligible[:quota]),
            "per_agent_focus_quota": self._config.overlap.per_agent_focus_quota,
        }

    def _eligible_focus_markets(self, agent_name: str) -> list[str]:
        if self._overlap_coordinator is None:
            return []
        out: list[str] = []
        for focus_market in self._overlap_coordinator.focus_markets:
            pool_cfg = self._config.overlap.domain_pools.get(focus_market.domain_pool)
            if pool_cfg is not None and pool_cfg.agent_allowlist:
                allow = {item.strip().lower() for item in pool_cfg.agent_allowlist if item.strip()}
                if agent_name not in allow:
                    continue
            out.append(focus_market.market_id)
        return out
