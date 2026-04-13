# BTCA Domain Review Checklist

Date: 2026-04-13
Scope: Post-refactor team review guide by domain ownership.

## UI Domain Checklist

- [ ] `src/gui/panels/btc_auto_ui_mixin.py` keeps all existing widget tags unchanged.
- [ ] UI callbacks still map to same facade handler names.
- [ ] Start/stop button state transitions remain consistent for `IDLE/RUNNING/STOPPED`.
- [ ] Log/status rendering does not add duplicate subscriptions.
- [ ] Theme/color updates do not change semantic meaning of PnL/direction/status.

## Runtime Domain Checklist

- [ ] `src/gui/panels/btc_auto_runtime_mixin.py` preserves tick order: reconcile -> signal cycle -> ratio gate -> entry/skip.
- [ ] Runtime payload keys remain backward compatible for existing bus subscribers.
- [ ] Bounded backoff remains capped and deterministic for repeated tick errors.
- [ ] Branch-level handler exceptions are isolated and logged with event type context.
- [ ] Worker lifecycle remains idempotent and free of spawn leak under error bursts.

## Mapper Domain Checklist

- [ ] `src/gui/panels/btc_auto_state_mapper.py` preserves config schema on load/save.
- [ ] Position map roundtrip remains stable.
- [ ] ISO parse fallback behavior remains unchanged for invalid inputs.
- [ ] Weight and numeric normalization keep existing clamps and defaults.
- [ ] Formatter helpers (`short_breakdown`, color helpers) preserve output contract.
