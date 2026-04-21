from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict
from typing import Callable

from .agents import ArbitrageAgent, CopycatAgent, NewsAgent, ReaderAgent, SniperAgent, WhaleAgent
from .base_agent import BaseAgent
from .capital_tracker import CapitalTracker
from .ensemble_voter import EnsembleVoter
from .event_bus import EventBus
from .gemini_client import GeminiAgentClient
from .health_monitor import HealthMonitor
from .models import AgentRuntimeConfig, MultiAgentConfig
from .signal_history_repo import SignalHistoryRepository
from .signal_store import SignalStore

AgentFactory = Callable[[str, AgentRuntimeConfig], BaseAgent]


class _PassiveAgent(BaseAgent):
    async def evaluate(self):  # type: ignore[override]
        return None


class AgentOrchestrator:
    def __init__(
        self,
        config: MultiAgentConfig,
        *,
        agent_factory: AgentFactory | None = None,
        signal_repo: SignalHistoryRepository | None = None,
        gemini_client: GeminiAgentClient | None = None,
        telegram_notifier: object | None = None,
        stop_event: asyncio.Event | None = None,
    ) -> None:
        self._config = config
        self._logger = logging.getLogger("multi_agent.orchestrator")
        self._stop_event = stop_event or asyncio.Event()
        self._event_bus = EventBus()
        self._gemini_client = gemini_client
        self._telegram_notifier = telegram_notifier

        budgets = {name: cfg.budget_limit for name, cfg in config.agents.items()}
        budgets["ensemble"] = config.ensemble.ensemble_budget
        self._capital_tracker = CapitalTracker(budgets)

        self._agent_factory = agent_factory or self._default_agent_factory
        self._agents = self._build_agents()
        self._health_monitor = HealthMonitor(self._agents)

        signal_store = SignalStore(
            strategy=config.ensemble.signal_window_strategy,
            decay_factor=config.ensemble.rolling_decay_factor,
        )
        self._signal_repo = signal_repo or SignalHistoryRepository(
            table_name=config.dynamodb.table_name,
            region=config.dynamodb.region,
            signal_ttl_days=config.dynamodb.signal_ttl_days,
        )
        self._ensemble = EnsembleVoter(
            event_bus=self._event_bus,
            capital_tracker=self._capital_tracker,
            health_monitor=self._health_monitor,
            signal_store=signal_store,
            signal_repo=self._signal_repo,
            config=config.ensemble,
        )
        self._tasks: list[asyncio.Task[None]] = []

    def _default_agent_factory(self, name: str, cfg: AgentRuntimeConfig) -> BaseAgent:
        if name == "news_reader":
            return NewsAgent(
                interval=cfg.interval_seconds,
                config=cfg,
                gemini_client=self._gemini_client,
                market_provider=None,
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
                whale_data_provider=None,
                name=name,
            )
        if name == "sniper":
            return SniperAgent(
                interval=cfg.interval_seconds,
                config=cfg,
                gemini_client=self._gemini_client,
                signal_engine=None,
                raw_signal_provider=None,
                name=name,
            )
        if name == "arbitrage":
            return ArbitrageAgent(
                interval=cfg.interval_seconds,
                config=cfg,
                gemini_client=self._gemini_client,
                raw_signal_provider=None,
                name=name,
            )
        if name == "copycat":
            return CopycatAgent(
                interval=cfg.interval_seconds,
                config=cfg,
                gemini_client=self._gemini_client,
                raw_signal_provider=None,
                name=name,
            )
        return _PassiveAgent(name=name, interval=cfg.interval_seconds, config=cfg)

    def _build_agents(self) -> list[BaseAgent]:
        agents: list[BaseAgent] = []
        for name, agent_cfg in self._config.agents.items():
            if not agent_cfg.enabled:
                continue
            agents.append(self._agent_factory(name, agent_cfg))
        return agents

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
        for agent in self._agents:
            task = asyncio.create_task(
                agent.run_loop(self._event_bus, stop_event=self._stop_event),
                name=f"multi_agent.{agent.name}",
            )
            self._tasks.append(task)

    async def stop(self) -> None:
        if not self._tasks:
            return
        self._stop_event.set()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        self._logger.info("orchestrator stopped")

    def get_status(self) -> dict[str, object]:
        capital = {
            name: asdict(status) for name, status in self._capital_tracker.get_status().items()
        }
        return {
            "agents": self._health_monitor.get_health_report(),
            "capital": capital,
        }
