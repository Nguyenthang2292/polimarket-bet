# BTCA Domain Refactor Changelog

Date: 2026-04-13

## Summary

- Split BTCA panel into domain modules while keeping `BTCAutoPanel` facade compatibility.
- Locked runtime payload keys with regression tests for skip and entry-lock flows.
- Added lightweight runtime guardrails (bounded backoff + branch-level isolation).

## Structural Changes

- Added `src/gui/panels/btc_auto_state_mapper.py`
- Added `src/gui/panels/btc_auto_runtime_mixin.py`
- Added `src/gui/panels/btc_auto_ui_mixin.py`
- Kept `src/gui/panels/btc_auto.py` as composition facade

## Test and Verification

- Added domain tests:
  - `tests/gui/test_btc_auto_state_mapper.py`
  - `tests/gui/test_btc_auto_runtime_mixin.py`
- Kept panel regressions green:
  - `tests/gui/test_btc_auto_panel.py`
  - `tests/gui/test_btc_auto_panel_auto_ml.py`
- Added Phase 6 evidence reports:
  - `reports/2026-04-13-btca-tickflow-before-after.md`
  - `reports/2026-04-13-btca-runtime-guardrail-verification.md`
