from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from typing import Callable

from .models import WalletProfile


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


DISQUALIFY_RULES: list[tuple[str, Callable[[WalletProfile], bool]]] = [
    ("history_too_short", lambda profile: int(profile.total_trades) < 30),
    (
        "inactive_30d",
        lambda profile: (utc_now() - profile.last_active_at).days > 30,
    ),
    ("single_market", lambda profile: int(profile.market_diversity) < 5),
    ("win_rate_too_low", lambda profile: float(profile.win_rate) < 0.55),
    ("roi_negative_7d", lambda profile: float(profile.roi_7d) < 0.0),
    (
        "roi_negative_medium",
        lambda profile: float(profile.roi_30d) < 0.0 and float(profile.roi_90d) < 0.0,
    ),
    ("roi_30d_severe", lambda profile: float(profile.roi_30d) < -0.5),
]


def _consistency_score(profile: WalletProfile) -> float:
    days_since_first = max((utc_now() - profile.first_seen_at).days, 1)
    active_ratio = min(float(profile.total_trades) / max(days_since_first, 1) / 2.0, 1.0)
    return max(0.0, min(active_ratio, 1.0))


def score_wallet(profile: WalletProfile) -> float:
    win_score = max(0.0, min(float(profile.win_rate), 1.0))
    roi_combined = (
        float(profile.roi_90d) * 0.5
        + float(profile.roi_30d) * 0.3
        + float(profile.roi_7d) * 0.2
    )
    roi_score = max(0.0, min(roi_combined / 2.0, 1.0))
    sharpe_score = max(0.0, min(float(profile.sharpe_ratio) / 3.0, 1.0))
    consistency = _consistency_score(profile)
    diversity_score = max(0.0, min(float(profile.market_diversity) / 30.0, 1.0))

    raw = (
        0.35 * win_score
        + 0.25 * roi_score
        + 0.20 * sharpe_score
        + 0.10 * consistency
        + 0.10 * diversity_score
    )
    return round(raw * 100.0, 2)


def check_disqualified(profile: WalletProfile) -> tuple[bool, str | None]:
    for reason, rule in DISQUALIFY_RULES:
        if rule(profile):
            return True, reason
    return False, None


class WalletPerformanceScorer:
    def score_profile(self, profile: WalletProfile) -> WalletProfile:
        disqualified, reason = check_disqualified(profile)
        if disqualified:
            return replace(
                profile,
                score=0.0,
                is_disqualified=True,
                disqualify_reason=reason,
                is_tracked="FALSE",
            )
        return replace(
            profile,
            score=score_wallet(profile),
            is_disqualified=False,
            disqualify_reason=None,
        )

    def rank_and_select(
        self,
        profiles: list[WalletProfile],
        *,
        min_score_to_track: float,
        track_top_n: int,
    ) -> list[WalletProfile]:
        scored = [self.score_profile(profile) for profile in profiles]
        eligible = [
            profile
            for profile in scored
            if (not profile.is_disqualified) and float(profile.score) >= float(min_score_to_track)
        ]
        eligible = sorted(eligible, key=lambda profile: (-float(profile.score), profile.address))
        tracked_addresses = {profile.address for profile in eligible[: max(int(track_top_n), 0)]}

        result: list[WalletProfile] = []
        for profile in scored:
            track_flag = "TRUE" if profile.address in tracked_addresses else "FALSE"
            result.append(replace(profile, is_tracked=track_flag))
        return result
