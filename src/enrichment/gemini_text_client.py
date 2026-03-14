from __future__ import annotations

import asyncio
from typing import Any


class GeminiTextClient:
    """Text-only Gemini client with a minimal surface area."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.0-flash",
        client: Any | None = None,
    ):
        self.api_key = api_key
        self.model = model
        self._client = client or self._build_client(api_key)

    @staticmethod
    def _build_client(api_key: str) -> Any:
        try:
            from google import genai
        except ImportError as exc:
            raise ImportError(
                "google-genai package is required for GeminiTextClient",
            ) from exc

        return genai.Client(api_key=api_key)

    async def complete(self, prompt: str) -> str:
        response = await asyncio.to_thread(
            self._client.models.generate_content,
            model=self.model,
            contents=prompt,
        )
        return self._parse_response(response)

    def _parse_response(self, response: Any) -> str:
        text = getattr(response, "text", None)
        if isinstance(text, str) and text.strip():
            return text.strip()

        candidates = getattr(response, "candidates", None)
        if isinstance(candidates, list):
            parts: list[str] = []
            for candidate in candidates:
                content = getattr(candidate, "content", None)
                candidate_parts = getattr(content, "parts", None)
                if not isinstance(candidate_parts, list):
                    continue
                for part in candidate_parts:
                    part_text = getattr(part, "text", None)
                    if isinstance(part_text, str) and part_text.strip():
                        parts.append(part_text.strip())
            if parts:
                return "\n".join(parts)

        raise ValueError("Gemini response does not contain text content")
