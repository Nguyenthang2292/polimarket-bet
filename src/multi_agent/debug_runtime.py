from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any

from rich.live import Live

from .debug_recorder import DebugEventRecorder, DebugFilterState
from .debug_render import ColorLogBridge, DashboardRenderer, RichLiveLogHandler

LOGGER = logging.getLogger(__name__)

_SHIFT_SYMBOL_TO_INDEX: dict[str, int] = {
    "!": 1,
    "@": 2,
    "#": 3,
    "$": 4,
    "%": 5,
    "^": 6,
}


class LocalDebugApp:
    LAST_ACTION_TTL_SECONDS = 5.0

    def __init__(
        self,
        *,
        orchestrator: Any,
        config: Any,
        config_path: str,
        log_level: str,
        refresh_ms: int = 750,
        focused_agent: str | None = None,
        compact: bool = False,
        max_log_lines: int = 400,
        default_filter: str = "all",
    ) -> None:
        self._orchestrator = orchestrator
        self._config = config
        self._config_path = str(config_path)
        self._log_level = str(log_level).upper()
        self._refresh_seconds = max(float(refresh_ms) / 1000.0, 0.2)
        self._renderer = DashboardRenderer()
        self._bridge = ColorLogBridge()
        self._recorder = DebugEventRecorder(max_logs=max_log_lines)
        self._filter_state = DebugFilterState(
            active_filter=str(default_filter or "all").strip().lower() or "all",
            focused_agent=str(focused_agent or "").strip().lower() or None,
            compact_mode=bool(compact),
        )
        self._command_queue: asyncio.Queue[str] = asyncio.Queue()
        self._shutdown_requested = asyncio.Event()
        self._keyboard_stop_event = threading.Event()
        self._keyboard_thread: threading.Thread | None = None
        self._refresh_task: asyncio.Task[None] | None = None
        self._orchestrator_start_task: asyncio.Task[None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._live: Live | None = None
        self._log_handler: RichLiveLogHandler | None = None
        self._root_logger = logging.getLogger()
        self._saved_handlers: list[logging.Handler] = []
        self._saved_level = self._root_logger.level
        self._started_at = time.monotonic()
        self._last_action_text: str | None = None
        self._last_action_at: float = 0.0
        self._seen_signal_keys: set[str] = set()
        self._seen_decision_keys: set[str] = set()

    def _set_last_action(self, message: str) -> None:
        self._last_action_text = str(message).strip()
        self._last_action_at = time.monotonic()

    def _current_last_action(self) -> str | None:
        if not self._last_action_text:
            return None
        if (time.monotonic() - self._last_action_at) > self.LAST_ACTION_TTL_SECONDS:
            self._last_action_text = None
            return None
        return self._last_action_text

    def _agent_display_order(self) -> list[str]:
        agents = getattr(self._orchestrator, "_agents", []) or []
        return [str(getattr(agent, "name", "")).strip().lower() for agent in agents if agent]

    def _agent_key_map(self) -> list[tuple[int, str]]:
        order = self._agent_display_order()
        return [(idx + 1, name) for idx, name in enumerate(order[:6])]

    def _agent_name_by_key_index(self, index: int) -> str | None:
        for key, name in self._agent_key_map():
            if key == index:
                return name
        return None

    def _capture_recent_runtime_events(self) -> None:
        for row in self._orchestrator.get_recent_signals(limit=50):
            key = (
                f"{row.get('agent_name')}|{row.get('market_id')}|{row.get('direction')}|"
                f"{row.get('timestamp')}"
            )
            if key in self._seen_signal_keys:
                continue
            self._seen_signal_keys.add(key)
            self._recorder.record_signal(dict(row))
        if len(self._seen_signal_keys) > 4000:
            self._seen_signal_keys = set(list(self._seen_signal_keys)[-2000:])

        for row in self._orchestrator.get_recent_consensus(limit=50):
            key = f"{row.get('market_id')}|{row.get('direction')}|{row.get('timestamp')}"
            if key in self._seen_decision_keys:
                continue
            self._seen_decision_keys.add(key)
            self._recorder.record_decision(dict(row))
        if len(self._seen_decision_keys) > 4000:
            self._seen_decision_keys = set(list(self._seen_decision_keys)[-2000:])

    def _render_once(self) -> None:
        status = self._orchestrator.get_status()
        self._capture_recent_runtime_events()
        snapshot = self._recorder.snapshot(
            log_filter=self._filter_state.active_filter,
            focused_agent=self._filter_state.focused_agent,
        )
        renderable = self._renderer.render(
            config_path=self._config_path,
            uptime_seconds=(time.monotonic() - self._started_at),
            log_level=self._log_level,
            execution_enabled=bool(getattr(self._config.ensemble, "execution_enabled", False)),
            status=status,
            snapshot=snapshot,
            filter_state=self._filter_state,
            key_map=self._agent_key_map(),
            last_action=self._current_last_action(),
        )
        if self._live is not None:
            self._live.update(renderable, refresh=True)

    async def _refresh_loop(self) -> None:
        while not self._shutdown_requested.is_set():
            try:
                if not self._filter_state.refresh_paused:
                    self._render_once()
            except Exception:
                LOGGER.exception("local_debug_refresh_failed")
            await asyncio.sleep(self._refresh_seconds)

    def _install_log_routing(self) -> None:
        live = self._live
        if live is None:
            return
        handler = RichLiveLogHandler(
            live=live,
            recorder=self._recorder,
            filter_state=self._filter_state,
            bridge=self._bridge,
        )
        handler.setLevel(getattr(logging, self._log_level, logging.INFO))
        self._saved_handlers = list(self._root_logger.handlers)
        self._saved_level = self._root_logger.level
        # Intentionally replace root-logger handlers (not just multi_agent.*) so
        # that third-party library logs (httpx, asyncio, etc.) also route through
        # RichLiveLogHandler. Without this, those loggers would write directly to
        # stdout and corrupt the rich.live.Live terminal layout.
        self._root_logger.handlers = [handler]
        self._root_logger.setLevel(getattr(logging, self._log_level, logging.INFO))
        self._log_handler = handler

    def _restore_log_routing(self) -> None:
        self._root_logger.handlers = list(self._saved_handlers)
        self._root_logger.setLevel(self._saved_level)
        self._log_handler = None

    def _enqueue_from_thread(self, command: str) -> None:
        loop = self._loop
        if loop is None:
            return
        try:
            future = asyncio.run_coroutine_threadsafe(self._command_queue.put(command), loop)
            future.result(timeout=0.5)
        except Exception:
            return

    def _decode_key(self, char: str) -> str | None:
        ch = str(char or "")
        if not ch:
            return None
        if ch == "q":
            return "quit"
        if ch == "p":
            return "toggle_refresh_pause"
        if ch == "l":
            return "toggle_compact"
        if ch == "f":
            return "cycle_filter"
        if ch == "r":
            return "reset_capital"
        if ch == "\t":
            return "cycle_focus"
        if ch in _SHIFT_SYMBOL_TO_INDEX:
            return f"toggle_agent:{_SHIFT_SYMBOL_TO_INDEX[ch]}"
        if ch.isdigit():
            idx = int(ch)
            if 1 <= idx <= 6:
                return f"force_eval:{idx}"
        return None

    def _keyboard_loop_windows(self) -> None:
        import msvcrt

        while not self._keyboard_stop_event.is_set():
            if not msvcrt.kbhit():
                time.sleep(0.03)
                continue
            ch = msvcrt.getwch()
            cmd = self._decode_key(ch)
            if cmd:
                self._enqueue_from_thread(cmd)

    def _keyboard_loop_fallback(self) -> None:
        while not self._keyboard_stop_event.is_set():
            line = sys.stdin.readline()
            if not line:
                time.sleep(0.05)
                continue
            cmd = self._decode_key(line.strip()[:1])
            if cmd:
                self._enqueue_from_thread(cmd)

    def _start_keyboard_thread(self) -> None:
        if self._keyboard_thread is not None:
            return
        if os.name == "nt":
            target = self._keyboard_loop_windows
        else:
            target = self._keyboard_loop_fallback
        self._keyboard_thread = threading.Thread(
            target=target,
            name="multi_agent.local_debug.keyboard",
            daemon=True,
        )
        self._keyboard_thread.start()

    async def _handle_command(self, command: str) -> None:
        cmd = str(command or "").strip()
        if not cmd:
            return
        if cmd == "quit":
            self._set_last_action("shutdown requested")
            self._shutdown_requested.set()
            return
        if cmd == "toggle_refresh_pause":
            value = self._filter_state.toggle_refresh_pause()
            self._set_last_action(f"refresh_paused={value}")
            return
        if cmd == "toggle_compact":
            value = self._filter_state.toggle_compact()
            self._set_last_action(f"compact_mode={value}")
            return
        if cmd == "cycle_filter":
            value = self._filter_state.cycle_filter()
            self._set_last_action(f"filter={value}")
            return
        if cmd == "cycle_focus":
            order = self._agent_display_order()
            if not order:
                self._set_last_action("focus unchanged (no agents)")
                return
            current = self._filter_state.focused_agent
            choices = [None, *order]
            try:
                idx = choices.index(current)
            except ValueError:
                idx = 0
            next_value = choices[(idx + 1) % len(choices)]
            self._filter_state.set_focus_agent(next_value)
            self._set_last_action(f"focus={next_value or 'all'}")
            return
        if cmd == "reset_capital":
            self._orchestrator.reset_capital("all")
            self._set_last_action("capital reset all")
            return
        if cmd.startswith("force_eval:"):
            index = int(cmd.split(":", 1)[1])
            agent_name = self._agent_name_by_key_index(index)
            if not agent_name:
                self._set_last_action(f"force evaluate key {index}: no-op")
                return
            try:
                summary = await self._orchestrator.force_evaluate(agent_name, timeout_sec=30.0)
                result = summary if summary else "no signal"
                self._set_last_action(f"force evaluate {agent_name}: {result}")
            except Exception as exc:
                self._set_last_action(f"force evaluate {agent_name} error: {exc}")
            return
        if cmd.startswith("toggle_agent:"):
            index = int(cmd.split(":", 1)[1])
            agent_name = self._agent_name_by_key_index(index)
            if not agent_name:
                self._set_last_action(f"toggle agent key {index}: no-op")
                return
            paused_agents = self._orchestrator.get_paused_agents()
            if agent_name in paused_agents:
                self._orchestrator.resume_agent(agent_name)
                self._set_last_action(f"agent resumed {agent_name}")
            else:
                self._orchestrator.pause_agent(agent_name)
                self._set_last_action(f"agent paused {agent_name}")
            return

    async def _command_loop(self) -> None:
        while not self._shutdown_requested.is_set():
            if self._orchestrator.is_stopped():
                self._shutdown_requested.set()
                break
            try:
                cmd = await asyncio.wait_for(self._command_queue.get(), timeout=0.2)
            except asyncio.TimeoutError:
                continue
            await self._handle_command(cmd)

    async def _start_orchestrator(self) -> None:
        try:
            LOGGER.info("local_debug_orchestrator_starting")
            await self._orchestrator.start()
            LOGGER.info("local_debug_orchestrator_started")
        except asyncio.CancelledError:
            raise
        except Exception:
            LOGGER.exception("local_debug_orchestrator_start_failed")
            self._set_last_action("orchestrator start failed - see logs")
            self._shutdown_requested.set()

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        live = Live(auto_refresh=False, screen=True)
        self._live = live
        live.__enter__()
        self._install_log_routing()
        LOGGER.info(
            "local_debug_starting config=%s log_level=%s refresh_seconds=%.3f",
            self._config_path,
            self._log_level,
            self._refresh_seconds,
        )
        self._render_once()
        try:
            self._refresh_task = asyncio.create_task(
                self._refresh_loop(),
                name="multi_agent.local_debug.refresh",
            )
            self._start_keyboard_thread()
            self._orchestrator_start_task = asyncio.create_task(
                self._start_orchestrator(),
                name="multi_agent.local_debug.orchestrator_start",
            )
            await self._command_loop()
        finally:
            await self._shutdown()
            self._restore_log_routing()
            live.__exit__(None, None, None)
            self._live = None

    async def _shutdown(self) -> None:
        self._shutdown_requested.set()
        # Stop orchestrator first so agents cease producing events before the
        # dashboard renderer is torn down (Section 26.4 step ordering).
        if self._orchestrator_start_task is not None and not self._orchestrator_start_task.done():
            self._orchestrator_start_task.cancel()
            await asyncio.gather(self._orchestrator_start_task, return_exceptions=True)
        self._orchestrator_start_task = None
        await self._orchestrator.stop()
        if self._refresh_task is not None:
            self._refresh_task.cancel()
            await asyncio.gather(self._refresh_task, return_exceptions=True)
            self._refresh_task = None
        self._keyboard_stop_event.set()
        if self._keyboard_thread is not None:
            self._keyboard_thread.join(timeout=2.0)
            self._keyboard_thread = None
