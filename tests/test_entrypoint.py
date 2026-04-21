from __future__ import annotations

import asyncio as py_asyncio
import sys
import types

import pytest

import src.entrypoint as entrypoint


def _patch_asyncio_run(monkeypatch: pytest.MonkeyPatch) -> None:
    def _run(coro):  # noqa: ANN001, ANN202
        loop = py_asyncio.new_event_loop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()

    monkeypatch.setattr(entrypoint.asyncio, "run", _run)


def _install_headless_modules(monkeypatch: pytest.MonkeyPatch, calls: list[str]) -> None:
    wallet_mod = types.ModuleType("src.btc_auto.wallet_copy.headless")
    multi_mod = types.ModuleType("src.btc_auto.multi_agent.headless")

    async def _wcopy_main() -> None:
        calls.append("wcopy")

    async def _multi_main() -> None:
        calls.append("multi_agent")

    wallet_mod.main = _wcopy_main  # type: ignore[attr-defined]
    multi_mod.main = _multi_main  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "src.btc_auto.wallet_copy.headless", wallet_mod)
    monkeypatch.setitem(sys.modules, "src.btc_auto.multi_agent.headless", multi_mod)


def test_run_mode_wcopy_calls_wallet_copy_main(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    _patch_asyncio_run(monkeypatch)
    _install_headless_modules(monkeypatch, calls)
    monkeypatch.setenv("RUN_MODE", "wcopy")

    entrypoint.main()
    assert calls == ["wcopy"]


def test_run_mode_multi_agent_calls_multi_agent_main(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    _patch_asyncio_run(monkeypatch)
    _install_headless_modules(monkeypatch, calls)
    monkeypatch.setenv("RUN_MODE", "multi_agent")

    entrypoint.main()
    assert calls == ["multi_agent"]


def test_run_mode_all_calls_both_coroutines(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    _patch_asyncio_run(monkeypatch)
    _install_headless_modules(monkeypatch, calls)
    monkeypatch.setenv("RUN_MODE", "all")

    entrypoint.main()
    assert sorted(calls) == ["multi_agent", "wcopy"]


def test_run_mode_invalid_raises_value_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RUN_MODE", "invalid")
    with pytest.raises(ValueError, match="Unknown RUN_MODE"):
        entrypoint.main()
