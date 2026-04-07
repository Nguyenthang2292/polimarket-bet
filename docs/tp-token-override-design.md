# TP Per-Token Override Design

## Status

Proposed

## Scope

Improve the Take Profit Positions tab so an operator can assign a temporary TP percentage override per open position (`token_id`) from the table UI. If a position has no override, the engine continues using the global `Enable Auto TP -> Target %` value.

This document is design-only. It does not implement code.

## Understanding Summary

- The existing TP engine is configured with one global target percentage for all positions.
- The new requirement is a per-position TP override keyed by `token_id`, not by market or outcome.
- Overrides are session-only and must not be persisted to YAML, `.env`, or any other durable store.
- The UI control must live inside the expanded detail row of each table row.
- Each expanded row must expose an input for `%`, a `Set` action, and a `Clear` action.
- `Set` and `Clear` must take effect on the next scan cycle even while the TP engine is running.
- If a position disappears from the open positions list, its override must be removed immediately.
- The `Threshold` column must show the effective threshold in use. When an override is active, it must be visibly marked as `OVERRIDE` in red text or equivalent strong warning styling.

## Assumptions

- The number of simultaneously open positions is small enough that an in-memory dictionary keyed by `token_id` is sufficient.
- There is one active local operator per GUI session; no synchronization across multiple GUI clients is required.
- Losing overrides on app restart is acceptable because session-only behavior is explicitly desired.
- Runtime override operations do not need authentication or authorization beyond the existing local desktop app boundary.
- A lightweight extension to the existing GUI-to-service direct method calls is preferred over introducing a new persistence layer or command bus.

## Non-Goals

- Persisting TP overrides between app restarts.
- Sharing overrides between multiple users or multiple app instances.
- Introducing per-market or per-outcome override rules.
- Redesigning the overall TP engine lifecycle, quote logic, or close execution flow.
- Changing the meaning of global `Target %`; it remains the default fallback.

## Design Approaches

### Option 1: Service-Owned Runtime Override Map With Direct GUI Calls

Add a runtime-only override map inside `PositionTakeProfitService`, keyed by `token_id`. Extend the GUI panel to call service methods such as `set_target_pct_override(token_id, value)` and `clear_target_pct_override(token_id)` directly. The service computes the effective threshold per row during each scan cycle and prunes stale overrides whenever synced positions no longer contain those token IDs.

Pros:

- Smallest change to the current architecture.
- Keeps trigger logic and effective-threshold calculation inside the TP service, where it already belongs.
- Hot reload is straightforward because the service already owns the scan loop.
- No changes to persisted config schema.

Cons:

- Continues the existing direct panel-to-service coupling.
- Service API grows slightly beyond the current global config methods.

### Option 2: Proxy-Owned Runtime Override State, Pushed Into Service

Store overrides in `ControlProxy` as session-only state, then push the full override map into `PositionTakeProfitService` whenever the operator clicks `Set` or `Clear`.

Pros:

- Keeps GUI interactions aligned with the existing proxy pattern for global config.
- Easier to expose override state to other GUI panels later.

Cons:

- `ControlProxy` currently represents persisted control settings; adding session-only TP overrides muddies that boundary.
- Requires extra synchronization between proxy and service for every runtime update.
- More moving parts for no immediate payoff.

### Option 3: Event Bus Commands for Override Mutation

Publish commands from the GUI on the event bus, and let the TP service subscribe to override update events.

Pros:

- Best decoupling between GUI and backend service.
- Easy to reuse from other frontends later.

Cons:

- Highest complexity for this feature.
- Requires new command contracts, subscriber lifecycle, and error reporting semantics.
- Does not fit the current code path, which already uses direct methods for TP service config.

## Recommended Option

Use Option 1.

It is the best fit for the current codebase because the TP panel already talks directly to the TP service for `apply_config`, `start`, and `stop`. The feature is session-only, local, and hot-reloaded, so the cleanest place for the override map is the service that already owns threshold evaluation. This yields the smallest blast radius while keeping the trigger decision authoritative in one place.

## Final Design

### 1. Architecture Changes

Add a runtime-only override store inside [`src/execution/position_take_profit_service.py`](/Users/Admin/Desktop/i-ching/polimarket-bet/src/execution/position_take_profit_service.py).

Proposed new internal fields:

- `_target_pct_overrides: dict[str, float]`
- `_override_lock: threading.RLock`

Proposed new public methods:

- `set_target_pct_override(token_id: str, target_pct: float) -> None`
- `clear_target_pct_override(token_id: str) -> bool`
- `get_target_pct_override(token_id: str) -> float | None`
- `prune_target_pct_overrides(active_token_ids: set[str]) -> None`

`set_target_pct_override` returns `None` because a setter has no meaningful return value; the GUI reads back the effective value from the next published row, not from the call return.
`clear_target_pct_override` returns `bool` — `True` if an override existed and was removed, `False` if there was nothing to remove. This lets the caller log a meaningful message without an extra `get` call.

These methods remain runtime-only and do not touch `settings`, `ControlProxy`, or `ControlConfigStore`.

**Locking scope inside `_build_row`**: when resolving the effective threshold, acquire `_override_lock`, read the value into a local variable, then release the lock immediately. Do not hold the lock while computing PnL or building the full row dict. This avoids potential contention with GUI thread calls to `set_target_pct_override` while a close execution is blocking the scan thread.

```python
# Correct pattern:
with self._override_lock:
    effective_pct = self._target_pct_overrides.get(token_id, self._target_pct)
    has_override = token_id in self._target_pct_overrides
# Lock is released — proceed to use local effective_pct
```

The global config path remains unchanged:

- Global `tp_pos_target_pct` continues to live in settings and YAML.
- Per-token override values are evaluated only inside the service.

### 2. Effective Threshold Model

For each position row, compute:

- `base_threshold_pct`: the global `self._target_pct`
- `override_threshold_pct`: per-token override if present
- `effective_threshold_pct`: `override_threshold_pct` if set, otherwise `base_threshold_pct`
- `threshold_source`: `"override"` or `"global"`

The TP trigger logic must compare `pnl_pct` against `effective_threshold_pct`, not the global threshold.

This keeps behavior simple:

- No override: exact current behavior.
- Override exists: only that `token_id` uses the custom target.

### 3. Service Scan Flow

Update `_run_scan_cycle()` and `_build_row()` in [`src/execution/position_take_profit_service.py`](/Users/Admin/Desktop/i-ching/polimarket-bet/src/execution/position_take_profit_service.py).

Proposed flow:

1. Sync wallet positions as usual.
2. If sync raises an exception or returns an error sentinel, **abort the cycle without pruning**. Pruning must only happen after a confirmed successful sync, not when the result is empty due to a network or API failure.
3. Build `active_token_ids` from the confirmed fresh position list.
4. Prune overrides **and** `_position_state` entries not present in `active_token_ids`. Both must be pruned together so they never diverge.
5. For each position:
   - resolve effective threshold under `_override_lock` (snapshot the value into a local variable; release the lock before continuing)
   - compute row payload with both source and value metadata
   - evaluate `will_trigger` against the local snapshot of effective threshold
6. Publish rows to GUI as usual.

Pruning before row publication ensures the GUI never shows stale override state for closed or vanished positions.

**Sync failure guard**: `WalletPositionProvider.sync_positions()` must distinguish between a confirmed empty wallet (success, zero positions) and a failed sync (exception or error). If the implementation currently raises on failure, the existing `try/except` in `_loop` already skips pruning. If it returns an empty list on failure, a success flag or sentinel must be added before this design can safely prune.

### 4. Row Payload Contract

Extend the row payload published by the TP service.

Current payload already includes:

- `token_id`
- `threshold_pct`
- `will_trigger`

Proposed additions:

- `base_threshold_pct`
- `override_threshold_pct`
- `threshold_source`
- `has_override`

Suggested meanings:

- `threshold_pct`: keep as the effective threshold for backward compatibility
- `base_threshold_pct`: always the global threshold
- `override_threshold_pct`: `None` when no override exists
- `threshold_source`: `"global"` or `"override"`
- `has_override`: convenience boolean for the GUI

This avoids ambiguous interpretation in the panel and gives the renderer enough information to display the warning style cleanly.

**`_publish_triggered` must also be updated.** The current implementation passes `row.get("threshold_pct")` to the `TP_POSITION_TRIGGERED` event. After this change, that field is the effective threshold, which may be an override. The event should additionally carry `threshold_source` so consumers know whether the trigger used a global or per-token value:

```python
"threshold_pct": row.get("threshold_pct"),          # effective (unchanged key)
"threshold_source": row.get("threshold_source"),     # "global" or "override" — NEW
"base_threshold_pct": row.get("base_threshold_pct"), # always global — NEW
```

### 5. GUI Behavior

Update [`src/gui/panels/take_profit_positions.py`](/Users/Admin/Desktop/i-ching/polimarket-bet/src/gui/panels/take_profit_positions.py).

Main-row behavior:

- Keep the existing `Threshold` column.
- Render the effective threshold there.
- If `threshold_source == "override"`, render text as:
  - `12.50% OVERRIDE`
  - red text, or a red warning style that is visually stronger than normal values

Expanded-row behavior:

- Add a compact inline control group inside the detail row:
  - label such as `TP Override %`
  - input float
  - `Set`
  - `Clear`
- The input should default to the current override value if present; otherwise to the current global target or blank, depending on final implementation preference.
- `Set` validates and sends the normalized value to the TP service immediately.
- `Clear` removes the override and reverts the row to the global target immediately.

No additional global `Apply` click is required for per-token overrides.

#### DearPyGUI Tag Naming Convention

All per-row widget tags must be deterministic and stable across re-renders. Use `token_id` as the suffix:

```
tp_override_input_{token_id}
tp_override_set_btn_{token_id}
tp_override_clear_btn_{token_id}
```

Rules:

- Never delete and recreate these widgets if the row is already expanded. Use `dpg.does_item_exist()` to check before adding.
- When updating the displayed value from a published row, call `dpg.set_value(f"tp_override_input_{token_id}", ...)` rather than recreating the widget.
- If the panel fully rebuilds the table (delete-all-then-add pattern), the input widget for an expanded row must be recreated with the override value sourced from the published row payload (`override_threshold_pct`), not from widget memory (which is gone).
- The `_expanded_rows: set[str]` that already exists on `TakeProfitPositionsPanel` is the correct place to track which rows have their detail widget alive.

### 6. GUI-Service Interaction

The panel already holds `self._service`, so extend that path instead of routing through `ControlProxy`.

Proposed callbacks:

- `_on_set_row_tp_override(sender, app_data, user_data)`
- `_on_clear_row_tp_override(sender, app_data, user_data)`

`user_data` should include at least:

- `token_id`
- stable DPG tag names for the row input

Callback behavior:

- Read the input value for that row.
- Validate and clamp using the same numeric range as the global target (`0.1` to `1000.0`).
- If service is unavailable, append a warning log and leave UI unchanged until the next published refresh.
- If service accepts the override:
  - append a log line
  - request a wake-up or refresh if needed

To make the change visible immediately, the service method should call `self._wake_event.set()` after mutation.

### 7. Immediate Reload Semantics

The override update path must be live while the engine is running.

That means:

- `set_target_pct_override()` updates the runtime map under lock, then wakes the scan loop.
- `clear_target_pct_override()` removes the runtime map entry under lock, then wakes the scan loop.

The next scan cycle recomputes rows and publishes fresh thresholds. No restart, stop/start, or global apply step is required.

### 8. Validation Rules

Validation should mirror the existing global target field:

- minimum: `0.1`
- maximum: `1000.0`
- numeric only
- clamp out-of-range values before storing

If validation fails because the input is empty or malformed:

- do not mutate service state
- append a warning log in the TP log panel

### 9. Error Handling

Failure cases and expected behavior:

- Service unavailable:
  - show warning log
  - do not mutate UI-only state optimistically
- Invalid numeric input:
  - warning log
  - keep previous override state
- Token disappears between operator action and next scan:
  - prune override
  - no error popup required
- Engine stopped:
  - still allow setting and clearing overrides if the service object exists
  - overrides take effect once scanning resumes

The feature should fail soft. A bad per-row action must not affect global TP configuration.

### 10. Data Ownership Boundaries

The design intentionally keeps data ownership split:

- `ControlConfigStore` owns persisted global TP config only.
- `ControlProxy` owns global settings mutations only.
- `PositionTakeProfitService` owns session-only per-token override state and effective threshold evaluation.
- `TakeProfitPositionsPanel` owns rendering and local widget events only.

This keeps runtime override logic close to the trigger engine and avoids leaking temporary state into the persistent control layer.

### 11. Edge Cases

- Duplicate market names with different `token_id`s:
  - safe, because the key is `token_id`
- Row expansion collapse/expand:
  - input tags must remain stable per token so re-rendering shows the current override value
- Global target changes while overrides exist:
  - non-overridden rows immediately use the new global target
  - overridden rows keep their custom threshold
- Position closes successfully:
  - it disappears from sync results
  - associated override **and** `_position_state` entry are both pruned automatically in the same pass
  - these two dicts must always be pruned together; pruning one without the other causes them to diverge
- Quote stale rows:
  - still show effective threshold, but `will_trigger` remains `STALE`

### 12. Testing Strategy

Unit tests for service:

- effective threshold falls back to global target when no override exists
- effective threshold uses override when present
- trigger decision uses effective threshold, not global threshold
- clearing override returns the row to global threshold
- pruning removes override when token is absent from active positions
- `wake_event` is set after set/clear operations

Panel-level tests or manual verification:

- expanded row shows input, `Set`, and `Clear`
- setting override updates threshold display to `... OVERRIDE`
- override style is visibly red
- clearing override removes `OVERRIDE` marker
- global target edits do not replace active per-token overrides
- row override disappears when the position disappears

Manual end-to-end verification:

1. Start TP engine with global target `10%`.
2. Open a position row and set token override to `7.5%`.
3. Confirm next refresh shows `7.50% OVERRIDE`.
4. Confirm trigger behavior uses `7.5%`.
5. Clear override and confirm row returns to `10.00%`.
6. Close or remove the position and confirm its override is gone.

### 13. Rollout Plan

Phase 1:

- Extend service with runtime override map and row payload metadata.

Phase 2:

- Extend TP panel expanded row UI with input and actions.

Phase 3:

- Add styling and logging for override visibility and mutation events.

Phase 4:

- Verify live hot-reload behavior and prune semantics.

## Decision Log

### Decision 1

Chosen: override key is `token_id`.

Alternatives considered:

- market-level override
- market plus outcome

Why:

The requirement was clarified to allow different TP values even inside the same market. `token_id` is the most stable and least ambiguous row identity for the engine.

### Decision 2

Chosen: overrides are session-only and not persisted.

Alternatives considered:

- persist in YAML
- persist in a separate runtime file

Why:

The operator explicitly requested session-only behavior. This avoids schema changes and keeps the feature low-risk.

### Decision 3

Chosen: override controls live in the expanded detail row.

Alternatives considered:

- controls in the main table row
- popup editor

Why:

This keeps the main table compact while still making per-position actions discoverable.

### Decision 4

Chosen: `Set` and `Clear` apply immediately on the next scan cycle.

Alternatives considered:

- require global `Apply`
- require stop/start

Why:

Hot reload is operationally safer and matches the intended workflow for live monitoring.

### Decision 5

Chosen: `Threshold` column shows the effective threshold and marks overrides with a red `OVERRIDE` indicator.

Alternatives considered:

- show only the number
- add a separate override column

Why:

The operator needs instant visibility of the actual trigger threshold in use without expanding every row.

### Decision 6

Chosen: runtime override state belongs to `PositionTakeProfitService`.

Alternatives considered:

- `ControlProxy`
- event bus command model

Why:

The service already owns scan cadence and trigger evaluation, so it is the correct source of truth for effective threshold logic.

## Implementation Notes For Handoff

Primary files expected to change when implementation starts:

- [`src/execution/position_take_profit_service.py`](/Users/Admin/Desktop/i-ching/polimarket-bet/src/execution/position_take_profit_service.py)
- [`src/gui/panels/take_profit_positions.py`](/Users/Admin/Desktop/i-ching/polimarket-bet/src/gui/panels/take_profit_positions.py)

Files intentionally expected to remain unchanged unless scope grows:

- [`src/gui/models/config_store.py`](/Users/Admin/Desktop/i-ching/polimarket-bet/src/gui/models/config_store.py)
- [`src/gui/models/control_proxy.py`](/Users/Admin/Desktop/i-ching/polimarket-bet/src/gui/models/control_proxy.py)
- [`src/config.py`](/Users/Admin/Desktop/i-ching/polimarket-bet/src/config.py)

## Risks

- Re-rendering the table may recreate row-level widget tags incorrectly if token-based tag naming is not disciplined.
- If override mutation is not locked, a scan cycle could observe partial state.
- If the GUI locally mutates display state before the service publishes fresh rows, the panel could drift from backend truth.

The recommended mitigation is to keep the service authoritative and let published rows drive the final rendered state.
