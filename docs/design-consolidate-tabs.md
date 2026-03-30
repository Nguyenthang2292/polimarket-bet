# Design: Consolidate POS and AWS Tabs into Control Panel

**Date:** 2026-03-30
**Status:** Implemented

---

## Understanding Summary

- **What:** Remove the `POS` tab and `AWS` tab from the sidebar. Their content is absorbed into the `CTRL` (Control Panel) tab.
- **Why:** Control Panel already contains Open/Closed Positions tables. The POS tab is redundant. The AWS tab is rarely visited context that belongs alongside the main dashboard view.
- **Who:** Developer operating the Polymarket bot dashboard.
- **Key constraints:** DearPyGUI requires all widget `tag` values to be globally unique. Reusing tags from panels that will be deleted is safe only after those panels are confirmed removed.
- **Non-goals:** No changes to backend logic, poller, event bus, or data models. No new features.

---

## Assumptions

1. `pos_bankroll`, `pos_count`, `pos_pnl`, `pos_mart_step` tags are currently only defined in `PositionsPanel`. Safe to reuse in `ControlPanel` after removal.
2. `sqs_*`, `ecs_tasks_text`, `cw_*` tags are currently only defined in `AWSPanel`. Safe to reuse in `ControlPanel` after removal.
3. `ControlPanel._on_data_updated` already exists and handles live positions. It will be **extended** (not replaced) to also update the new `pos_count` / `pos_mart_step` summary tags.
4. `ControlPanel._bind_subscriptions` already subscribes `AWS_STATUS → _sync_ctrl_logs`. A second handler `_on_aws_status_full` will be added for the new AWS section + `pos_pnl`.
5. `positions.py` and `aws.py` source files are deleted entirely (not just unregistered) to avoid dead code.

---

## Decision Log

| Decision | Alternatives Considered | Reason |
|----------|------------------------|--------|
| Place positions summary inside the existing **Summary Box** (CURRENT CONFIG) | Separate section above Live Trading | Summary Box already lists config state; adding live counts keeps all at-a-glance info in one box |
| Place AWS section **at the bottom**, after Logs | Top of panel; collapsible section | User confirmed option B (bottom). Keeps critical controls and logs uncluttered at the top |
| Add a **second subscriber** for `AWS_STATUS` rather than modifying `_sync_ctrl_logs` | Inline all logic into one handler | Single-responsibility — `_sync_ctrl_logs` stays focused on log sync; `_on_aws_status_full` handles display update |
| **Delete** `aws.py` and `positions.py` | Keep files but just unregister | Dead panel files with no references are tech debt |

---

## Detailed Design

### 1. `src/gui/app.py`

Remove `"aws"` and `"positions"` from both `PANELS` and `PANEL_LABELS`:

```python
# BEFORE
PANELS = ["control", "aws", "pipeline", "positions", "paper"]
PANEL_LABELS = {
    "control": "CTRL",
    "aws": "AWS",
    "pipeline": "PIPE",
    "positions": "POS",
    "paper": "PAPER",
}

# AFTER
PANELS = ["control", "pipeline", "paper"]
PANEL_LABELS = {
    "control": "CTRL",
    "pipeline": "PIPE",
    "paper": "PAPER",
}
```

---

### 2. `src/gui/__main__.py`

**Remove imports:**
```python
# Remove these lines
from src.gui.panels import aws as aws_panel
# and "positions" from the combined import:
from src.gui.panels import control, paper, pipeline, positions
# becomes:
from src.gui.panels import control, paper, pipeline
```

**Remove registry entries:**
```python
# Remove these two lines
PANEL_REGISTRY["aws"] = aws_panel.AWSPanel(bus=bus)
PANEL_REGISTRY["positions"] = positions.PositionsPanel(bus=bus)
```

---

### 3. `src/gui/panels/control.py`

#### 3a. Add constants (top of file, near existing constants)

```python
# AWS section constants (moved from aws.py)
QUEUE_NAMES = [
    "market_candidates",
    "enriched_signals",
    "trade_decisions",
    "execution_results",
]
METRIC_NAMES = ["DecisionCount", "GrokError", "OrderFill", "DailyPnL"]
```

#### 3b. Extend `_build_summary_box()` — add positions summary rows

After the existing `self._summary_row("Strategy", "sum_strategy")` line, append:

```python
dpg.add_separator()
dpg.add_text("Live Positions", color=(181, 228, 140))
self._summary_row("Open Positions", "pos_count")
self._summary_row("Daily PnL", "pos_pnl")
self._summary_row("Martingale Step", "pos_mart_step")
with dpg.group(horizontal=True):
    dpg.add_text("Bankroll (USDC):")
    dpg.add_spacer(width=8)
    dpg.add_input_float(tag="pos_bankroll", default_value=0.0, width=100, step=0)
```

> **Note:** The Summary Box is currently `height=250`. Increase to `height=340` to accommodate the extra rows.

#### 3c. Add `_build_aws_section()` — new method

```python
def _build_aws_section(self) -> None:
    dpg.add_separator()
    dpg.add_spacer(height=8)
    dpg.add_text("AWS STATUS", color=(76, 201, 240))
    dpg.add_separator()
    dpg.add_spacer(height=6)

    dpg.add_text("SQS Queue Depths", color=(76, 201, 240))
    for name in QUEUE_NAMES:
        with dpg.group(horizontal=True):
            dpg.add_text(f"{name}:")
            dpg.add_text("-", tag=f"sqs_{name}")

    dpg.add_spacer(height=12)

    dpg.add_text("ECS Tasks", color=(76, 201, 240))
    dpg.add_text("-", tag="ecs_tasks_text")

    dpg.add_spacer(height=12)

    dpg.add_text("CloudWatch Metrics (last 1h)", color=(76, 201, 240))
    for metric in METRIC_NAMES:
        with dpg.group(horizontal=True):
            dpg.add_text(f"{metric}:")
            dpg.add_text("-", tag=f"cw_{metric}")
```

#### 3d. Call `_build_aws_section()` from `build()`

In `build()`, after `self._build_logs_section()`:

```python
dpg.add_spacer(height=12)
self._build_aws_section()
```

#### 3e. Add `_on_aws_status_full()` — new method

```python
def _on_aws_status_full(self, payload: dict) -> None:
    # SQS depths
    depths = payload.get("depths", {})
    for name in QUEUE_NAMES:
        value = depths.get(name, -1)
        text = str(value) if value >= 0 else "ERR"
        color = (247, 37, 133) if value < 0 else (255, 214, 10) if value > 10 else (123, 237, 159)
        dpg.set_value(f"sqs_{name}", text)
        dpg.configure_item(f"sqs_{name}", color=color)

    # ECS tasks
    tasks = payload.get("tasks", [])
    lines = "\n".join(f"  {t['name']}: {t['status']}" for t in tasks) if tasks else "  No tasks found"
    dpg.set_value("ecs_tasks_text", lines)

    # CloudWatch metrics
    metrics = payload.get("metrics", {})
    for metric in METRIC_NAMES:
        value = metrics.get(metric)
        dpg.set_value(f"cw_{metric}", f"{value:.2f}" if value is not None else "-")

    # pos_pnl (Daily PnL from CloudWatch — previously in PositionsPanel._on_aws_status)
    pnl = metrics.get("DailyPnL")
    if pnl is not None:
        color = (123, 237, 159) if pnl >= 0 else (247, 37, 133)
        dpg.set_value("pos_pnl", f"{pnl:+.2f} USDC")
        dpg.configure_item("pos_pnl", color=color)
```

#### 3f. Extend `_on_data_updated()` — update pos_count and pos_mart_step

In the **existing** `_on_data_updated` method, add at the appropriate point:

```python
# Positions summary (previously in PositionsPanel._on_data_updated)
dpg.set_value("pos_count", str(len(positions)))

if session:
    step = session.get("step", 0)
    max_steps = session.get("max_steps", "?")
    dpg.set_value("pos_mart_step", f"{step}/{max_steps}")
else:
    dpg.set_value("pos_mart_step", "-")
```

> `positions` and `session` are already extracted from `payload` in the existing method.

#### 3g. Register new subscriber in `_bind_subscriptions()`

```python
# Add after existing subscriptions
self._bus.subscribe("AWS_STATUS", self._on_aws_status_full)
```

---

### 4. Delete files

- `src/gui/panels/aws.py` — delete entirely
- `src/gui/panels/positions.py` — delete entirely

---

## Implementation Order

- [x] Add `QUEUE_NAMES` / `METRIC_NAMES` constants to `control.py`
- [x] Add `_build_aws_section()` method + extend `_build_summary_box()` + update height
- [x] Add `_on_aws_status_full()` + extend `_on_data_updated()`
- [x] Register new subscriber in `_bind_subscriptions()`
- [x] Call `_build_aws_section()` in `build()`
- [x] Update `__main__.py` (remove imports + registry entries)
- [x] Update `app.py` (remove from PANELS + PANEL_LABELS)
- [x] Delete `aws.py` and `positions.py`

---

## Risk Notes

- **Summary Box height:** Must be increased from `250` to `~340` or the new rows will be clipped silently by DearPyGUI.
- **`_on_data_updated` extension:** Must check that `positions` and `session` variables are in scope at the point the new lines are inserted. If the existing method has early-return paths, the new lines should be placed before any early return.
- **Tag conflicts:** If any test or other module references `panel_aws` or `panel_positions` tags (the child window tags), those references must be removed.
