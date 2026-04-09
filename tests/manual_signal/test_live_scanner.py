from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.events.schemas import MarketCandidateEvent
from src.manual_signal.live_scanner import LiveBetScanner

_SENTINEL: object = object()


def _make_market(
    market_id: str = "mkt-1",
    question: str = "Will Chiefs beat Ravens?",
    sport: str = "nfl",
    implied_prob_yes: float = 0.72,
    start_hours_ago: float = 2.0,
    end_hours_from_now: float = 1.5,
    liquidity: float = 5000.0,
    game_start_time: "datetime | None" = _SENTINEL,  # type: ignore[assignment]
) -> MarketCandidateEvent:
    now = datetime.now(timezone.utc)
    gst = (
        now - timedelta(hours=start_hours_ago)
        if game_start_time is _SENTINEL
        else game_start_time
    )
    return MarketCandidateEvent(
        market_id=market_id,
        condition_id=f"cond-{market_id}",
        token_yes=f"yes-{market_id}",
        token_no=f"no-{market_id}",
        sport=sport,
        market_question=question,
        spread=0.02,
        liquidity=liquidity,
        volume=10000.0,
        resolve_time=now + timedelta(hours=end_hours_from_now),
        implied_prob_yes=implied_prob_yes,
        game_start_time=gst,
    )


def test_is_binary_two_outcomes() -> None:
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(question="Will Chiefs beat Ravens?")
    assert scanner._is_binary_market(market) is True


def test_is_not_binary_draw_in_question() -> None:
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(question="Will Arsenal vs Chelsea end in a draw?")
    assert scanner._is_binary_market(market) is False


def test_elapsed_60_percent() -> None:
    # NFL duration = 210 min. 2.1h ago = 126 min → 126/210 = 60%.
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(sport="nfl", start_hours_ago=2.1)
    pct = scanner._calculate_elapsed_pct(market)
    assert 0.58 <= pct <= 0.62


def test_elapsed_clamped_to_zero() -> None:
    # start_hours_ago=-1.0 → game_start is 1h in the future → elapsed < 0 → clamped.
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(start_hours_ago=-1.0)
    pct = scanner._calculate_elapsed_pct(market)
    assert pct == 0.0


def test_elapsed_clamped_to_one() -> None:
    # NFL 210 min. Started 5h (300 min) ago → 300/210 = 1.43 → clamped to 1.0.
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(sport="nfl", start_hours_ago=5.0)
    pct = scanner._calculate_elapsed_pct(market)
    assert pct == 1.0


@pytest.mark.asyncio
async def test_scan_returns_binary_markets_above_threshold() -> None:
    # NFL 210 min. 2.5h ago = 150 min → 71.4% — between min=60% and max=80%.
    mock_client = AsyncMock()
    markets = [_make_market(start_hours_ago=2.5, implied_prob_yes=0.72)]
    mock_client.fetch_sports_markets = AsyncMock(return_value=markets)

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results = await scanner.scan(min_elapsed_pct=0.60, min_momentum=0.60)

    assert len(results) == 1
    assert results[0].leading_odds == pytest.approx(0.72)
    assert results[0].elapsed_pct >= 0.60


@pytest.mark.asyncio
async def test_scan_excludes_draw_markets() -> None:
    mock_client = AsyncMock()
    markets = [
        _make_market(
            question="Will Arsenal vs Chelsea end in a draw?",
            implied_prob_yes=0.72,
            start_hours_ago=2.5,
        )
    ]
    mock_client.fetch_sports_markets = AsyncMock(return_value=markets)

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results = await scanner.scan()

    assert results == []


@pytest.mark.asyncio
async def test_scan_results_sorted_by_leading_odds_desc() -> None:
    # NFL 210 min. 2.5h = 150 min → 71.4% — passes defaults (min=20%, max=80%).
    mock_client = AsyncMock()
    markets = [
        _make_market("mkt-1", implied_prob_yes=0.65, start_hours_ago=2.5),
        _make_market("mkt-2", implied_prob_yes=0.79, start_hours_ago=2.5),
        _make_market("mkt-3", implied_prob_yes=0.70, start_hours_ago=2.5),
    ]
    mock_client.fetch_sports_markets = AsyncMock(return_value=markets)

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results = await scanner.scan()

    assert results[0].leading_odds == pytest.approx(0.79)
    assert results[1].leading_odds == pytest.approx(0.70)
    assert results[2].leading_odds == pytest.approx(0.65)


@pytest.mark.asyncio
async def test_scan_with_diagnostics_counts_filters() -> None:
    # NFL 210 min. 2.5h = 71.4% → passes elapsed(60%, 80%). 0.5h = 14.3% → fails min=60%.
    mock_client = AsyncMock()
    markets = [
        _make_market("pass", implied_prob_yes=0.72, start_hours_ago=2.5),
        _make_market("low-momentum", implied_prob_yes=0.55, start_hours_ago=2.5),
        _make_market("too-early", implied_prob_yes=0.80, start_hours_ago=0.5),
        _make_market("draw", question="Will Arsenal vs Chelsea end in a draw?", implied_prob_yes=0.80, start_hours_ago=2.5),
    ]
    mock_client.fetch_sports_markets = AsyncMock(return_value=markets)

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results, diagnostics = await scanner.scan_with_diagnostics(min_elapsed_pct=0.60, min_momentum=0.60)

    assert len(results) == 1
    assert diagnostics["fetched"] == 4
    assert diagnostics["binary"] == 3
    assert diagnostics["elapsed_pass"] == 2
    assert diagnostics["momentum_pass"] == 1
    assert diagnostics["returned"] == 1
    assert diagnostics["fetch_error"] is None


# --- elapsed_pct calculation: formula alignment with TimeChecker ---

def test_elapsed_returns_zero_when_game_start_time_missing() -> None:
    """Markets without gameStartTime return 0.0 — aligned with TimeChecker behavior."""
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(game_start_time=None)
    pct = scanner._calculate_elapsed_pct(market)
    assert pct == 0.0


def test_elapsed_uses_sport_specific_duration() -> None:
    """elapsed% uses sport-specific typical duration as denominator (not a resolve-time window)."""
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    # Soccer: 110 min. Started 55 min ago → 55/110 = 50%.
    market = _make_market(sport="soccer", start_hours_ago=55.0 / 60.0)
    pct = scanner._calculate_elapsed_pct(market)
    assert 0.48 <= pct <= 0.52


def test_elapsed_uses_default_duration_for_unknown_sport() -> None:
    """Unknown sports fall back to the default duration (150 min)."""
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    # 75 min ago, unknown sport (150 min default) → 75/150 = 50%.
    market = _make_market(sport="curling", start_hours_ago=75.0 / 60.0)
    pct = scanner._calculate_elapsed_pct(market)
    assert 0.48 <= pct <= 0.52


def test_elapsed_clamped_to_one_when_past_full_duration() -> None:
    """When now > game_start + typical_duration, elapsed is clamped to 1.0."""
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    # NFL 210 min. Started 240 min (4h) ago → 240/210 = 1.14 → clamped.
    market = _make_market(sport="nfl", start_hours_ago=4.0)
    pct = scanner._calculate_elapsed_pct(market)
    assert pct == 1.0


def test_elapsed_resolve_time_does_not_affect_calculation() -> None:
    """resolve_time has no effect; only game_start_time and sport duration matter."""
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    # Tennis (150 min). Started 75 min ago → 50%, regardless of when market resolves.
    market_near = _make_market(sport="tennis", start_hours_ago=1.25, end_hours_from_now=0.5)
    market_far = _make_market(sport="tennis", start_hours_ago=1.25, end_hours_from_now=48.0)
    pct_near = scanner._calculate_elapsed_pct(market_near)
    pct_far = scanner._calculate_elapsed_pct(market_far)
    assert 0.48 <= pct_near <= 0.52
    assert abs(pct_near - pct_far) < 0.01


@pytest.mark.asyncio
async def test_scan_excludes_market_without_game_start_time() -> None:
    """Markets without gameStartTime yield elapsed=0.0, excluded by any positive min_elapsed."""
    mock_client = AsyncMock()
    market = _make_market("nfl-no-gst", sport="nfl", game_start_time=None,
                          end_hours_from_now=1.0, implied_prob_yes=0.72)
    mock_client.fetch_sports_markets = AsyncMock(return_value=[market])

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results = await scanner.scan(min_elapsed_pct=0.20, min_momentum=0.60)

    assert results == []


@pytest.mark.asyncio
async def test_scan_with_diagnostics_reports_fetch_error() -> None:
    mock_client = AsyncMock()
    mock_client.fetch_sports_markets = AsyncMock(side_effect=RuntimeError("network down"))

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results, diagnostics = await scanner.scan_with_diagnostics()

    assert results == []
    assert diagnostics["fetched"] == 0
    assert diagnostics["fetch_error"] is not None
    assert "network down" in diagnostics["fetch_error"]


# --- Upper-bound filters: too_late and too_certain ---

# --- _strip_team_context ---

def test_strip_team_context_bo_series() -> None:
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    assert scanner._strip_team_context("Power Rangers (BO3) - PREMIER SERIES Group B") == "Power Rangers"


def test_strip_team_context_map_winner() -> None:
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    assert scanner._strip_team_context("Lost Puppies - Map 1 Winner") == "Lost Puppies"


def test_strip_team_context_already_clean() -> None:
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    assert scanner._strip_team_context("BNK FEARX") == "BNK FEARX"


def test_parse_teams_strips_bo_and_competition_context() -> None:
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(question="Nigma Galaxy vs Power Rangers (BO3) - PREMIER SERIES Group B")
    home, away = scanner._parse_teams(market)
    assert home == "Nigma Galaxy"
    assert away == "Power Rangers"


def test_parse_teams_strips_map_winner_suffix() -> None:
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(question="Pixel Lumina vs Lost Puppies - Map 1 Winner")
    home, away = scanner._parse_teams(market)
    assert home == "Pixel Lumina"
    assert away == "Lost Puppies"


@pytest.mark.asyncio
async def test_scan_excludes_single_entity_prediction_markets() -> None:
    """'Will X win the title/finals/award?' markets have no opponent → excluded as no_matchup."""
    # NFL 210 min, 2.5h = 71.4% — passes elapsed(60%, 80%).
    mock_client = AsyncMock()
    markets = [
        _make_market("award", question="Will the Charlotte Hornets win the 2026 NBA Finals?",
                     start_hours_ago=2.5, implied_prob_yes=0.72),
        _make_market("relegation", question="Will Fulham be relegated from the Premier League?",
                     start_hours_ago=2.5, implied_prob_yes=0.72),
        _make_market("matchup", question="Will Chiefs beat Ravens?",
                     start_hours_ago=2.5, implied_prob_yes=0.72),
    ]
    mock_client.fetch_sports_markets = AsyncMock(return_value=markets)

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results, diagnostics = await scanner.scan_with_diagnostics(min_elapsed_pct=0.60, min_momentum=0.60)

    assert len(results) == 1
    assert results[0].home_team == "Chiefs"
    assert diagnostics["no_matchup"] == 2


@pytest.mark.asyncio
async def test_scan_excludes_non_match_winner_submarkets() -> None:
    """Head-to-head sub-markets (map handicap, totals, props) are excluded."""
    # CS2 (150 min). 1.5h = 90 min → 60% — passes min=20%, < max=80%.
    mock_client = AsyncMock()
    markets = [
        _make_market(
            "submarket",
            question="Map Handicap: FaZe (-1.5) vs BIG (+1.5)",
            sport="cs2",
            start_hours_ago=1.5,
            implied_prob_yes=0.58,
        ),
        _make_market(
            "winner",
            question="FaZe vs BIG",
            sport="cs2",
            start_hours_ago=1.5,
            implied_prob_yes=0.58,
        ),
    ]
    mock_client.fetch_sports_markets = AsyncMock(return_value=markets)

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results, diagnostics = await scanner.scan_with_diagnostics(min_elapsed_pct=0.20, min_momentum=0.30)

    assert [candidate.market_id for candidate in results] == ["winner"]
    assert diagnostics["non_match_winner"] == 1
    assert diagnostics["returned"] == 1


@pytest.mark.asyncio
async def test_scan_excludes_games_past_max_elapsed() -> None:
    """elapsed >= max_elapsed_pct (0.80) → game too far along, must be excluded."""
    mock_client = AsyncMock()
    # NFL 210 min. 3h = 180 min → 180/210 = 85.7% >= 80% → too_late.
    market = _make_market(sport="nfl", start_hours_ago=3.0, implied_prob_yes=0.72)
    mock_client.fetch_sports_markets = AsyncMock(return_value=[market])

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results = await scanner.scan(min_elapsed_pct=0.60, min_momentum=0.60)

    assert results == []


@pytest.mark.asyncio
async def test_scan_excludes_near_certain_markets() -> None:
    """leading_odds >= 0.99 → outcome effectively settled, must be excluded."""
    mock_client = AsyncMock()
    # NFL 2.5h = 71.4% — in progress, but odds already at 99%.
    market = _make_market(sport="nfl", start_hours_ago=2.5, implied_prob_yes=0.99)
    mock_client.fetch_sports_markets = AsyncMock(return_value=[market])

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results = await scanner.scan(min_elapsed_pct=0.60, min_momentum=0.60)

    assert results == []


@pytest.mark.asyncio
async def test_scan_excludes_markets_above_max_momentum() -> None:
    """Markets above max_momentum are filtered out, even if they are not near-certain."""
    mock_client = AsyncMock()
    # NFL 2.5h = 71.4% — in progress; odds=0.85 > max_momentum=0.60.
    market = _make_market(sport="nfl", start_hours_ago=2.5, implied_prob_yes=0.85)
    mock_client.fetch_sports_markets = AsyncMock(return_value=[market])

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results, diagnostics = await scanner.scan_with_diagnostics(
        min_elapsed_pct=0.60,
        min_momentum=0.30,
        max_momentum=0.60,
    )

    assert results == []
    assert diagnostics["too_high_momentum"] == 1
    assert diagnostics["momentum_pass"] == 0


@pytest.mark.asyncio
async def test_scan_with_diagnostics_tracks_too_late_and_too_certain() -> None:
    """too_late and too_certain counters are reported correctly in diagnostics."""
    mock_client = AsyncMock()
    markets = [
        # good: NFL 2.5h = 71.4%, 72% odds → PASS
        _make_market("good", sport="nfl", start_hours_ago=2.5, implied_prob_yes=0.72),
        # too_late: NFL 3h = 85.7% >= max_elapsed 80%
        _make_market("late", sport="nfl", start_hours_ago=3.0, implied_prob_yes=0.72),
        # too_certain: NFL 2.5h = 71.4% in progress, but odds already at 99%
        _make_market("certain", sport="nfl", start_hours_ago=2.5, implied_prob_yes=0.99),
    ]
    mock_client.fetch_sports_markets = AsyncMock(return_value=markets)

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results, diagnostics = await scanner.scan_with_diagnostics(min_elapsed_pct=0.60, min_momentum=0.60)

    assert len(results) == 1
    assert diagnostics["too_late"] == 1
    assert diagnostics["too_certain"] == 1
    assert diagnostics["returned"] == 1


@pytest.mark.asyncio
async def test_scan_excludes_stale_match_when_game_started_long_ago() -> None:
    """A game that started 30h ago (well past typical 2.5h tennis) is excluded as too_late."""
    mock_client = AsyncMock()
    market = _make_market(
        market_id="stale-tennis",
        question="Tomas Barrios vs Iker Velasco",
        sport="tennis",
        implied_prob_yes=0.86,
        start_hours_ago=30.0,
        end_hours_from_now=18.0,
    )
    mock_client.fetch_sports_markets = AsyncMock(return_value=[market])

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results, diagnostics = await scanner.scan_with_diagnostics(min_elapsed_pct=0.60, min_momentum=0.60)

    assert results == []
    assert diagnostics["too_late"] == 1
    assert diagnostics["returned"] == 0


@pytest.mark.asyncio
async def test_scan_with_external_live_state_verifier_keeps_only_verified_live_markets() -> None:
    # Tennis (150 min). 1.5h = 90 min → 60% — passes min=60%, < max=80%.
    mock_client = AsyncMock()
    markets = [
        _make_market("live", question="Tomas Barrios vs Iker Velasco", sport="tennis", implied_prob_yes=0.72, start_hours_ago=1.5),
        _make_market("stale", question="Other Player vs Another Player", sport="tennis", implied_prob_yes=0.70, start_hours_ago=1.5),
    ]
    mock_client.fetch_sports_markets = AsyncMock(return_value=markets)

    verifier = MagicMock()
    verifier.provider_name = "stub"
    verifier.filter_live_candidates = AsyncMock(return_value={"live": True, "stale": False})
    verifier.get_last_verification_sources = MagicMock(
        return_value={"live": "gemini_search", "stale": "sportradar"}
    )

    scanner = LiveBetScanner(polymarket_client=mock_client, live_state_verifier=verifier)
    results, diagnostics = await scanner.scan_with_diagnostics(min_elapsed_pct=0.60, min_momentum=0.60)

    assert [candidate.market_id for candidate in results] == ["live"]
    assert diagnostics["external_checked"] == 2
    assert diagnostics["external_live"] == 1
    assert diagnostics["external_not_live"] == 1
    assert diagnostics["external_provider"] == "stub"
    assert diagnostics["external_source_by_market"] == {
        "live": "gemini_search",
        "stale": "sportradar",
    }


@pytest.mark.asyncio
async def test_scan_with_external_live_state_verifier_fails_closed_on_verifier_error() -> None:
    mock_client = AsyncMock()
    market = _make_market("live", question="Tomas Barrios vs Iker Velasco", sport="tennis", implied_prob_yes=0.72, start_hours_ago=1.5)
    mock_client.fetch_sports_markets = AsyncMock(return_value=[market])

    verifier = MagicMock()
    verifier.provider_name = "stub"
    verifier.filter_live_candidates = AsyncMock(side_effect=RuntimeError("sportradar unavailable"))

    scanner = LiveBetScanner(polymarket_client=mock_client, live_state_verifier=verifier)
    results, diagnostics = await scanner.scan_with_diagnostics(min_elapsed_pct=0.60, min_momentum=0.60)

    assert results == []
    assert diagnostics["external_error"] is not None
    assert "sportradar unavailable" in diagnostics["external_error"]


@pytest.mark.asyncio
async def test_scan_requires_external_verification_when_enabled() -> None:
    mock_client = AsyncMock()
    market = _make_market(
        "live",
        question="Tomas Barrios vs Iker Velasco",
        sport="tennis",
        implied_prob_yes=0.72,
        start_hours_ago=1.5,
    )
    mock_client.fetch_sports_markets = AsyncMock(return_value=[market])

    scanner = LiveBetScanner(
        polymarket_client=mock_client,
        require_external_verification=True,
    )
    results, diagnostics = await scanner.scan_with_diagnostics(min_elapsed_pct=0.60, min_momentum=0.60)

    assert results == []
    assert diagnostics["external_error"] is not None
    assert "true live verification is not configured" in diagnostics["external_error"]
