from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.enrichment.gemini_text_client import GeminiTextClient


@dataclass
class _Part:
    text: str


@dataclass
class _Content:
    parts: list[_Part]


@dataclass
class _Candidate:
    content: _Content


@dataclass
class _Response:
    text: str | None = None
    candidates: list[_Candidate] | None = None


class _FakeModels:
    def __init__(self, response: _Response):
        self.response = response
        self.called_with: dict[str, str] = {}

    def generate_content(self, *, model: str, contents: str) -> _Response:
        self.called_with = {"model": model, "contents": contents}
        return self.response


class _FakeClient:
    def __init__(self, response: _Response):
        self.models = _FakeModels(response=response)


@pytest.mark.asyncio
async def test_complete_returns_response_text() -> None:
    fake_client = _FakeClient(_Response(text="  hello world  "))
    client = GeminiTextClient(api_key="k", model="gemini-2.0-flash", client=fake_client)

    output = await client.complete("prompt")

    assert output == "hello world"
    assert fake_client.models.called_with == {
        "model": "gemini-2.0-flash",
        "contents": "prompt",
    }


def test_parse_response_falls_back_to_candidate_parts() -> None:
    fake_response = _Response(
        text=None,
        candidates=[_Candidate(content=_Content(parts=[_Part(text="a"), _Part(text="b")]))],
    )
    client = GeminiTextClient(api_key="k", client=_FakeClient(_Response(text="unused")))

    output = client._parse_response(fake_response)

    assert output == "a\nb"


def test_parse_response_raises_when_no_text_found() -> None:
    client = GeminiTextClient(api_key="k", client=_FakeClient(_Response(text="unused")))
    with pytest.raises(ValueError, match="does not contain text"):
        client._parse_response(_Response(text=None, candidates=[]))
