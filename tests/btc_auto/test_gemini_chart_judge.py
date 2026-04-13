from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from src.btc_auto.gemini_chart_judge import GeminiChartJudge


def test_parse_json_accepts_fenced_json() -> None:
    payload = GeminiChartJudge._parse_json(
        """```json
{"direction":"UP","confidence":0.81,"reason":"bullish continuation"}
```"""
    )

    assert payload["direction"] == "UP"
    assert payload["confidence"] == 0.81


def test_parse_json_extracts_embedded_object() -> None:
    payload = GeminiChartJudge._parse_json(
        'Here is the answer: {"direction":"DOWN","confidence":0.74,"reason":"bearish rejection"}'
    )

    assert payload["direction"] == "DOWN"
    assert payload["confidence"] == 0.74


def test_parse_json_rejects_non_json_text() -> None:
    with pytest.raises(ValueError):
        GeminiChartJudge._parse_json("direction=UP confidence=0.9")


def test_auto_model_falls_back_to_image_safe_model() -> None:
    judge = GeminiChartJudge(api_key="k", model="auto", client=object())
    assert judge._model == "gemini-2.5-flash"


def test_parse_json_rejects_non_object_payload() -> None:
    with pytest.raises(ValueError, match="must be a JSON object"):
        GeminiChartJudge._parse_json('["UP", 0.5, "reason"]')


def test_read_response_text_uses_text_field_when_available() -> None:
    response = SimpleNamespace(text=' {"ok": true} ')
    assert GeminiChartJudge._read_response_text(response) == '{"ok": true}'


def test_read_response_text_falls_back_to_candidate_parts() -> None:
    response = SimpleNamespace(
        text=None,
        candidates=[
            SimpleNamespace(
                content=SimpleNamespace(
                    parts=[
                        SimpleNamespace(text="line-1"),
                        SimpleNamespace(text=""),
                        SimpleNamespace(text="line-2"),
                    ]
                )
            )
        ],
    )

    assert GeminiChartJudge._read_response_text(response) == "line-1\nline-2"


def test_read_response_text_raises_when_no_text_present() -> None:
    with pytest.raises(ValueError, match="does not contain text"):
        GeminiChartJudge._read_response_text(SimpleNamespace(text=None, candidates=[]))


def test_judge_image_happy_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    image_path = tmp_path / "chart.png"
    image_path.write_bytes(b"png")
    response = SimpleNamespace(text='{"direction":"up","confidence":0.87,"reason":"trend strong"}')

    class _FakeModels:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def generate_content(self, *, model: str, contents: list[object]) -> object:
            self.calls.append({"model": model, "contents": contents})
            return response

    models = _FakeModels()
    client = SimpleNamespace(models=models)
    monkeypatch.setattr(GeminiChartJudge, "_build_image_part", staticmethod(lambda _path: "IMAGE_PART"))

    judge = GeminiChartJudge(api_key="k", model="gemini-2.5-flash", client=client)
    result = judge.judge_image(image_path)

    assert result.direction == "UP"
    assert result.confidence == pytest.approx(0.87)
    assert result.reason == "trend strong"
    assert len(models.calls) == 1
    assert models.calls[0]["model"] == "gemini-2.5-flash"


@pytest.mark.parametrize(
    "payload,error_text",
    [
        ('{"direction":"SIDEWAYS","confidence":0.8,"reason":"x"}', "direction is invalid"),
        ('{"direction":"UP","confidence":"abc","reason":"x"}', "confidence is invalid"),
        ('{"direction":"UP","confidence":1.1,"reason":"x"}', r"outside \[0,1\]"),
    ],
)
def test_judge_image_rejects_invalid_payloads(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    payload: str,
    error_text: str,
) -> None:
    image_path = tmp_path / "chart.png"
    image_path.write_bytes(b"png")
    monkeypatch.setattr(GeminiChartJudge, "_build_image_part", staticmethod(lambda _path: "IMAGE_PART"))
    judge = GeminiChartJudge(
        api_key="k",
        model="gemini-2.5-flash",
        client=SimpleNamespace(models=SimpleNamespace(generate_content=lambda **_kwargs: SimpleNamespace(text=payload))),
    )

    with pytest.raises(ValueError, match=error_text):
        judge.judge_image(image_path)
