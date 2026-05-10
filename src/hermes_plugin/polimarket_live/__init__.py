from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path


_ALLOWED_COMMANDS = {
    "status",
    "balance",
    "scan_now",
    "provider_reset",
    "prefilter",
    "take_profit",
    "tp",
    "order_cap",
}
_ALIASES = {"tp": "take_profit"}
_USAGE = (
    "[LIVE-BOT] Commands: /live status, /live balance, /live scan_now, "
    "/live provider_reset [all|grok|gemini], /live prefilter [on|off], "
    "/live take_profit [on|off], /live order_cap [amount]"
)


def _app_dir() -> Path:
    return Path(os.getenv("POLIMARKET_APP_DIR", "/opt/polimarket-bet")).expanduser()


def _app_python(app_dir: Path) -> str:
    return os.getenv("POLIMARKET_APP_PYTHON", str(app_dir / ".venv" / "bin" / "python"))


def _handle_live(raw_args: str) -> str:
    try:
        parts = shlex.split(raw_args or "")
    except ValueError as exc:
        return f"[LIVE-BOT] Invalid arguments: {exc}\n{_USAGE}"

    if not parts or parts[0] in {"help", "-h", "--help"}:
        return _USAGE

    command = _ALIASES.get(parts[0], parts[0])
    if command not in _ALLOWED_COMMANDS:
        return f"[LIVE-BOT] Unknown command: {parts[0]}\n{_USAGE}"

    app_dir = _app_dir()
    script = app_dir / "src" / "hermes_skill" / "polymarket_bot_manager" / "scripts" / "livectl.py"
    if not script.exists():
        return f"[LIVE-BOT] livectl.py not found at {script}"

    timeout = float(os.getenv("HERMES_LIVE_COMMAND_TIMEOUT_SEC", "15"))
    argv = [_app_python(app_dir), str(script), command, *parts[1:]]
    env = os.environ.copy()
    env.setdefault("POLIMARKET_APP_DIR", str(app_dir))

    try:
        proc = subprocess.run(
            argv,
            cwd=str(app_dir),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "[LIVE-BOT] live command timed out"
    except Exception as exc:
        return f"[LIVE-BOT] live command failed: {exc}"

    output = (proc.stdout or proc.stderr or "").strip()
    if output:
        return output
    if proc.returncode == 0:
        return "[LIVE-BOT] Command completed with no output."
    return f"[LIVE-BOT] Command failed with exit code {proc.returncode}."


def register(ctx) -> None:  # noqa: ANN001
    ctx.register_command(
        "live",
        _handle_live,
        description="Control Polimarket live_trading runtime",
        args_hint="[status|balance|scan_now|provider_reset|prefilter|take_profit|order_cap] ...",
    )
