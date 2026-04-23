from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from .telegram import TelegramNotifier
from .telegram_commands import build_sidecar_bot_commands
from .telegram_command_listener import CommandHandler, TelegramCommandListener


LOGGER = logging.getLogger(__name__)
DEFAULT_SNAPSHOT_PATH = "/runtime/multi_agent_status.json"


def _truthy_env(name: str, *, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _utc_now_text() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _parse_utc(value: Any) -> datetime | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _relative_time(value: Any) -> str:
    timestamp = _parse_utc(value)
    if timestamp is None:
        return "n/a"
    now = datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    delta = max((now - timestamp).total_seconds(), 0.0)
    if delta < 60:
        return f"{int(delta)}s ago"
    if delta < 3600:
        return f"{int(delta // 60)}m ago"
    if delta < 86400:
        return f"{int(delta // 3600)}h ago"
    return f"{int(delta // 86400)}d ago"


def _load_config(config_path: Path) -> dict[str, Any]:
    try:
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        LOGGER.warning("telegram_sidecar_config_missing path=%s", config_path)
        return {}
    except Exception:
        LOGGER.warning("telegram_sidecar_config_load_failed path=%s", config_path, exc_info=True)
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _load_snapshot(snapshot_path: Path) -> dict[str, Any]:
    try:
        loaded = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except Exception:
        LOGGER.warning("telegram_sidecar_snapshot_load_failed path=%s", snapshot_path, exc_info=True)
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _snapshot_age(snapshot: dict[str, Any]) -> str:
    generated_at = snapshot.get("generated_at")
    if generated_at is None:
        return "n/a"
    return _relative_time(generated_at)


def _snapshot_status(snapshot: dict[str, Any]) -> dict[str, Any]:
    status = snapshot.get("status")
    return status if isinstance(status, dict) else {}


def _multi_agent_config(config: dict[str, Any]) -> dict[str, Any]:
    value = config.get("multi_agent")
    return value if isinstance(value, dict) else {}


def _configured_agents(config: dict[str, Any]) -> dict[str, Any]:
    multi_agent = _multi_agent_config(config)
    agents = multi_agent.get("agents")
    return agents if isinstance(agents, dict) else {}


def _status_icon(status: str) -> str:
    normalized = str(status or "").upper()
    if normalized in {"RUNNING", "ACTIVE", "OK", "HEALTHY"}:
        return "🟢"
    if normalized in {"PAUSED", "IDLE", "DISABLED"}:
        return "🟡"
    if normalized in {"ERROR", "FAILED", "STOPPED", "UNHEALTHY"}:
        return "🔴"
    return "⚪"


def _format_help() -> str:
    return "\n".join(
        [
            "🤖 *WCOPY Command Sidecar*",
            "",
            "Commands:",
            "- `/help` command list",
            "- `/status` sidecar/runtime snapshot status",
            "- `/agents status` multi-agent status",
            "- `/agents health` agent health summary",
            "- `/ensemble status` ensemble status",
            "",
            "Note: control commands are disabled in the sidecar; it handles read-only Telegram replies reliably.",
        ]
    )


def _format_sidecar_status(*, config_path: Path, snapshot_path: Path) -> str:
    snapshot = _load_snapshot(snapshot_path)
    status = _snapshot_status(snapshot)
    agents = status.get("agents")
    agent_count = len(agents) if isinstance(agents, dict) else 0
    return "\n".join(
        [
            "🛰 *Telegram Sidecar Status*",
            "",
            f"- time: `{_utc_now_text()}`",
            f"- run_mode: `{os.getenv('RUN_MODE', '')}`",
            f"- command_polling: `active`",
            f"- main_router_disabled_expected: `{os.getenv('TELEGRAM_COMMAND_ROUTER_ENABLED', 'true')}`",
            f"- config: `{config_path}`",
            f"- snapshot: `{snapshot_path}`",
            f"- snapshot_age: `{_snapshot_age(snapshot)}`",
            f"- snapshot_agents: `{agent_count}`",
        ]
    )


def _format_agents_from_snapshot(snapshot: dict[str, Any]) -> str:
    status = _snapshot_status(snapshot)
    agents = status.get("agents")
    capital = status.get("capital")
    if not isinstance(agents, dict) or not agents:
        return ""

    lines = [f"🤖 *Multi-Agent Status* (snapshot {_snapshot_age(snapshot)})", ""]
    for name in sorted(agents):
        meta = agents.get(name)
        cap_meta = capital.get(name) if isinstance(capital, dict) else {}
        meta = meta if isinstance(meta, dict) else {}
        cap_meta = cap_meta if isinstance(cap_meta, dict) else {}
        agent_status = str(meta.get("status") or "UNKNOWN")
        deployed = float(cap_meta.get("deployed") or 0.0)
        budget = float(cap_meta.get("budget_limit") or 0.0)
        util = float(cap_meta.get("utilization_pct") or 0.0)
        last = _relative_time(meta.get("last_evaluated"))
        lines.append(
            f"{_status_icon(agent_status)} `{name}` status:{agent_status} "
            f"cap:${deployed:.0f}/${budget:.0f} ({util:.0f}%) last:{last}"
        )

    active = status.get("active_consensuses")
    active_count = len(active) if isinstance(active, list) else 0
    ensemble_cap = capital.get("ensemble") if isinstance(capital, dict) else {}
    ensemble_cap = ensemble_cap if isinstance(ensemble_cap, dict) else {}
    lines.append("")
    lines.append(
        "Ensemble: "
        f"{active_count} active, ${float(ensemble_cap.get('deployed') or 0.0):.0f}/"
        f"${float(ensemble_cap.get('budget_limit') or 0.0):.0f}"
    )
    return "\n".join(lines)


def _format_agents_from_config(config: dict[str, Any], snapshot_path: Path) -> str:
    agents = _configured_agents(config)
    lines = [
        "🤖 *Multi-Agent Status*",
        "",
        f"Snapshot not available at `{snapshot_path}`; showing config fallback.",
        "",
    ]
    if not agents:
        lines.append("No agents found in config.")
        return "\n".join(lines)

    for name in sorted(agents):
        meta = agents.get(name)
        meta = meta if isinstance(meta, dict) else {}
        enabled = bool(meta.get("enabled"))
        interval = int(meta.get("interval_seconds") or 0)
        budget = float(meta.get("budget_limit") or 0.0)
        lines.append(
            f"{'🟢' if enabled else '🟡'} `{name}` "
            f"enabled={str(enabled).lower()} interval={interval}s budget=${budget:.0f}"
        )
    return "\n".join(lines)


def _format_agents_status(*, config_path: Path, snapshot_path: Path) -> str:
    snapshot = _load_snapshot(snapshot_path)
    from_snapshot = _format_agents_from_snapshot(snapshot)
    if from_snapshot:
        return from_snapshot
    config = _load_config(config_path)
    return _format_agents_from_config(config, snapshot_path)


def _format_agents_health(*, config_path: Path, snapshot_path: Path) -> str:
    snapshot = _load_snapshot(snapshot_path)
    status = _snapshot_status(snapshot)
    agents = status.get("agents")
    if isinstance(agents, dict) and agents:
        lines = [f"🩺 *Agent Health* (snapshot {_snapshot_age(snapshot)})", ""]
        for name in sorted(agents):
            meta = agents.get(name)
            meta = meta if isinstance(meta, dict) else {}
            agent_status = str(meta.get("status") or "UNKNOWN")
            errors = int(meta.get("consecutive_errors") or 0)
            last = _relative_time(meta.get("last_evaluated"))
            lines.append(f"- `{name}` {_status_icon(agent_status)} errors={errors} last={last}")
        return "\n".join(lines)

    config = _load_config(config_path)
    agents_config = _configured_agents(config)
    enabled = [name for name, meta in agents_config.items() if isinstance(meta, dict) and meta.get("enabled")]
    return "\n".join(
        [
            "🩺 *Agent Health*",
            "",
            f"Snapshot not available at `{snapshot_path}`.",
            f"Configured enabled agents: `{len(enabled)}`",
            "Use `/agents status` for config fallback.",
        ]
    )


def _format_ensemble_status(*, config_path: Path, snapshot_path: Path) -> str:
    snapshot = _load_snapshot(snapshot_path)
    status = _snapshot_status(snapshot)
    capital = status.get("capital")
    ensemble_cap = capital.get("ensemble") if isinstance(capital, dict) else {}
    ensemble_cap = ensemble_cap if isinstance(ensemble_cap, dict) else {}
    active = status.get("active_consensuses")
    active_count = len(active) if isinstance(active, list) else 0

    config = _load_config(config_path)
    ensemble_config = _multi_agent_config(config).get("ensemble")
    ensemble_config = ensemble_config if isinstance(ensemble_config, dict) else {}

    lines = [f"🧠 *Ensemble Status* (snapshot {_snapshot_age(snapshot)})", ""]
    lines.append(f"- active_consensuses: `{active_count}`")
    lines.append(
        "- capital: "
        f"`${float(ensemble_cap.get('deployed') or 0.0):.0f}/"
        f"${float(ensemble_cap.get('budget_limit') or ensemble_config.get('ensemble_budget') or 0.0):.0f}`"
    )
    lines.append(f"- min_consensus: `{int(ensemble_config.get('min_consensus') or 0)}`")
    lines.append(f"- execution_enabled: `{bool(ensemble_config.get('execution_enabled'))}`")
    if not status:
        lines.append("")
        lines.append(f"Snapshot not available at `{snapshot_path}`; thresholds are config fallback.")
    return "\n".join(lines)


def _build_handlers(*, config_path: Path, snapshot_path: Path) -> dict[str, CommandHandler]:
    async def handle_help(_args: list[str]) -> str:
        return _format_help()

    async def handle_status(_args: list[str]) -> str:
        return _format_sidecar_status(config_path=config_path, snapshot_path=snapshot_path)

    async def handle_agents(args: list[str]) -> str:
        action = str(args[0]).strip().lower() if args else "help"
        if action in {"help", ""}:
            return _format_help()
        if action == "status":
            return _format_agents_status(config_path=config_path, snapshot_path=snapshot_path)
        if action == "health":
            return _format_agents_health(config_path=config_path, snapshot_path=snapshot_path)
        return "❌ Sidecar supports only `/agents status` and `/agents health`."

    async def handle_ensemble(args: list[str]) -> str:
        action = str(args[0]).strip().lower() if args else "help"
        if action in {"help", ""}:
            return _format_help()
        if action == "status":
            return _format_ensemble_status(config_path=config_path, snapshot_path=snapshot_path)
        return "❌ Sidecar supports only `/ensemble status`."

    return {
        "help": handle_help,
        "status": handle_status,
        "agents": handle_agents,
        "ensemble": handle_ensemble,
    }


def _install_signal_handlers(stop_event: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except (NotImplementedError, RuntimeError):
            signal.signal(sig, lambda *_: stop_event.set())


async def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(os.getenv("HTTPX_LOG_LEVEL", "WARNING").upper())

    root = Path(__file__).resolve().parents[2]
    config_path = Path(os.getenv("MULTI_AGENT_CONFIG_PATH", str(root / "control_config.yaml")))
    snapshot_path = Path(os.getenv("MULTI_AGENT_STATUS_SNAPSHOT_PATH", DEFAULT_SNAPSHOT_PATH))
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_token or not chat_id:
        raise RuntimeError("Telegram sidecar requires TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID")

    notifier = TelegramNotifier(
        bot_token=bot_token,
        chat_id=chat_id,
        max_messages_per_minute=int(os.getenv("TELEGRAM_MAX_MESSAGES_PER_MINUTE", "30")),
    )
    try:
        notifier.set_my_commands(
            build_sidecar_bot_commands(),
            scope_chat_id=int(chat_id),
        )
    except Exception:
        LOGGER.warning("telegram_sidecar_set_my_commands_failed", exc_info=True)
    stop_event = asyncio.Event()
    _install_signal_handlers(stop_event)

    listener = TelegramCommandListener(
        bot_token=bot_token,
        authorized_chat_id=int(chat_id),
        notifier=notifier,
        command_handlers=_build_handlers(config_path=config_path, snapshot_path=snapshot_path),
        long_poll_timeout_sec=int(os.getenv("TELEGRAM_COMMAND_LONG_POLL_TIMEOUT_SEC", "10")),
    )
    LOGGER.info(
        "telegram_command_sidecar_starting commands=%s config_path=%s snapshot_path=%s strict_router=%s",
        ["agents", "ensemble", "help", "status"],
        config_path,
        snapshot_path,
        _truthy_env("TELEGRAM_COMMAND_ROUTER_ENABLED", default=True),
    )
    try:
        await listener.run(stop_event)
    finally:
        notifier.close(timeout_sec=5.0)
        LOGGER.info("telegram_command_sidecar_stopped")
