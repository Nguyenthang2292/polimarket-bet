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
            "Ban la chuyen gia quan ly von cuoc the thao. Hay dua ra loi khuyen dat cuoc.\n\n"
            "THONG TIN:\n"
            f"- So du tai khoan hien tai: {balance_usdc:.2f} USDC\n"
            f"- Tin hieu AI du doan {winner_prediction.recommended_team} voi do tin cay {winner_prediction.weighted_score:.0%}\n"
            f"- Do dong thuan nguon: {winner_prediction.sources_agreement}\n"
            f"- I-Ching phan quyet: {iching_verdict} ({iching_interpretation[:220]})\n"
            f"- Buoc Martingale hien tai (so lan stake da leo thang): {martingale_step}\n"
            f"- So lan thua lien tiep thuc su (ke ca STEP_HELD): {consecutive_losses}\n\n"
            "CAC CHIEN LUOC MARTINGALE KHA DUNG:\n"
            "CLASSIC, FIBONACCI, ANTI, DALEMBERT, LABOUCHERE, PAROLI, OSCARS_GRIND\n\n"
            "YEU CAU:\n"
            "1. GOI Y SO TIEN CO BAN cho keo nay (an toan, khong qua 5% bankroll tru khi I-Ching YES va dong thuan cao)\n"
            "2. CHIEN LUOC MARTINGALE PHU HOP NHAT cho tinh huong nay va ly do\n"
            "3. SO TIEN MARTINGALE (de cover cac lenh lo truoc neu co)\n"
            "4. CANH BAO RUI RO neu can\n\n"
            "Format bat buoc:\n"
            "BASE_STAKE: [so USDC]\n"
            "MARTINGALE_STRATEGY: [ten chien luoc]\n"
            "MARTINGALE_STAKE: [so USDC]\n"
            "STRATEGY_RATIONALE: [ly do 2-3 cau]\n"
            'RISK_WARNING: [canh bao hoac "NONE"]\n'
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
