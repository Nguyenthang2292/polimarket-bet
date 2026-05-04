"""Tests for CountdownPrioritizer (Direction B) and AnomalyScorer per-signal + queue deduplication."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.live_trading.countdown_prioritizer import (
    CountdownPrioritizer,
    CountdownTier,
    combined_score,
)
from src.live_trading.anomaly_scorer import AnomalyScorer
from src.live_trading.market_snapshot_store import MarketSnapshot
from src.live_trading.prefilter_queue import AnomalyScore, PrefilterPriorityQueue


# ─── helpers ───

class _FakeMarket:
    def __init__(self, market_id, game_start_time=None, resolve_time=None,
                 implied_prob_yes=0.5, volume=10.0, liquidity=100.0, spread=0.02):
        self.market_id = market_id
        self.game_start_time = game_start_time
        self.resolve_time = resolve_time
        self.implied_prob_yes = implied_prob_yes
        self.volume = volume
        self.liquidity = liquidity
        self.spread = spread


# ═══════════════════════════════════════════════════════════════════════════════
# CountdownPrioritizer tests (Direction B)
# ═══════════════════════════════════════════════════════════════════════════════

class TestCountdownPrioritizerTiers:
    def test_no_game_time_returns_no_game_time(self):
        p = CountdownPrioritizer()
        m = _FakeMarket("m1", game_start_time=None)
        result = p.score(m)
        assert result.tier == CountdownTier.NO_GAME_TIME
        assert result.score == 0.0
        assert result.minutes_until_start is None

    def test_imminent_within_30min(self):
        now = datetime.now(timezone.utc)
        p = CountdownPrioritizer()
        m = _FakeMarket("m1", game_start_time=now + timedelta(minutes=15))
        result = p.score(m, now=now)
        assert result.tier == CountdownTier.IMMINENT
        assert result.score == 1.0

    def test_approaching_30_to_60min(self):
        now = datetime.now(timezone.utc)
        p = CountdownPrioritizer()
        m = _FakeMarket("m1", game_start_time=now + timedelta(minutes=45))
        result = p.score(m, now=now)
        assert result.tier == CountdownTier.APPROACHING
        assert result.score == 0.80

    def test_upcoming_60_to_120min(self):
        now = datetime.now(timezone.utc)
        p = CountdownPrioritizer()
        m = _FakeMarket("m1", game_start_time=now + timedelta(minutes=90))
        result = p.score(m, now=now)
        assert result.tier == CountdownTier.UPCOMING
        assert result.score == 0.50

    def test_distant_beyond_120min(self):
        now = datetime.now(timezone.utc)
        p = CountdownPrioritizer()
        m = _FakeMarket("m1", game_start_time=now + timedelta(hours=5))
        result = p.score(m, now=now)
        assert result.tier == CountdownTier.DISTANT
        assert result.score == 0.10

    def test_live_early_within_one_third_elapsed(self):
        now = datetime.now(timezone.utc)
        gst = now - timedelta(minutes=10)
        resolve = gst + timedelta(hours=2)  # total 120 min, elapsed 10 => fraction=1/12
        p = CountdownPrioritizer()
        m = _FakeMarket("m1", game_start_time=gst, resolve_time=resolve)
        result = p.score(m, now=now)
        assert result.tier == CountdownTier.LIVE_EARLY
        assert result.score == 0.60

    def test_already_started_past_one_third_is_distant(self):
        now = datetime.now(timezone.utc)
        gst = now - timedelta(hours=1)
        resolve = gst + timedelta(hours=2)  # total 120 min, elapsed 60 => fraction=0.5
        p = CountdownPrioritizer()
        m = _FakeMarket("m1", game_start_time=gst, resolve_time=resolve)
        result = p.score(m, now=now)
        assert result.tier == CountdownTier.DISTANT

    def test_exact_boundary_30min_is_imminent(self):
        now = datetime.now(timezone.utc)
        p = CountdownPrioritizer()
        m = _FakeMarket("m1", game_start_time=now + timedelta(minutes=30))
        result = p.score(m, now=now)
        assert result.tier == CountdownTier.IMMINENT

    def test_naive_timezone_handled(self):
        """game_start_time without tzinfo should be treated as UTC."""
        now = datetime.now(timezone.utc)
        gst_naive = (now + timedelta(minutes=20)).replace(tzinfo=None)
        p = CountdownPrioritizer()
        m = _FakeMarket("m1", game_start_time=gst_naive)
        result = p.score(m, now=now)
        assert result.tier == CountdownTier.IMMINENT

    def test_custom_tier_thresholds(self):
        now = datetime.now(timezone.utc)
        p = CountdownPrioritizer(imminent_minutes=10, approaching_minutes=20, upcoming_minutes=40)
        # 15 min => between 10 and 20 => APPROACHING
        m = _FakeMarket("m1", game_start_time=now + timedelta(minutes=15))
        result = p.score(m, now=now)
        assert result.tier == CountdownTier.APPROACHING


class TestCombinedScore:
    def test_pure_countdown_weight_1(self):
        now = datetime.now(timezone.utc)
        m = _FakeMarket("m1", game_start_time=now + timedelta(minutes=10),
                        liquidity=50.0, volume=50.0)
        p = CountdownPrioritizer()
        cp = p.score(m, now=now)
        s = combined_score(m, cp, max_liquidity=100.0, max_volume=100.0, countdown_weight=1.0)
        assert s == cp.score  # purely countdown

    def test_pure_static_weight_0(self):
        now = datetime.now(timezone.utc)
        m = _FakeMarket("m1", game_start_time=now + timedelta(minutes=10),
                        liquidity=100.0, volume=100.0)
        p = CountdownPrioritizer()
        cp = p.score(m, now=now)
        s = combined_score(m, cp, max_liquidity=100.0, max_volume=100.0, countdown_weight=0.0)
        assert abs(s - 1.0) < 0.01  # pure static = (1+1)/2 = 1.0

    def test_zero_liquidity_and_volume_no_division_error(self):
        now = datetime.now(timezone.utc)
        m = _FakeMarket("m1", game_start_time=now + timedelta(minutes=10),
                        liquidity=0.0, volume=0.0)
        p = CountdownPrioritizer()
        cp = p.score(m, now=now)
        s = combined_score(m, cp, max_liquidity=0.0, max_volume=0.0, countdown_weight=0.60)
        assert s >= 0.0  # no crash

    def test_blended_score_ordering(self):
        """IMMINENT low-liquidity market should rank above DISTANT high-liquidity at default weight."""
        now = datetime.now(timezone.utc)
        m_imminent = _FakeMarket("imm", game_start_time=now + timedelta(minutes=10),
                                 liquidity=20.0, volume=5.0)
        m_distant = _FakeMarket("dist", game_start_time=now + timedelta(hours=6),
                                liquidity=200.0, volume=100.0)
        p = CountdownPrioritizer()
        cp_i = p.score(m_imminent, now=now)
        cp_d = p.score(m_distant, now=now)
        s_i = combined_score(m_imminent, cp_i, 200.0, 100.0, 0.60)
        s_d = combined_score(m_distant, cp_d, 200.0, 100.0, 0.60)
        assert s_i > s_d


# ═══════════════════════════════════════════════════════════════════════════════
# AnomalyScorer per-signal tests
# ═══════════════════════════════════════════════════════════════════════════════

class TestAnomalyScorerSignals:
    def _make_snapshot(self, price=0.50, vol=10.0, liq=100.0, spread=0.02, gst=None, offset=0):
        now = datetime.now(timezone.utc) + timedelta(seconds=offset)
        return MarketSnapshot("m", price, vol, liq, spread, gst, now)

    def test_price_delta_max_at_ceiling(self):
        scorer = AnomalyScorer(price_delta_ceiling=0.10)
        now = datetime.now(timezone.utc)
        current = self._make_snapshot(price=0.60)
        history = [self._make_snapshot(price=0.50, offset=-60)]
        result = scorer.compute(current, history, now)
        assert abs(result.price_delta_score - 1.0) < 0.01

    def test_price_delta_zero_when_no_change(self):
        scorer = AnomalyScorer()
        now = datetime.now(timezone.utc)
        current = self._make_snapshot(price=0.50)
        history = [self._make_snapshot(price=0.50, offset=-60)]
        result = scorer.compute(current, history, now)
        assert result.price_delta_score == 0.0

    def test_volume_spike_2x_scores_1(self):
        scorer = AnomalyScorer(volume_spike_factor=1.0)
        now = datetime.now(timezone.utc)
        current = self._make_snapshot(vol=20.0)
        history = [self._make_snapshot(vol=10.0, offset=-60)]
        result = scorer.compute(current, history, now)
        assert abs(result.volume_spike_score - 1.0) < 0.01

    def test_volume_spike_zero_avg_with_current_volume(self):
        scorer = AnomalyScorer()
        now = datetime.now(timezone.utc)
        current = self._make_snapshot(vol=5.0)
        history = [self._make_snapshot(vol=0.0, offset=-60)]
        result = scorer.compute(current, history, now)
        assert result.volume_spike_score == 1.0

    def test_volume_drop_scores_zero_not_negative(self):
        scorer = AnomalyScorer()
        now = datetime.now(timezone.utc)
        current = self._make_snapshot(vol=5.0)
        history = [self._make_snapshot(vol=10.0, offset=-60)]
        result = scorer.compute(current, history, now)
        assert result.volume_spike_score == 0.0
        assert result.total_score >= 0.0

    def test_event_proximity_within_1h(self):
        scorer = AnomalyScorer()
        now = datetime.now(timezone.utc)
        gst = now + timedelta(minutes=30)
        current = self._make_snapshot(gst=gst)
        history = [self._make_snapshot(gst=gst, offset=-60)]
        result = scorer.compute(current, history, now)
        assert result.event_proximity_score > 0.0

    def test_event_proximity_none_game_time(self):
        scorer = AnomalyScorer()
        now = datetime.now(timezone.utc)
        current = self._make_snapshot(gst=None)
        history = [self._make_snapshot(gst=None, offset=-60)]
        result = scorer.compute(current, history, now)
        assert result.event_proximity_score == 0.0

    def test_event_proximity_already_started(self):
        scorer = AnomalyScorer()
        now = datetime.now(timezone.utc)
        gst = now - timedelta(hours=1)
        current = self._make_snapshot(gst=gst)
        history = [self._make_snapshot(gst=gst, offset=-60)]
        result = scorer.compute(current, history, now)
        assert result.event_proximity_score == 0.0

    def test_spread_compression_tighter_spread(self):
        scorer = AnomalyScorer()
        now = datetime.now(timezone.utc)
        current = self._make_snapshot(spread=0.01)
        history = [self._make_snapshot(spread=0.04, offset=-60)]
        result = scorer.compute(current, history, now)
        assert result.spread_compression_score > 0.5

    def test_spread_compression_zero_avg(self):
        scorer = AnomalyScorer()
        now = datetime.now(timezone.utc)
        current = self._make_snapshot(spread=0.01)
        history = [self._make_snapshot(spread=0.0, offset=-60)]
        result = scorer.compute(current, history, now)
        assert result.spread_compression_score == 0.0

    def test_countdown_bonus_increases_total_when_enabled(self):
        now = datetime.now(timezone.utc)
        gst = now + timedelta(minutes=10)
        current = self._make_snapshot(price=0.50, vol=10.0, spread=0.02, gst=gst)
        history = [self._make_snapshot(price=0.50, vol=10.0, spread=0.02, gst=gst, offset=-60)]

        without_bonus = AnomalyScorer().compute(current, history, now)
        with_bonus = AnomalyScorer(countdown_bonus_weight=0.15).compute(current, history, now)

        assert with_bonus.total_score > without_bonus.total_score
        assert "countdown bonus" in with_bonus.reasons


# ═══════════════════════════════════════════════════════════════════════════════
# PrefilterPriorityQueue deduplication test
# ═══════════════════════════════════════════════════════════════════════════════

class TestPrefilterQueueDedup:
    def test_dedup_keeps_highest_score(self):
        q = PrefilterPriorityQueue()
        q.put(AnomalyScore(total_score=0.3, market_id="m1"))
        q.put(AnomalyScore(total_score=0.7, market_id="m1"))  # higher
        q.put(AnomalyScore(total_score=0.5, market_id="m1"))  # lower than 0.7 — should be ignored
        items = q.drain(limit=10)
        m1_items = [i for i in items if i.market_id == "m1"]
        assert len(m1_items) == 1
        assert max(i.total_score for i in m1_items) == 0.7

    def test_drain_returns_correct_order(self):
        q = PrefilterPriorityQueue()
        q.put(AnomalyScore(total_score=0.1, market_id="low"))
        q.put(AnomalyScore(total_score=0.9, market_id="high"))
        q.put(AnomalyScore(total_score=0.5, market_id="mid"))
        items = q.drain(limit=2)
        assert len(items) == 2
        assert items[0].market_id == "high"
        assert items[1].market_id == "mid"

    def test_drain_clears_queue(self):
        q = PrefilterPriorityQueue()
        q.put(AnomalyScore(total_score=0.5, market_id="m1"))
        q.drain(limit=10)
        items = q.drain(limit=10)
        assert len(items) == 0
