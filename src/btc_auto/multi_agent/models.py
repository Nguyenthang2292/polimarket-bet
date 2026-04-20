from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class SignalDirection(str, Enum):
    YES = "YES"
    NO = "NO"


class AgentStatus(str, Enum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    FAILED = "FAILED"


@dataclass(slots=True)
class AgentSignal:
    market_id: str
    direction: SignalDirection
    confidence: float
    size: float
    timestamp: datetime
    ttl_seconds: int
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class SignalEvent:
    agent_name: str
    signal: AgentSignal
    event_type: str = "agent_signal"


@dataclass(slots=True)
class ConsensusDecision:
    market_id: str
    direction: SignalDirection
    contributing_agents: list[str]
    avg_confidence: float
    ensemble_size: float
    timestamp: datetime


@dataclass(slots=True)
class CapitalStatus:
    agent_name: str
    budget_limit: float
    deployed: float
    available: float
    utilization_pct: float


@dataclass(slots=True)
class EnsembleConfig:
    min_consensus: int = 3
    size_multiplier: float = 2.0
    ensemble_budget: float = 600.0
    signal_window_strategy: str = "per_agent_ttl"
    rolling_decay_factor: float = 0.5


@dataclass(slots=True)
class AgentRuntimeConfig:
    enabled: bool = True
    interval_seconds: float = 60.0
    budget_limit: float = 300.0
    signal_ttl_seconds: int = 300
    reuse: str = ""
    gemini_filter: bool = False


@dataclass(slots=True)
class DynamoDBConfig:
    table_name: str = "multi_agent_signals"
    region: str = "ap-southeast-1"
    signal_ttl_days: int = 30


_DEFAULT_AGENT_CONFIGS: dict[str, AgentRuntimeConfig] = {
    "news_reader": AgentRuntimeConfig(
        enabled=True,
        interval_seconds=300.0,
        budget_limit=300.0,
        signal_ttl_seconds=1800,
        reuse="enrichment",
    ),
    "arbitrage": AgentRuntimeConfig(
        enabled=True,
        interval_seconds=120.0,
        budget_limit=300.0,
        signal_ttl_seconds=900,
        reuse="scoring",
    ),
    "sniper": AgentRuntimeConfig(
        enabled=True,
        interval_seconds=30.0,
        budget_limit=300.0,
        signal_ttl_seconds=300,
        reuse="signal_engine",
    ),
    "reader": AgentRuntimeConfig(
        enabled=False,
        interval_seconds=600.0,
        budget_limit=300.0,
        signal_ttl_seconds=3600,
        reuse="iching_rag",
    ),
    "whale_hunter": AgentRuntimeConfig(
        enabled=True,
        interval_seconds=60.0,
        budget_limit=300.0,
        signal_ttl_seconds=600,
        reuse="execution_dune",
    ),
    "copycat": AgentRuntimeConfig(
        enabled=True,
        interval_seconds=30.0,
        budget_limit=300.0,
        signal_ttl_seconds=300,
        reuse="wallet_copy",
    ),
}


def _as_mapping(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    return {str(k): v for k, v in value.items()}


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
    return default


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


@dataclass(slots=True)
class MultiAgentConfig:
    ensemble: EnsembleConfig = field(default_factory=EnsembleConfig)
    agents: dict[str, AgentRuntimeConfig] = field(
        default_factory=lambda: dict(_DEFAULT_AGENT_CONFIGS)
    )
    dynamodb: DynamoDBConfig = field(default_factory=DynamoDBConfig)

    @classmethod
    def from_mapping(cls, raw: dict[str, Any] | None) -> "MultiAgentConfig":
        payload = raw or {}
        ensemble_raw = _as_mapping(payload.get("ensemble"))
        agents_raw = _as_mapping(payload.get("agents"))
        dynamodb_raw = _as_mapping(payload.get("dynamodb"))

        ensemble = EnsembleConfig(
            min_consensus=max(1, _as_int(ensemble_raw.get("min_consensus"), 3)),
            size_multiplier=max(0.1, _as_float(ensemble_raw.get("size_multiplier"), 2.0)),
            ensemble_budget=max(0.0, _as_float(ensemble_raw.get("ensemble_budget"), 600.0)),
            signal_window_strategy=str(
                ensemble_raw.get("signal_window_strategy", "per_agent_ttl")
            ).strip()
            or "per_agent_ttl",
            rolling_decay_factor=max(
                0.0, _as_float(ensemble_raw.get("rolling_decay_factor"), 0.5)
            ),
        )

        agents: dict[str, AgentRuntimeConfig] = {}
        for name, defaults in _DEFAULT_AGENT_CONFIGS.items():
            item = _as_mapping(agents_raw.get(name))
            agents[name] = AgentRuntimeConfig(
                enabled=_as_bool(item.get("enabled"), defaults.enabled),
                interval_seconds=max(
                    0.01, _as_float(item.get("interval_seconds"), defaults.interval_seconds)
                ),
                budget_limit=max(
                    0.0, _as_float(item.get("budget_limit"), defaults.budget_limit)
                ),
                signal_ttl_seconds=max(
                    1, _as_int(item.get("signal_ttl_seconds"), defaults.signal_ttl_seconds)
                ),
                reuse=str(item.get("reuse", defaults.reuse)).strip() or defaults.reuse,
                gemini_filter=_as_bool(item.get("gemini_filter"), defaults.gemini_filter),
            )

        dynamodb = DynamoDBConfig(
            table_name=str(dynamodb_raw.get("table_name", "multi_agent_signals")).strip()
            or "multi_agent_signals",
            region=str(dynamodb_raw.get("region", "ap-southeast-1")).strip() or "ap-southeast-1",
            signal_ttl_days=max(1, _as_int(dynamodb_raw.get("signal_ttl_days"), 30)),
        )

        return cls(ensemble=ensemble, agents=agents, dynamodb=dynamodb)

