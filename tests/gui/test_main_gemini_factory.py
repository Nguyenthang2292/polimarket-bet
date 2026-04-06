from __future__ import annotations

import src.gui.__main__ as gui_main
from src.enrichment.rotating_gemini_client import RotatingGeminiClient


def test_build_rotating_gemini_client_uses_all_configured_keys(monkeypatch) -> None:
    captured: dict[str, str] = {}

    def _fake_from_key_string(cls, key_string: str, model: str = "auto"):
        captured["key_string"] = key_string
        captured["model"] = model
        return {"client": "rotating"}

    monkeypatch.setattr(
        RotatingGeminiClient,
        "from_key_string",
        classmethod(_fake_from_key_string),
    )

    client = gui_main._build_rotating_gemini_client("key-1,key-2,key-3,key-4", "auto")

    assert client == {"client": "rotating"}
    assert captured == {
        "key_string": "key-1,key-2,key-3,key-4",
        "model": "auto",
    }


def test_build_rotating_gemini_client_returns_none_for_empty_config() -> None:
    assert gui_main._build_rotating_gemini_client("", "auto") is None
