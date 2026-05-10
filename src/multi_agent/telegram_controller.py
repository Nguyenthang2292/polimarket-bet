from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from .config_updater import ConfigUpdater
from .keyboard_builder import KeyboardBuilder
from .live_control_client import LiveControlClient, LiveControlResult
from .orchestrator import AgentOrchestrator

CommandHandler = Callable[[list[str]], Awaitable[str | dict[str, Any] | None]]
CallbackHandler = Callable[[str, dict], Awaitable[str | dict[str, Any] | None]]


class MultiAgentTelegramController:
    """Full /agents + /ensemble command matrix for multi-agent runtime."""

    _TIME_WINDOWS = {"24h", "7d", "30d"}

    def __init__(
        self,
        orchestrator: AgentOrchestrator,
        *,
        config_path: Path | None = None,
        config_updater: ConfigUpdater | None = None,
        live_control_client: LiveControlClient | None = None,
    ) -> None:
        self._orchestrator = orchestrator
        resolved_path = config_path or Path(
            os.getenv("MULTI_AGENT_CONFIG_PATH", str(Path(__file__).resolve().parents[2] / "control_config.yaml"))
        )
        self._config_updater = config_updater or ConfigUpdater(resolved_path, orchestrator)
        self._live_control_client = live_control_client or LiveControlClient()

    def get_handlers(self) -> dict[str, CommandHandler]:
        return {
            "agents": self._handle_agents,
            "ensemble": self._handle_ensemble,
            "live": self._handle_live,
        }

    def get_telegram_handlers(self) -> dict[str, CommandHandler]:
        return self.get_handlers()

    def get_callback_handlers(self) -> dict[str, CallbackHandler]:
        return {"ma": self._handle_callback}

    async def _handle_agents(self, args: list[str]) -> str | dict[str, Any]:
        if not args:
            return self._help_main_payload()

        action = str(args[0]).strip().lower()
        rest = args[1:]
        if action == "pause":
            return self._handle_pause(rest)
        if action == "resume":
            return self._handle_resume(rest)
        if action == "kill":
            return await self._handle_kill(rest)
        if action == "restart":
            return await self._handle_restart(rest)
        if action == "reset":
            return self._handle_reset(rest)
        if action == "status":
            return self._format_status()
        if action == "health":
            return self._format_health()
        if action == "capital":
            return self._format_capital()
        if action == "signals":
            return self._format_signals(rest)
        if action == "performance":
            return self._format_performance(rest)
        if action == "config":
            return self._format_config(rest)
        if action == "set":
            return self._handle_set(rest)
        if action == "filter":
            return self._handle_filter(rest)
        if action == "evaluate":
            return await self._handle_evaluate(rest)
        if action == "help":
            return self._help_main_payload()
        return f"❌ Unsupported subcommand: `{action}`. Try `/agents help`."

    async def _handle_ensemble(self, args: list[str]) -> str | dict[str, Any]:
        if not args:
            return self._help_main_payload()
        action = str(args[0]).strip().lower()
        rest = args[1:]
        if action == "status":
            return self._format_ensemble_status()
        if action == "history":
            return self._format_ensemble_history(rest)
        if action == "help":
            return self._help_main_payload()
        return f"❌ Unsupported subcommand: `{action}`. Try `/ensemble help`."

    async def _handle_live(self, args: list[str]) -> str:
        if not args:
            return self._live_help_text()

        subcommand = str(args[0]).strip().lower()
        rest = [str(item).strip() for item in args[1:] if str(item).strip()]

        if subcommand == "help":
            return self._live_help_text()

        if subcommand in {"status", "balance", "scan_now"}:
            if rest:
                return f"❌ Usage: `/live {subcommand}`"
            return await self._call_live(action=subcommand, args_list=[])

        if subcommand == "provider_reset":
            provider = rest[0].lower() if rest else "all"
            if len(rest) > 1 or provider not in {"all", "grok", "gemini"}:
                return "❌ Usage: `/live provider_reset [all|grok|gemini]`"
            return await self._call_live(action="provider_reset", args_list=[provider])

        if subcommand in {"prefilter", "take_profit"}:
            if len(rest) > 1:
                return f"❌ Usage: `/live {subcommand} [on|off]`"
            if rest and rest[0].lower() not in {"on", "off"}:
                return f"❌ Usage: `/live {subcommand} [on|off]`"
            return await self._call_live(action=subcommand, args_list=rest)

        if subcommand == "order_cap":
            if len(rest) > 1:
                return "❌ Usage: `/live order_cap [amount]`"
            if rest:
                try:
                    value = float(rest[0])
                except ValueError:
                    return "❌ Usage: `/live order_cap [amount]`"
                if value < 0:
                    return "❌ Usage: `/live order_cap [amount>=0]`"
            return await self._call_live(action="order_cap", args_list=rest)

        return "❌ Unknown `/live` subcommand. Try `/live help`."

    async def _call_live(self, *, action: str, args_list: list[str]) -> str:
        result = await asyncio.to_thread(
            self._live_control_client.call,
            action=action,
            args_list=args_list,
            actor={"source": "telegram-router", "command": "live"},
        )
        return self._format_live_result(result)

    @staticmethod
    def _format_live_result(result: LiveControlResult) -> str:
        if result.ok:
            return result.message
        if result.error_code == "socket_missing":
            return (
                "❌ Live runtime control unavailable (socket missing).\n"
                "Use `/agents status` and `/ensemble status` for runtime context, or check live service logs."
            )
        if result.error_code == "timeout":
            return "❌ Live runtime control timeout."
        if result.error_code:
            return f"❌ {result.message} (`{result.error_code}`)"
        return f"❌ {result.message}"

    @staticmethod
    def _live_help_text() -> str:
        return "\n".join(
            [
                "🚀 *Live Commands*",
                "",
                "`/live status`",
                "`/live balance`",
                "`/live scan_now`",
                "`/live provider_reset [all|grok|gemini]`",
                "`/live prefilter [on|off]`",
                "`/live take_profit [on|off]`",
                "`/live order_cap [amount]`",
            ]
        )

    async def _handle_callback(self, data: str, _callback_query: dict) -> str | dict[str, Any] | None:
        parts = [segment for segment in str(data or "").split(":") if segment]
        if len(parts) < 3:
            return None
        if parts[1] == "help":
            section = parts[2]
            if section == "main":
                return self._help_main_payload()
            if section == "control":
                return self._help_section_payload("🎛 *Control Commands*", self._help_control_lines())
            if section == "monitor":
                return self._help_section_payload("📊 *Monitoring Commands*", self._help_monitor_lines())
            if section == "signals":
                return self._help_section_payload("📈 *Signal/Performance Commands*", self._help_signal_lines())
            if section == "config":
                return self._help_section_payload("⚙️ *Configuration Commands*", self._help_config_lines())
            return None
        if parts[1] == "status" and parts[2] == "quick":
            return {"text": self._format_status(), "parse_mode": "Markdown"}
        return None

    def _handle_pause(self, args: list[str]) -> str:
        if len(args) != 1:
            return "❌ Usage: `/agents pause <name|all>`"
        target = str(args[0]).strip().lower()
        if target == "all":
            count = self._orchestrator.pause_all()
            return f"✅ Paused `{count}` agents."
        if self._orchestrator.pause_agent(target):
            return f"✅ Paused `{target}`."
        return f"❌ Unknown agent `{target}`."

    def _handle_resume(self, args: list[str]) -> str:
        if len(args) != 1:
            return "❌ Usage: `/agents resume <name|all>`"
        target = str(args[0]).strip().lower()
        if target == "all":
            count = self._orchestrator.resume_all()
            return f"✅ Resumed `{count}` agents."
        if self._orchestrator.resume_agent(target):
            return f"✅ Resumed `{target}`."
        return f"❌ Unknown agent `{target}`."

    async def _handle_kill(self, args: list[str]) -> str:
        if len(args) != 1 or str(args[0]).strip().lower() != "confirm":
            return "⚠️ Confirm with `/agents kill confirm`."
        await self._orchestrator.stop()
        return "✅ Multi-agent runtime stopped."

    async def _handle_restart(self, args: list[str]) -> str:
        if len(args) != 1 or str(args[0]).strip().lower() != "confirm":
            return "⚠️ Confirm with `/agents restart confirm`."
        await self._orchestrator.stop()
        await self._orchestrator.start()
        return "✅ Multi-agent runtime restarted."

    def _handle_reset(self, args: list[str]) -> str:
        if len(args) < 2:
            return "❌ Usage: `/agents reset capital <name|all> [confirm]`"
        category = str(args[0]).strip().lower()
        target = str(args[1]).strip().lower()
        if category != "capital":
            return "❌ Usage: `/agents reset capital <name|all> [confirm]`"
        if target == "all" and (len(args) < 3 or str(args[2]).strip().lower() != "confirm"):
            return "⚠️ Confirm all reset with `/agents reset capital all confirm`."
        self._orchestrator.reset_capital(target)
        return f"✅ Capital reset for `{target}`."

    async def _handle_evaluate(self, args: list[str]) -> str:
        if len(args) != 1:
            return "❌ Usage: `/agents evaluate <name>`"
        target = str(args[0]).strip().lower()
        try:
            summary = await self._orchestrator.force_evaluate(target, timeout_sec=30.0)
        except asyncio.TimeoutError:
            return f"⚠️ `{target}` evaluate timeout after 30s."
        except Exception as exc:
            return f"❌ Evaluate failed for `{target}`: {exc}"
        if summary is None:
            return f"ℹ️ `{target}` evaluated - no signal produced."
        return f"✅ `{target}` published signal:\n`{summary}`"

    def _handle_set(self, args: list[str]) -> str:
        if len(args) < 3:
            return "❌ Usage: `/agents set <name> <param> <value>`"
        name, param = str(args[0]).strip().lower(), str(args[1]).strip()
        value = " ".join(str(item) for item in args[2:]).strip()
        return self._config_updater.update(name, param, value)

    def _handle_filter(self, args: list[str]) -> str:
        if len(args) != 2:
            return "❌ Usage: `/agents filter <name> on|off`"
        name = str(args[0]).strip().lower()
        state = str(args[1]).strip().lower()
        if state not in {"on", "off"}:
            return "❌ Usage: `/agents filter <name> on|off`"
        return self._config_updater.update(name, "gemini_filter", state)

    def _format_status(self) -> str:
        status = self._orchestrator.get_status()
        agents = status.get("agents", {})
        capital = status.get("capital", {})
        lines = [f"🤖 *Multi-Agent Status* ({self._utc_now()})", ""]

        if isinstance(agents, dict):
            for name in sorted(agents):
                agent_meta = agents.get(name) or {}
                cap_meta = capital.get(name) if isinstance(capital, dict) else {}
                agent_status = str(getattr(agent_meta, "get", lambda *_: "")("status") or "UNKNOWN")
                status_icon = self._status_icon(agent_status)
                deployed = float(getattr(cap_meta, "get", lambda *_: 0.0)("deployed") or 0.0)
                budget = float(getattr(cap_meta, "get", lambda *_: 0.0)("budget_limit") or 0.0)
                util = float(getattr(cap_meta, "get", lambda *_: 0.0)("utilization_pct") or 0.0)
                cap_icon = self._capital_icon(util)
                last = self._relative_time(agent_meta.get("last_evaluated"))
                lines.append(
                    f"{status_icon} `{name}` cap:{cap_icon} ${deployed:.0f}/${budget:.0f} ({util:.0f}%) last:{last}"
                )

        active = status.get("active_consensuses", [])
        active_count = len(active) if isinstance(active, list) else 0
        ensemble_cap = {}
        if isinstance(capital, dict):
            ensemble_cap = capital.get("ensemble", {}) or {}
        lines.append("")
        lines.append(
            "Ensemble: "
            f"{active_count} active, ${float(ensemble_cap.get('deployed', 0.0)):.0f}/"
            f"${float(ensemble_cap.get('budget_limit', 0.0)):.0f}"
        )
        return "\n".join(lines)

    def _format_health(self) -> str:
        status = self._orchestrator.get_status()
        agents = status.get("agents", {})
        lines = ["🩺 *Agent Health*", ""]
        if isinstance(agents, dict):
            for name in sorted(agents):
                meta = agents.get(name) or {}
                lines.append(
                    f"- `{name}` {self._status_icon(str(meta.get('status') or 'UNKNOWN'))} "
                    f"errors={int(meta.get('consecutive_errors') or 0)} "
                    f"last={self._relative_time(meta.get('last_evaluated'))}"
                )
        return "\n".join(lines)

    def _format_capital(self) -> str:
        status = self._orchestrator.get_status()
        capital = status.get("capital", {})
        lines = ["💰 *Capital*", ""]
        if isinstance(capital, dict):
            for name in sorted(capital):
                meta = capital.get(name) or {}
                util = float(meta.get("utilization_pct") or 0.0)
                lines.append(
                    f"- `{name}` {self._capital_icon(util)} "
                    f"${float(meta.get('deployed') or 0.0):.0f}/"
                    f"${float(meta.get('budget_limit') or 0.0):.0f} ({util:.0f}%)"
                )
        return "\n".join(lines)

    def _format_signals(self, args: list[str]) -> str:
        name: str | None = None
        limit = 10
        if args:
            first = str(args[0]).strip()
            if first.isdigit():
                limit = int(first)
            else:
                name = first.lower()
        if len(args) >= 2:
            second = str(args[1]).strip()
            if second.isdigit():
                limit = int(second)
        rows = self._orchestrator.get_recent_signals(name=name, limit=limit)
        lines = [f"📈 *Recent Signals* (limit={limit})", ""]
        if not rows:
            lines.append("No recent signals.")
            return "\n".join(lines)
        for row in rows:
            lines.append(
                f"- `{row.get('agent_name')}` {row.get('direction')} "
                f"{row.get('market_id')} conf={float(row.get('confidence') or 0.0):.2f} "
                f"size={float(row.get('size') or 0.0):.2f} at={self._relative_time(row.get('timestamp'))}"
            )
        return "\n".join(lines)

    def _format_performance(self, args: list[str]) -> str:
        window = str(args[0]).strip().lower() if args else "24h"
        if window not in self._TIME_WINDOWS:
            return "❌ Usage: `/agents performance [24h|7d|30d]`"
        perf = self._orchestrator.get_performance(window=window)
        lines = [f"📊 *Performance* ({window})", ""]
        for name in sorted(perf):
            stats = perf[name]
            lines.append(
                f"- `{name}` signals={int(stats.get('signals', 0.0))} "
                f"avg_conf={float(stats.get('avg_confidence', 0.0)):.2f} "
                f"avg_size={float(stats.get('avg_size', 0.0)):.2f}"
            )
        return "\n".join(lines)

    def _format_config(self, args: list[str]) -> str:
        if len(args) != 1:
            return "❌ Usage: `/agents config <name>`"
        target = str(args[0]).strip().lower()
        cfg = self._orchestrator.get_agent_config(target)
        if cfg is None:
            return f"❌ Unknown agent `{target}`."
        lines = [
            f"⚙️ *Config* `{target}`",
            "",
            f"- enabled: `{cfg.enabled}`",
            f"- interval_seconds: `{cfg.interval_seconds}`",
            f"- budget_limit: `{cfg.budget_limit}`",
            f"- signal_ttl_seconds: `{cfg.signal_ttl_seconds}`",
            f"- gemini_filter: `{cfg.gemini_filter}`",
            f"- enable_search: `{cfg.enable_search}`",
            f"- reuse: `{cfg.reuse}`",
        ]
        return "\n".join(lines)

    def _format_ensemble_status(self) -> str:
        status = self._orchestrator.get_status()
        active = status.get("active_consensuses", [])
        recent = status.get("recent_consensus", [])
        lines = ["🧠 *Ensemble Status*", ""]
        lines.append(f"- active_markets: `{len(active) if isinstance(active, list) else 0}`")
        if isinstance(active, list) and active:
            lines.append(f"- active_ids: {', '.join(f'`{item}`' for item in active[:10])}")
        lines.append("- recent:")
        if isinstance(recent, list) and recent:
            for item in recent[:5]:
                lines.append(
                    f"  - `{item.get('market_id')}` {item.get('direction')} "
                    f"size={float(item.get('ensemble_size') or 0.0):.2f}"
                )
        else:
            lines.append("  - none")
        return "\n".join(lines)

    def _format_ensemble_history(self, args: list[str]) -> str:
        limit = 20
        if args:
            raw = str(args[0]).strip()
            if not raw.isdigit():
                return "❌ Usage: `/ensemble history [limit=20]`"
            limit = int(raw)
        rows = self._orchestrator.get_recent_consensus(limit=limit)
        lines = [f"🧾 *Ensemble History* (limit={limit})", ""]
        if not rows:
            lines.append("No consensus records yet.")
            return "\n".join(lines)
        for row in rows:
            lines.append(
                f"- `{row.get('market_id')}` {row.get('direction')} "
                f"conf={float(row.get('avg_confidence') or 0.0):.2f} "
                f"size={float(row.get('ensemble_size') or 0.0):.2f} "
                f"at={self._relative_time(row.get('timestamp'))}"
            )
        return "\n".join(lines)

    def _help_main_payload(self) -> dict[str, Any]:
        return {
            "text": (
                "🤖 *Multi-Agent Control & Monitoring*\n"
                "Chọn nhóm commands bên dưới."
            ),
            "parse_mode": "Markdown",
            "reply_markup": KeyboardBuilder.main_menu(),
        }

    def _help_section_payload(self, title: str, lines: list[str]) -> dict[str, Any]:
        return {
            "text": "\n".join([title, ""] + lines),
            "parse_mode": "Markdown",
            "reply_markup": KeyboardBuilder.back_button(),
        }

    @staticmethod
    def _help_control_lines() -> list[str]:
        return [
            "/agents pause <name|all>",
            "/agents resume <name|all>",
            "/agents kill confirm",
            "/agents restart confirm",
            "/agents reset capital <name|all> [confirm]",
        ]

    @staticmethod
    def _help_monitor_lines() -> list[str]:
        return [
            "/agents status",
            "/agents health",
            "/agents capital",
            "/ensemble status",
        ]

    @staticmethod
    def _help_signal_lines() -> list[str]:
        return [
            "/agents signals [name] [limit=10]",
            "/agents performance [24h|7d|30d]",
            "/ensemble history [limit=20]",
            "/agents evaluate <name>",
        ]

    @staticmethod
    def _help_config_lines() -> list[str]:
        return [
            "/agents config <name>",
            "/agents set <name> <param> <value>",
            "/agents filter <name> on|off",
        ]

    @staticmethod
    def _status_icon(status: str) -> str:
        normalized = str(status or "").strip().upper()
        if normalized == "HEALTHY":
            return "🟢"
        if normalized == "DEGRADED":
            return "🟡"
        if normalized == "FAILED":
            return "🔴"
        return "⚪"

    @staticmethod
    def _capital_icon(util_pct: float) -> str:
        if util_pct > 90.0:
            return "🔴"
        if util_pct >= 70.0:
            return "🟡"
        return "🟢"

    @staticmethod
    def _utc_now() -> str:
        return datetime.now(timezone.utc).strftime("%H:%M:%S UTC")

    @staticmethod
    def _relative_time(raw: object) -> str:
        if isinstance(raw, datetime):
            dt = raw
        elif isinstance(raw, str):
            try:
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except Exception:
                return "n/a"
        else:
            return "n/a"
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        elapsed = max((datetime.now(timezone.utc) - dt).total_seconds(), 0.0)
        if elapsed < 60:
            return f"{int(elapsed)}s"
        if elapsed < 3600:
            return f"{int(elapsed // 60)}m"
        if elapsed < 86400:
            return f"{int(elapsed // 3600)}h"
        return f"{int(elapsed // 86400)}d"
