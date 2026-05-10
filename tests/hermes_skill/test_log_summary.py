from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def _load_log_summary():
    path = Path("src/hermes_skill/polymarket_bot_manager/scripts/log_summary.py").resolve()
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location("log_summary_test", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_immediate_alert_formats_key_fields() -> None:
    module = _load_log_summary()
    line = (
        "May 10 07:08:47 host live-headless[123]: 07:08:47 ERROR "
        "src.execution.worker order_execution_failed market_name=T1 vs Dplus KIA side=NO "
        "price=0.8400 stake=$1.00 required_stake=$4.20 summary=stake below minimum tradable size"
    )

    text = module.format_immediate_alert("live_trading", [line])

    assert "[LIVE_TRADING] ERROR" in text
    assert "Market: T1 vs Dplus KIA" in text
    assert "Stake: $1.00" in text
    assert "Required: $4.20" in text
    assert "journalctl" not in text


def test_warning_digest_groups_noisy_lines() -> None:
    module = _load_log_summary()
    module._DIGEST_COUNTS.clear()
    module._DIGEST_EXAMPLES.clear()

    module._record_digest("live_trading", "WARNING stake below minimum tradable size stake=$1 required_stake=$4.2")
    module._record_digest("live_trading", "WARNING stake below minimum tradable size stake=$1 required_stake=$4.2")
    module._record_digest("live_trading", "INFO google_genai.models AFC is enabled with max remote calls: 10")

    lines = module._format_digest_lines()

    assert lines == [
        "Top warning issues:",
        "1. live_trading: stake below minimum tradable size - 2x",
    ]


def test_summary_keeps_journal_section_count_only(monkeypatch) -> None:
    module = _load_log_summary()
    module._DIGEST_COUNTS.clear()
    module._DIGEST_EXAMPLES.clear()

    monkeypatch.setattr(module, "_get_state", lambda _service: "active")
    monkeypatch.setattr(
        module,
        "_warning_lines",
        lambda _service, minutes: ["May 10 host svc[1]: WARNING very long raw journal line"],
    )

    text = module.build_summary()

    assert "1 warnings" in text
    assert "very long raw journal line" not in text
