# PR Notes - TP Per-Token Override

## Scope

- Add runtime-only TP override map per token_id in PositionTakeProfitService.
- Resolve effective threshold per row (global fallback + per-token override).
- Use effective threshold in trigger decision.
- Prune stale overrides together with stale _position_state entries after successful sync.
- Guard scan cycle against sync failure to avoid accidental prune.
- Enrich TP trigger event payload with threshold_source and base_threshold_pct.
- Add per-row override controls in Take Profit Positions expanded row.
- Add OVERRIDE marker and warning styling in Threshold column.
- Add validation/clamp and fail-soft logging for set/clear actions.
- Add/extend unit tests for override behavior and regressions.

## Risks

- Table currently rebuilds rows on refresh; widget identity relies on deterministic token_id tags.
- Runtime-only state is intentionally non-persistent; operator must re-apply after restart.

## Test Evidence

- `pytest tests/execution/test_position_take_profit_service.py -q` -> pass.
- `pytest tests/execution/test_position_take_profit_service.py tests/execution/test_take_profit_monitor.py -q` -> pass.
- `mypy src/execution/position_take_profit_service.py src/gui/panels/take_profit_positions.py tests/execution/test_position_take_profit_service.py` -> pass.

## Non-Goals Confirmed

- No persistence added for per-token overrides.
- No change to global tp_pos_target_pct semantics.
- No market-level or outcome-level override keying.
