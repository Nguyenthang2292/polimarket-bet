# Live Trading Strict Match Filter Summary

Date: 2026-04-28

## Root Cause

Season/championship markets could pass the live scanner because:

- `PolymarketClient.fetch_sports_markets()` accepted any market that matched a sport tag or keyword.
- `RawMarket` did not preserve `outcomes`, so the scanner could not distinguish a two-team winner market from a Yes/No futures market.
- `PolymarketGammaClient._parse_game_start_time()` treated `startDate` as `game_start_time`.
- `filter_markets_for_live_trading()` allowed already-started markets when elapsed fraction was <= 1/3. For long season markets, `(now - startDate) / (endDate - startDate)` is small, so they could slip through.

## Fixes

- Preserve Gamma `outcomes` as `RawMarket.outcome_labels` and `MarketCandidateEvent.outcome_labels`.
- Stop using `startDate` as kickoff/game start time. Only `gameStartTime` and `startTime` are accepted.
- Queried Polymarket Gamma `/sports` on 2026-04-28 and added the official sport/esport slug snapshot:
  - 164 sport slugs;
  - 15 esport slugs: `codmw`, `cs2`, `dota2`, `fifa`, `hok`, `lol`, `mlbb`, `ow`, `pubg`, `r6siege`, `rl`, `sc`, `sc2`, `val`, `wildrift`.
- Added esports aliases for common game names such as Counter-Strike 2, Dota 2, League of Legends, Valorant, Mobile Legends, Honor of Kings, Rocket League, Rainbow Six Siege, StarCraft, and Wild Rift.
- Hardened `/sports` tag mapping:
  - ignore generic Polymarket sport tags `1` and `100639` as direct sport IDs;
  - keep shared category tags such as `64 -> esports`, `100350 -> soccer`, `517 -> cricket`, and `28 -> basketball`;
  - keep a generic-tag fallback only when the market text has a two-team matchup shape.
- Add strict live-match gating before parsing candidates:
  - sport/esport only, via existing sport tag/keyword resolution;
  - exactly two outcomes;
  - reject Draw/Tie outcomes or text;
  - reject futures/season/championship/title/playoff/outright markets unless the text has a real matchup shape;
  - reject generic Yes/No markets unless the question has a two-team match shape such as `Team A vs Team B` or `Will Team A beat Team B?`;
  - reject Over/Under/Home/Away/non-team outcome labels.
- Harden the time filter:
  - default `sports_require_game_start_time=True`;
  - default `sports_max_event_duration_hours=12.0`;
  - reject markets missing kickoff when required;
  - reject markets whose `resolve_time - game_start_time` exceeds the max duration.

## Config

- `SPORTS_REQUIRE_GAME_START_TIME` default: `true`
- `SPORTS_MAX_EVENT_DURATION_HOURS` default: `12.0`
- Existing:
  - `SPORTS_START_WINDOW_HOURS`
  - `SPORTS_MAX_ELAPSED_FRACTION`
  - `SPORTS_MAX_HORIZON_HOURS` remains only for legacy missing-start fallback when explicitly allowed.

## Verification

Command:

```powershell
python -m pytest tests\ingestion\test_polymarket_client.py tests\live_trading\test_runtime.py
```

Result: 39 passed.
