from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from typing import Any
from unittest.mock import MagicMock

from PIL import Image

import src.utils.gemini_vision_client as gemini_vision_module
from src.utils.gemini_vision_client import GeminiVisionClient


class _FakeModels:
    def __init__(self, response: object) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def generate_content(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        return self.response

    def list(self) -> list[object]:
        return []


class _FakeClient:
    def __init__(self, response: object) -> None:
        self.models = _FakeModels(response)


class GeminiVisionClientTests(unittest.TestCase):
    def test_extract_hexagram_table_sends_image_and_prompt(self) -> None:
        response = MagicMock()
        response.text = "  # Fixed table  \n"
        client = _FakeClient(response)
        vision = GeminiVisionClient(api_key="test-key", model="gemini-3.1-pro-preview", client=client)

        with TemporaryDirectory() as tmp:
            image_path = Path(tmp) / "page.png"
            Image.new("RGB", (4, 4), "white").save(image_path)
            result = vision.extract_hexagram_table(Image.open(image_path))

        self.assertEqual(result, "# Fixed table")
        self.assertEqual(len(client.models.calls), 1)
        call = client.models.calls[0]
        self.assertEqual(call["model"], "gemini-3.1-pro-preview")
        contents = call["contents"]
        self.assertIsInstance(contents, list)
        self.assertGreaterEqual(len(contents), 2)
        self.assertIsInstance(contents[0], str)
        self.assertIn("Lục Hào", contents[0])
        self.assertEqual(getattr(contents[1], "inline_data").mime_type, "image/png")

    def test_extract_hexagram_table_uses_candidate_text_when_response_text_is_missing(self) -> None:
        part = MagicMock()
        part.text = "  ## Quẻ đã sửa  "
        content = MagicMock()
        content.parts = [part]
        candidate = MagicMock()
        candidate.content = content
        response = MagicMock()
        response.text = None
        response.candidates = [candidate]
        client = _FakeClient(response)
        vision = GeminiVisionClient(api_key="test-key", model="gemini-3.1-pro-preview", client=client)

        with TemporaryDirectory() as tmp:
            image_path = Path(tmp) / "page.png"
            Image.new("RGB", (4, 4), "white").save(image_path)
            result = vision.extract_hexagram_table(Image.open(image_path))

        self.assertEqual(result, "## Quẻ đã sửa")

    def test_extract_full_page_uses_full_page_prompt(self) -> None:
        response = MagicMock()
        response.text = "## Full page markdown"
        client = _FakeClient(response)
        vision = GeminiVisionClient(api_key="test-key", model="gemini-3.1-pro-preview", client=client)

        with TemporaryDirectory() as tmp:
            image_path = Path(tmp) / "page.png"
            Image.new("RGB", (4, 4), "white").save(image_path)
            result = vision.extract_full_page(Image.open(image_path))

        self.assertEqual(result, "## Full page markdown")
        self.assertEqual(len(client.models.calls), 1)
        call = client.models.calls[0]
        contents = call["contents"]
        self.assertIsInstance(contents, list)
        self.assertGreaterEqual(len(contents), 2)
        self.assertEqual(contents[0], gemini_vision_module._FULL_PAGE_PROMPT)
        self.assertNotEqual(contents[0], gemini_vision_module._HEXAGRAM_PROMPT)


if __name__ == "__main__":
    unittest.main()
