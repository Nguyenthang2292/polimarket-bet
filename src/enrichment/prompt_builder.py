from __future__ import annotations

from typing import Any

from src.events.schemas import MarketCandidateEvent


class MarketPromptBuilder:
    @staticmethod
    def build_search_prompt(
        event: MarketCandidateEvent,
        max_search_results: int = 20,
    ) -> tuple[list[dict[str, str]], dict[str, Any]]:
        resolve_time_iso = event.resolve_time.isoformat()
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a sports betting analyst. Search X and the web for recent news, "
                    "injury updates, and crowd sentiment about this market. Analyze and estimate: "
                    f"agreement_ratio (0-1) relative to market implied YES probability {event.implied_prob_yes:.2%}, "
                    "confidence_score (0-1), and source_quality (0-1)."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Market ID: {event.market_id}\n"
                    f"Condition ID: {event.condition_id}\n"
                    f"Sport/Category: {event.sport}\n"
                    f"Resolves at: {resolve_time_iso}\n\n"
                    "Search for the latest information from X and the web. Provide a detailed narrative analysis."
                ),
            },
        ]

        search_parameters: dict[str, Any] = {
            "mode": "on",
            "sources": [
                {"type": "x"},
                {"type": "web"},
            ],
            "max_search_results": max_search_results,
            "return_citations": True,
        }
        return messages, search_parameters

    @staticmethod
    def build_extraction_prompt(raw_analysis: str) -> list[dict[str, str]]:
        return [
            {
                "role": "system",
                "content": (
                    "Extract structured signal fields from analysis text. "
                    "Return valid JSON only with keys: agreement_ratio, confidence_score, source_quality. "
                    "Each value must be a float in [0, 1]."
                ),
            },
            {
                "role": "user",
                "content": raw_analysis,
            },
        ]
