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
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(start_hours_ago=6.0, end_hours_from_now=4.0)
    pct = scanner._calculate_elapsed_pct(market)
    assert 0.58 <= pct <= 0.62


def test_elapsed_clamped_to_zero() -> None:
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(start_hours_ago=-1.0, end_hours_from_now=5.0)
    pct = scanner._calculate_elapsed_pct(market)
    assert pct == 0.0


def test_elapsed_clamped_to_one() -> None:
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(start_hours_ago=5.0, end_hours_from_now=-1.0)
    pct = scanner._calculate_elapsed_pct(market)
    assert pct == 1.0


@pytest.mark.asyncio
async def test_scan_returns_binary_markets_above_threshold() -> None:
    mock_client = AsyncMock()
    markets = [_make_market(start_hours_ago=7.0, end_hours_from_now=3.0, implied_prob_yes=0.72)]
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
            start_hours_ago=7.0,
            end_hours_from_now=3.0,
        )
    ]
    mock_client.fetch_sports_markets = AsyncMock(return_value=markets)

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results = await scanner.scan()

    assert results == []


@pytest.mark.asyncio
async def test_scan_results_sorted_by_leading_odds_desc() -> None:
    mock_client = AsyncMock()
    markets = [
        _make_market("mkt-1", implied_prob_yes=0.65, start_hours_ago=7.0, end_hours_from_now=3.0),
        _make_market("mkt-2", implied_prob_yes=0.80, start_hours_ago=7.0, end_hours_from_now=3.0),
        _make_market("mkt-3", implied_prob_yes=0.70, start_hours_ago=7.0, end_hours_from_now=3.0),
    ]
    mock_client.fetch_sports_markets = AsyncMock(return_value=markets)

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results = await scanner.scan()

    assert results[0].leading_odds == pytest.approx(0.80)
    assert results[1].leading_odds == pytest.approx(0.70)
    assert results[2].leading_odds == pytest.approx(0.65)


@pytest.mark.asyncio
async def test_scan_with_diagnostics_counts_filters() -> None:
    mock_client = AsyncMock()
    markets = [
        _make_market("pass", implied_prob_yes=0.72, start_hours_ago=7.0, end_hours_from_now=3.0),
        _make_market("low-momentum", implied_prob_yes=0.55, start_hours_ago=7.0, end_hours_from_now=3.0),
        _make_market("too-early", implied_prob_yes=0.80, start_hours_ago=1.0, end_hours_from_now=9.0),
        _make_market("draw", question="Will Arsenal vs Chelsea end in a draw?", implied_prob_yes=0.80, start_hours_ago=7.0, end_hours_from_now=3.0),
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


# --- Fallback duration-per-sport (Option B) ---

def test_fallback_nfl_resolves_3h30_before_end() -> None:
    """NFL typical duration 3.5h: game started 2h ago means resolve_time is 1.5h away."""
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(sport="nfl", start_hours_ago=2.0, end_hours_from_now=1.5, game_start_time=None)
    pct = scanner._calculate_elapsed_pct(market)
    # start = resolve - 3.5h = (now+1.5h) - 3.5h = now - 2h  → elapsed=2h, total=3.5h ≈ 0.57
    assert 0.54 <= pct <= 0.60


def test_fallback_soccer_resolves_0h_before_end() -> None:
    """Soccer typical 2h: if game ends in 0.5h → started 1.5h ago → elapsed=1.5/2=0.75."""
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(sport="soccer", game_start_time=None, end_hours_from_now=0.5)
    pct = scanner._calculate_elapsed_pct(market)
    assert 0.70 <= pct <= 0.80


def test_fallback_unknown_sport_uses_default_duration() -> None:
    """Unknown sport falls back to a default duration (2.5h)."""
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(sport="curling", game_start_time=None, end_hours_from_now=1.0)
    pct = scanner._calculate_elapsed_pct(market)
    # default 2.5h: started 1.5h ago → 1.5/2.5 = 0.60
    assert 0.55 <= pct <= 0.65


def test_fallback_returns_zero_when_game_not_started_yet() -> None:
    """If estimated start is in the future, elapsed = 0.0."""
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    # NFL 3.5h duration, resolve is 4h away → estimated start = now+0.5h (future)
    market = _make_market(sport="nfl", game_start_time=None, end_hours_from_now=4.0)
    pct = scanner._calculate_elapsed_pct(market)
    assert pct == 0.0


def test_fallback_returns_one_when_past_end() -> None:
    """If now > resolve_time, elapsed = 1.0."""
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(sport="nfl", game_start_time=None, end_hours_from_now=-0.5)
    pct = scanner._calculate_elapsed_pct(market)
    assert pct == 1.0


def test_elapsed_caps_live_window_when_resolve_time_is_far_after_match() -> None:
    """Use a sport-based live window when Gamma endDate settles long after the game should be over."""
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(
        sport="tennis",
        start_hours_ago=8.0,
        end_hours_from_now=18.0,
        implied_prob_yes=0.72,
    )

    pct = scanner._calculate_elapsed_pct(market)

    # Tennis max live window = 2.5h * 4 = 10h, so 8h elapsed => 80%
    assert 0.75 <= pct <= 0.85


@pytest.mark.asyncio
async def test_scan_includes_market_without_game_start_time_via_fallback() -> None:
    """Markets without gameStartTime are still included if fallback elapsed passes filter."""
    mock_client = AsyncMock()
    # NFL 3.5h game, ends in 1h → started ~2.5h ago → elapsed=2.5/3.5≈71% → PASS 60%
    market = _make_market("nfl-no-gst", sport="nfl", game_start_time=None,
                          end_hours_from_now=1.0, implied_prob_yes=0.72)
    mock_client.fetch_sports_markets = AsyncMock(return_value=[market])

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results = await scanner.scan(min_elapsed_pct=0.60, min_momentum=0.60)

    assert len(results) == 1
    assert results[0].elapsed_pct >= 0.60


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
    mock_client = AsyncMock()
    markets = [
        _make_market("award", question="Will the Charlotte Hornets win the 2026 NBA Finals?",
                     start_hours_ago=7.0, end_hours_from_now=3.0, implied_prob_yes=0.72),
        _make_market("relegation", question="Will Fulham be relegated from the Premier League?",
                     start_hours_ago=7.0, end_hours_from_now=3.0, implied_prob_yes=0.72),
        _make_market("matchup", question="Will Chiefs beat Ravens?",
                     start_hours_ago=7.0, end_hours_from_now=3.0, implied_prob_yes=0.72),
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
    mock_client = AsyncMock()
    markets = [
        _make_market(
            "submarket",
            question="Map Handicap: FaZe (-1.5) vs BIG (+1.5)",
            sport="cs2",
            start_hours_ago=2.0,
            end_hours_from_now=2.0,
            implied_prob_yes=0.58,
        ),
        _make_market(
            "winner",
            question="FaZe vs BIG",
            sport="cs2",
            start_hours_ago=2.0,
            end_hours_from_now=2.0,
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
async def test_scan_excludes_games_past_resolve_time() -> None:
    """elapsed >= max_elapsed_pct (default 0.99) → game already ended, must be excluded."""
    mock_client = AsyncMock()
    # end_hours_from_now=-0.5 → elapsed clamped to 1.0 (past resolve time)
    market = _make_market(start_hours_ago=3.0, end_hours_from_now=-0.5, implied_prob_yes=0.72)
    mock_client.fetch_sports_markets = AsyncMock(return_value=[market])

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results = await scanner.scan(min_elapsed_pct=0.60, min_momentum=0.60)

    assert results == []


@pytest.mark.asyncio
async def test_scan_excludes_near_certain_markets() -> None:
    """leading_odds >= 0.99 → outcome effectively settled (e.g. clinched title), must be excluded."""
    mock_client = AsyncMock()
    # Game still in progress (70% elapsed) but odds are 100% → already known winner
    market = _make_market(start_hours_ago=7.0, end_hours_from_now=3.0, implied_prob_yes=0.99)
    mock_client.fetch_sports_markets = AsyncMock(return_value=[market])

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results = await scanner.scan(min_elapsed_pct=0.60, min_momentum=0.60)

    assert results == []


@pytest.mark.asyncio
async def test_scan_excludes_markets_above_max_momentum() -> None:
    """Markets above max_momentum are filtered out, even if they are not near-certain."""
    mock_client = AsyncMock()
    market = _make_market(start_hours_ago=7.0, end_hours_from_now=3.0, implied_prob_yes=0.85)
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
        # good: 70% elapsed, 72% odds → PASS
        _make_market("good", start_hours_ago=7.0, end_hours_from_now=3.0, implied_prob_yes=0.72),
        # too_late: already past resolve_time
        _make_market("late", start_hours_ago=3.0, end_hours_from_now=-0.5, implied_prob_yes=0.72),
        # too_certain: game in progress but odds already at 99%
        _make_market("certain", start_hours_ago=7.0, end_hours_from_now=3.0, implied_prob_yes=0.99),
    ]
    mock_client.fetch_sports_markets = AsyncMock(return_value=markets)

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results, diagnostics = await scanner.scan_with_diagnostics(min_elapsed_pct=0.60, min_momentum=0.60)

    assert len(results) == 1
    assert diagnostics["too_late"] == 1
    assert diagnostics["too_certain"] == 1
    assert diagnostics["returned"] == 1


@pytest.mark.asyncio
async def test_scan_excludes_stale_match_when_resolve_time_is_far_after_expected_end() -> None:
    """A stale sports market should not look live just because Gamma settles it much later."""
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
    mock_client = AsyncMock()
    markets = [
        _make_market("live", question="Tomas Barrios vs Iker Velasco", sport="tennis", implied_prob_yes=0.86, start_hours_ago=8.0, end_hours_from_now=18.0),
        _make_market("stale", question="Other Player vs Another Player", sport="tennis", implied_prob_yes=0.84, start_hours_ago=8.0, end_hours_from_now=18.0),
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
    market = _make_market("live", question="Tomas Barrios vs Iker Velasco", sport="tennis", implied_prob_yes=0.86, start_hours_ago=8.0, end_hours_from_now=18.0)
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
        implied_prob_yes=0.86,
        start_hours_ago=8.0,
        end_hours_from_now=18.0,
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
