from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.events.schemas import MarketCandidateEvent

if TYPE_CHECKING:
    from src.enrichment.pytrends_adapter import TrendContext
    from src.enrichment.serp_client import SerpResult

# Giới hạn kích thước narrative để tránh vượt quá context window của Gemini khi
# inject vào synthesis prompt.  8 000 ký tự ≈ ~2 000 token, đủ để Gemini đọc
# đầy đủ nội dung mà không gây lỗi context overflow.
_MAX_NARRATIVE_CHARS = 8_000


class MarketPromptBuilder:
    @staticmethod
    def build_search_prompt(
        event: MarketCandidateEvent,
        max_search_results: int = 20,
    ) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
        # Used by DataGatherer Grok fallback only.
        resolve_time_iso = event.resolve_time.isoformat()
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a sports betting analyst. Search X and the web for recent news, "
                    "injury updates, and crowd sentiment about this market. Analyze and estimate: "
                    f"agreement_ratio (0-1) relative to market implied YES probability {event.implied_prob_yes:.2%}, "
                    "confidence_score (0-1), predicted_yes_probability (0-1), and source_quality (0-1)."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Market ID: {event.market_id}\n"
                    f"Condition ID: {event.condition_id}\n"
                    f"Sport/Category: {event.sport}\n"
                    f"Market question: {event.market_question or 'n/a'}\n"
                    f"Market title: {event.market_title or 'n/a'}\n"
                    f"Event title: {event.event_title or 'n/a'}\n"
                    f"Resolves at: {resolve_time_iso}\n\n"
                    "Search for the latest information from X and the web. Provide a detailed narrative analysis."
                ),
            },
        ]

        # Agent Tools API (replaces deprecated search_parameters on /v1/chat/completions)
        tools: list[dict[str, Any]] = [
            {"type": "web_search"},
            {"type": "x_search"},
        ]
        return messages, tools

    @staticmethod
    def build_gemini_search_prompt(event: MarketCandidateEvent) -> str:
        return (
            "You are a sports betting analyst using Google Search grounding.\n\n"
            f"Market ID: {event.market_id}\n"
            f"Condition ID: {event.condition_id}\n"
            f"Sport/Category: {event.sport}\n"
            f"Market question: {event.market_question or 'n/a'}\n"
            f"Market title: {event.market_title or 'n/a'}\n"
            f"Event title: {event.event_title or 'n/a'}\n"
            f"Resolves at: {event.resolve_time.isoformat()}\n"
            f"Market implied YES probability: {event.implied_prob_yes:.2%} (reference only)\n\n"
            "Use Google Search grounding to find the latest relevant reporting, injury updates, "
            "lineup changes, form, and crowd sentiment about this market. Then produce a concise "
            "but evidence-based narrative analysis focused on whether external evidence supports "
            "or contradicts current market pricing. Do not output JSON."
        )

    @staticmethod
    def build_synthesis_prompt(
        event: MarketCandidateEvent,
        serp_results: list["SerpResult"],
        trend_context: "TrendContext",
        narrative: str | None,
        source_used: str | None = None,
    ) -> str:
        header = (
            "You are a sports betting analyst. Use the provided data to produce a narrative analysis "
            "focused on injury updates, crowd sentiment, and implied probability versus reality.\n\n"
            f"Market ID: {event.market_id}\n"
            f"Condition ID: {event.condition_id}\n"
            f"Sport/Category: {event.sport}\n"
            f"Market question: {event.market_question or 'n/a'}\n"
            f"Market title: {event.market_title or 'n/a'}\n"
            f"Event title: {event.event_title or 'n/a'}\n"
            f"Resolves at: {event.resolve_time.isoformat()}\n"
            f"Market implied YES probability: {event.implied_prob_yes:.2%}"
            " (reference only — do not anchor your probability estimate to this value)\n"
        )

        trend_section = f"Trend context:\n{trend_context.summary}\n"

        if narrative:
            label = "Primary source data (fallback narrative)"
            if source_used == "grok":
                label = "Primary source data (Grok fallback narrative)"
            elif source_used == "gemini_search":
                label = "Primary source data (Gemini Search grounded narrative)"
            body = narrative.strip()
            if len(body) > _MAX_NARRATIVE_CHARS:
                body = body[:_MAX_NARRATIVE_CHARS] + "\n[truncated]"
            source_section = (
                f"{label}:\n"
                f"{body}\n"
            )
        elif serp_results:
            formatted_snippets: list[str] = []
            for index, result in enumerate(serp_results, start=1):
                published = result.published_date or "unknown date"
                formatted_snippets.append(
                    f"[{index}] {result.title} ({result.source}, {published})\n"
                    f"{result.snippet}\n"
                    f"Link: {result.link}"
                )
            source_section = "Primary source data (SerpAPI snippets):\n" + "\n\n".join(formatted_snippets) + "\n"
        else:
            source_section = "Primary source data:\nNo news snippets available. Use only trend context.\n"

        instructions = (
            "\nOutput requirements:\n"
            "1) Summarize the most relevant recent developments.\n"
            "2) Evaluate whether sentiment/news supports or contradicts market pricing.\n"
            "3) Estimate a fair YES probability based solely on evidence. "
            "Do not anchor to or default to the market-implied probability — "
            "if evidence is insufficient to form an independent view, "
            "state low confidence explicitly rather than deferring to the market price.\n"
            "4) Note data quality limitations and uncertainty.\n"
            "5) Keep analysis concise but specific to this market.\n"
        )
        return f"{header}\n{source_section}\n{trend_section}\n{instructions}"

    @staticmethod
    def build_extraction_prompt(raw_analysis: str) -> list[dict[str, str]]:
        return [
            {
                "role": "system",
                "content": (
                    "Extract structured signal fields from analysis text. "
                    "Return valid JSON only with keys: agreement_ratio, confidence_score, "
                    "predicted_yes_probability, source_quality. "
                    "Each value must be a float in [0, 1]."
                ),
            },
            {
                "role": "user",
                "content": raw_analysis,
            },
        ]
