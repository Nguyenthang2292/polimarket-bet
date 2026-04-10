from __future__ import annotations

import re

from src.enrichment.gemini_text_client import GeminiTextClient
from src.manual_signal.models import ManualSizingAdvice, WinnerPrediction

_STRATEGIES = frozenset(
    {
        "CLASSIC",
        "FIBONACCI",
        "ANTI",
        "DALEMBERT",
        "LABOUCHERE",
        "PAROLI",
        "OSCARS_GRIND",
    }
)


def _extract_prefixed_value(text: str, prefix: str) -> str | None:
    for line in text.splitlines():
        candidate = line.strip()
        if not candidate:
            continue
        if candidate.upper().startswith(prefix):
            _, _, value = candidate.partition(":")
            value = value.strip()
            return value or None
    return None


def _parse_float(value: str | None, fallback: float) -> float:
    if value is None:
        return fallback
    match = re.search(r"-?\d+(?:\.\d+)?", value)
    if match is None:
        return fallback
    return float(match.group(0))


class GeminiSizingAdvisor:
    def __init__(self, gemini_client: GeminiTextClient | None) -> None:
        self._client = gemini_client

    async def advise(
        self,
        *,
        balance_usdc: float,
        winner_prediction: WinnerPrediction,
        iching_verdict: str,
        iching_interpretation: str,
        martingale_step: int,
        consecutive_losses: int,
    ) -> ManualSizingAdvice:
        default_base = max(0.0, round(balance_usdc * 0.01, 2))
        if self._client is None:
            return ManualSizingAdvice(
                balance_usdc=balance_usdc,
                base_stake=default_base,
                martingale_strategy="CLASSIC",
                martingale_stake=default_base,
                martingale_step=martingale_step,
                strategy_rationale="Gemini sizing unavailable; fallback to conservative 1% stake.",
                risk_warning="Gemini sizing advisor unavailable.",
            )

        prompt = (
            "Bạn là chuyên gia quản lý vốn cược thể thao. Hãy đưa ra lời khuyên đặt cược.\n\n"
            "THÔNG TIN:\n"
            f"- Số dư tài khoản hiện tại: {balance_usdc:.2f} USDC\n"
            f"- Tín hiệu AI dự đoán {winner_prediction.recommended_team} với độ tin cậy {winner_prediction.weighted_score:.0%}\n"
            f"- Độ đồng thuận nguồn: {winner_prediction.sources_agreement}\n"
            f"- I-Ching phán quyết: {iching_verdict} ({iching_interpretation[:220]})\n"
            f"- Bước Martingale hiện tại (số lần stake đã leo thang): {martingale_step}\n"
            f"- Số lần thua liên tiếp thực sự (kể cả STEP_HELD): {consecutive_losses}\n\n"
            "CÁC CHIẾN LƯỢC MARTINGALE KHẢ DỤNG:\n"
            "CLASSIC, FIBONACCI, ANTI, DALEMBERT, LABOUCHERE, PAROLI, OSCARS_GRIND\n\n"
            "YÊU CẦU:\n"
            "1. GỢI Ý SỐ TIỀN CƠ BẢN cho kèo này (an toàn, không quá 5% bankroll trừ khi I-Ching YES và đồng thuận cao)\n"
            "2. CHIẾN LƯỢC MARTINGALE PHÙ HỢP NHẤT cho tình huống này và lý do\n"
            "3. SỐ TIỀN MARTINGALE (để cover các lệnh lỗ trước nếu có)\n"
            "4. CẢNH BÁO RỦI RO nếu cần\n\n"
            "Format bắt buộc:\n"
            "BASE_STAKE: [số USDC]\n"
            "MARTINGALE_STRATEGY: [tên chiến lược]\n"
            "MARTINGALE_STAKE: [số USDC]\n"
            "STRATEGY_RATIONALE: [lý do 2-3 câu]\n"
            'RISK_WARNING: [cảnh báo hoặc "NONE"]\n'
        )

        try:
            raw = await self._client.complete(prompt)
        except Exception as exc:
            return ManualSizingAdvice(
                balance_usdc=balance_usdc,
                base_stake=default_base,
                martingale_strategy="CLASSIC",
                martingale_stake=default_base,
                martingale_step=martingale_step,
                strategy_rationale="Gemini sizing failed; fallback to conservative 1% stake.",
                risk_warning=f"{type(exc).__name__}: {exc}",
            )

        base_stake = _parse_float(_extract_prefixed_value(raw, "BASE_STAKE"), default_base)
        martingale_stake = _parse_float(_extract_prefixed_value(raw, "MARTINGALE_STAKE"), base_stake)
        strategy = str(_extract_prefixed_value(raw, "MARTINGALE_STRATEGY") or "CLASSIC").upper()
        if strategy not in _STRATEGIES:
            strategy = "CLASSIC"
        rationale = str(_extract_prefixed_value(raw, "STRATEGY_RATIONALE") or raw[:600]).strip()
        warning = str(_extract_prefixed_value(raw, "RISK_WARNING") or "").strip()
        if warning.upper() in {"", "NONE"}:
            warning = ""

        base_stake = max(0.0, min(base_stake, balance_usdc if balance_usdc > 0 else base_stake))
        martingale_stake = max(base_stake, martingale_stake)
        if balance_usdc > 0:
            martingale_stake = min(martingale_stake, balance_usdc)

        return ManualSizingAdvice(
            balance_usdc=max(0.0, balance_usdc),
            base_stake=base_stake,
            martingale_strategy=strategy,
            martingale_stake=martingale_stake,
            martingale_step=martingale_step,
            strategy_rationale=rationale,
            risk_warning=warning or None,
        )
