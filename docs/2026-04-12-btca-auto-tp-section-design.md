# Design: AUTO TAKE PROFIT Section in BTCA Tab

**Date:** 2026-04-12  
**Status:** Validated — ready for implementation  
**Rev:** 2 — thêm tính năng Mutual Exclusion giữa BTCA TP và Tab TP

---

## 1. Understanding Summary

| Item | Detail |
|------|--------|
| What | Thêm section **"AUTO TAKE PROFIT"** vào `BTCAutoPanel` |
| Vị trí | Dưới `SESSION CONFIG`, trên `SIGNAL CONFIG` |
| Nội dung | Controls + Engine status + Positions table (all) + TP Logs |
| Không bao gồm | Polymarket link checker |
| Backend | Dùng chung `tp_position_service` và `control_proxy` từ `__main__.py` |
| DPG tags | Prefix `btca_tp_*` — hoàn toàn tách biệt với `tp_pos_*` của tab TP |
| Positions | Hiển thị tất cả positions (không lọc theo symbol) |

---

## 2. Assumptions

- `tp_position_service` (`PositionTakeProfitService | None`) đã được tạo trong `__main__.py` — không cần tạo lại.
- `control_proxy` (`ControlProxy`) đã được tạo trong `__main__.py` — không cần tạo lại.
- Button themes `tp_btn_theme_orange/green/red/cyan` và `tp_input_theme_dark` đã được `TakeProfitPositionsPanel` tạo nếu tab TP được build trước. Tuy nhiên, `BTCAutoPanel._ensure_button_themes()` phải tự kiểm tra `dpg.does_item_exist(...)` để an toàn với mọi thứ tự build.
- Cả hai tab (`tp` và `btc_auto`) nhận cùng event bus events → hiển thị cùng dữ liệu.

---

## 3. Decision Log

| # | Quyết định | Alternatives đã xem xét | Lý do chọn |
|---|-----------|--------------------------|------------|
| D1 | Dùng chung TP service (`tp_position_service`) | Tạo TP service riêng cho BTCA | Tránh duplicate backend, tránh race condition |
| D2 | DPG tags riêng với prefix `btca_tp_*` | Tái sử dụng tag `tp_pos_*` | DPG tags là global singleton — dùng lại sẽ crash |
| D3 | Subscribe cùng events (`TP_ENGINE_STATUS`, v.v.) | Tạo events riêng `BTCA_TP_*` | Không cần — cả hai tab cần hiển thị cùng state |
| D4 | Button themes shared (check trước khi tạo) | Tạo riêng cho BTCA | Themes không conflict vì không có tag widget, chỉ là theme object |
| D5 | Positions table: hiển thị tất cả | Lọc theo BTCA symbol | User chọn option A |
| D6 | Không bao gồm link checker | Bao gồm | User chọn option B — không cần link checker |
| D7 | Event bus `TP_EXCLUSIVE_OWNER` để báo mutual exclusion | Direct reference giữa 2 panels / shared global flag | Event bus tách coupling, không cần panels biết nhau |
| D8 | Trigger tại checkbox tick (không chờ Start/Apply) | Trigger tại Start hoặc Apply | User chọn option A — UX nhanh hơn |
| D9 | Mutual exclusion 2 chiều | Chỉ BTCA lock TP | User chọn option A — đối xứng, tránh nhầm lẫn |
| D10 | Grey-out bằng theme `btca_tp_locked_theme` + iterate disable children | Chỉ disable từng widget thủ công | Theme cho visual feedback ngay lập tức, iterate để đảm bảo không tương tác được |

---

## 4. Tính Năng Mutual Exclusion (Bổ sung)

### 4.0 Tổng quan

Khi **checkbox "Enable Auto TP"** được tick ở một panel, panel còn lại sẽ bị **grey-out và disabled** hoàn toàn. Hai chiều, đối xứng.

### 4.0.1 Event mới: `TP_EXCLUSIVE_OWNER`

```python
# Payload schema
{
    "owner": "btca" | "tp" | None
    # "btca"  → BTCA đang nắm quyền, tab TP bị lock
    # "tp"    → Tab TP đang nắm quyền, BTCA TP bị lock
    # None    → Không ai nắm quyền, cả hai enabled bình thường
}
```

### 4.0.2 Khi nào publish `TP_EXCLUSIVE_OWNER`

| Hành động | Publish |
|-----------|---------|
| BTCA checkbox tick ON | `{"owner": "btca"}` |
| BTCA checkbox tick OFF | `{"owner": None}` |
| Tab TP checkbox `tp_pos_enabled_input` tick ON | `{"owner": "tp"}` |
| Tab TP checkbox `tp_pos_enabled_input` tick OFF | `{"owner": None}` |

**Quan trọng:** Mỗi checkbox cần `callback` riêng để publish event.

### 4.0.3 Grey-out mechanism trong DearPyGUI

DPG không tự cascade `enabled=False` từ container xuống children. Giải pháp 2 bước:

**Bước 1 — Tạo theme mờ (một lần, trong `_ensure_button_themes`):**

```python
# Theme này làm toàn bộ text/widget trong container trở nên mờ
if not dpg.does_item_exist("tp_locked_overlay_theme"):
    with dpg.theme(tag="tp_locked_overlay_theme"):
        with dpg.theme_component(dpg.mvAll):
            dpg.add_theme_color(dpg.mvThemeCol_Text,          (120, 120, 120, 180))
            dpg.add_theme_color(dpg.mvThemeCol_Button,        (60,  60,  60,  180))
            dpg.add_theme_color(dpg.mvThemeCol_FrameBg,       (40,  40,  40,  180))
            dpg.add_theme_color(dpg.mvThemeCol_CheckMark,     (80,  80,  80,  180))
```

**Bước 2 — Apply/unapply theme + disable interactive items:**

```python
_BTCA_TP_INTERACTIVE_TAGS = [
    "btca_tp_enabled",
    "btca_tp_target_pct",
    "btca_tp_slippage_pct",
    "btca_tp_interval_sec",
    "btca_tp_retry_max",
    "btca_tp_retry_backoff",
    "btca_tp_start_btn",
    "btca_tp_stop_btn",
    "btca_tp_apply_btn",
]

def _btca_tp_set_locked(self, locked: bool) -> None:
    """Grey-out và disable toàn bộ BTCA TP section khi locked=True."""
    # Apply/remove overlay theme lên container group
    if dpg.does_item_exist("btca_tp_section_group"):
        if locked:
            dpg.bind_item_theme("btca_tp_section_group", "tp_locked_overlay_theme")
        else:
            dpg.bind_item_theme("btca_tp_section_group", 0)  # 0 = remove theme

    # Disable/enable từng interactive widget
    for tag in _BTCA_TP_INTERACTIVE_TAGS:
        if dpg.does_item_exist(tag):
            dpg.configure_item(tag, enabled=not locked)

    # Hiển thị notice
    notice = "BTCA TP locked: Tab TP đang nắm quyền điều khiển." if locked else ""
    if dpg.does_item_exist("btca_tp_lock_notice"):
        dpg.set_value("btca_tp_lock_notice", notice)
```

> **`btca_tp_section_group`**: Cần bọc toàn bộ nội dung AUTO TAKE PROFIT section trong một `dpg.group(tag="btca_tp_section_group")` để apply theme dễ dàng.

Tương tự, `TakeProfitPositionsPanel` cần thêm `_tp_set_locked(locked: bool)`:

```python
_TP_PANEL_INTERACTIVE_TAGS = [
    "tp_pos_enabled_input",
    "tp_pos_target_pct_input",
    "tp_pos_slippage_pct_input",
    "tp_pos_interval_sec_input",
    "tp_pos_retry_max_input",
    "tp_pos_retry_backoff_input",
    "tp_pos_start_btn",
    "tp_pos_stop_btn",
    "tp_pos_apply_btn",
]

def _tp_set_locked(self, locked: bool) -> None:
    if dpg.does_item_exist("tp_panel_section_group"):
        dpg.bind_item_theme("tp_panel_section_group", "tp_locked_overlay_theme" if locked else 0)
    for tag in _TP_PANEL_INTERACTIVE_TAGS:
        if dpg.does_item_exist(tag):
            dpg.configure_item(tag, enabled=not locked)
    notice = "Tab TP locked: BTCA TP đang nắm quyền điều khiển." if locked else ""
    if dpg.does_item_exist("tp_pos_lock_notice"):
        dpg.set_value("tp_pos_lock_notice", notice)
```

### 4.0.4 Subscription và callback

**Trong `BTCAutoPanel`:**

```python
# Thêm vào _btca_tp_bind_subscriptions()
self._bus.subscribe("TP_EXCLUSIVE_OWNER", self._btca_tp_on_exclusive_owner)

def _btca_tp_on_exclusive_owner(self, payload: Any) -> None:
    data = self._payload_dict(payload)
    owner = str(data.get("owner") or "").strip().lower()
    locked = (owner == "tp")  # Bị lock khi tab TP nắm quyền
    self._btca_tp_set_locked(locked)

# Callback checkbox BTCA TP
def _btca_tp_on_enabled_changed(self, sender: Any, app_data: Any) -> None:
    enabled = bool(app_data)
    owner = "btca" if enabled else None
    self._bus.publish("TP_EXCLUSIVE_OWNER", {"owner": owner})
```

Trong `build()`, checkbox cần `callback`:
```python
dpg.add_checkbox(
    label="Enable Auto TP",
    tag="btca_tp_enabled",
    default_value=False,
    callback=self._btca_tp_on_enabled_changed,  # THÊM MỚI
)
```

**Trong `TakeProfitPositionsPanel`:**

```python
# Thêm vào _bind_subscriptions()
self._bus.subscribe("TP_EXCLUSIVE_OWNER", self._on_exclusive_owner)

def _on_exclusive_owner(self, payload: Any) -> None:
    data = self._payload_dict(payload)
    owner = str(data.get("owner") or "").strip().lower()
    locked = (owner == "btca")  # Bị lock khi BTCA nắm quyền
    self._tp_set_locked(locked)

# Callback checkbox tab TP (bổ sung vào checkbox hiện có)
def _on_enabled_checkbox_changed(self, sender: Any, app_data: Any) -> None:
    enabled = bool(app_data)
    owner = "tp" if enabled else None
    self._bus.publish("TP_EXCLUSIVE_OWNER", {"owner": owner})
```

Checkbox `tp_pos_enabled_input` hiện tại không có callback — cần thêm:
```python
dpg.add_checkbox(
    label="Enable Auto TP",
    tag="tp_pos_enabled_input",
    default_value=False,
    callback=self._on_enabled_checkbox_changed,  # THÊM MỚI
)
```

### 4.0.5 New DPG items cần thêm

| Tag | Loại | Mô tả |
|-----|------|--------|
| `btca_tp_section_group` | `dpg.group` | Wrap toàn bộ nội dung AUTO TAKE PROFIT |
| `btca_tp_lock_notice` | `dpg.add_text` | Hiển thị lý do bị lock |
| `tp_panel_section_group` | `dpg.group` | Wrap toàn bộ nội dung controls trong tab TP |
| `tp_pos_lock_notice` | `dpg.add_text` | Hiển thị lý do bị lock trong tab TP |
| `tp_locked_overlay_theme` | `dpg.theme` | Theme grey-out, tạo một lần trong `_ensure_button_themes` |

---

## 5. Files Cần Thay Đổi

### 5.1 `src/gui/panels/btc_auto.py`

#### 5.1.1 Import thêm

```python
from collections import deque  # đã có
from src.gui.models.control_proxy import ControlProxy
```

#### 5.1.2 Thay đổi `__init__` signature

```python
def __init__(
    self,
    bus: AppEventBus,
    *,
    control_config_path: Path | None = None,
    clob_client: Any | None = None,
    proxy: ControlProxy | None = None,          # THÊM MỚI
    tp_service: object | None = None,           # THÊM MỚI
) -> None:
```

Thêm vào body `__init__`:
```python
self._tp_proxy = proxy
self._tp_service = tp_service
self._tp_engine_state: str = "STOPPED"
self._tp_engine_reason: str = "-"
self._tp_positions: list[dict[str, Any]] = []
self._tp_expanded_rows: set[str] = set()
self._tp_logs: deque[tuple[str, tuple[int, int, int]]] = deque(maxlen=400)
self._tp_locked: bool = False  # True khi tab TP đang nắm quyền
```

#### 5.1.3 `_ensure_button_themes()` — thêm check theme TP + lock theme

Trong method `_ensure_button_themes()` hiện có, thêm check cho các theme của TP (nếu chưa được tab TP tạo):

```python
# TP button themes — guard với does_item_exist để tránh duplicate
if not dpg.does_item_exist("tp_btn_theme_green"):
    with dpg.theme(tag="tp_btn_theme_green"):
        with dpg.theme_component(mv_button):
            dpg.add_theme_color(dpg.mvThemeCol_Button, (39, 174, 96, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (46, 204, 113, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (30, 150, 80, 255))
            dpg.add_theme_color(mv_text, (0, 0, 0, 255))
if not dpg.does_item_exist("tp_btn_theme_red"):
    with dpg.theme(tag="tp_btn_theme_red"):
        with dpg.theme_component(mv_button):
            dpg.add_theme_color(dpg.mvThemeCol_Button, (200, 40, 90, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (230, 55, 110, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (165, 28, 72, 255))
            dpg.add_theme_color(mv_text, (255, 255, 255, 255))
if not dpg.does_item_exist("tp_btn_theme_cyan"):
    with dpg.theme(tag="tp_btn_theme_cyan"):
        with dpg.theme_component(mv_button):
            dpg.add_theme_color(dpg.mvThemeCol_Button, (56, 181, 214, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (76, 201, 240, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (40, 160, 190, 255))
            dpg.add_theme_color(mv_text, (0, 0, 0, 255))
if not dpg.does_item_exist("tp_btn_theme_orange"):
    with dpg.theme(tag="tp_btn_theme_orange"):
        with dpg.theme_component(mv_button):
            dpg.add_theme_color(dpg.mvThemeCol_Button, (255, 140, 0, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (255, 165, 0, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (200, 100, 0, 255))
            dpg.add_theme_color(mv_text, (0, 0, 0, 255))
if not dpg.does_item_exist("tp_input_theme_dark"):
    mv_input_float = _dpg_int("mvInputFloat", _dpg_int("mvAll", 0))
    ...  # (copy từ TakeProfitPositionsPanel._ensure_button_themes)

# Lock overlay theme — dùng chung cho cả BTCA và tab TP
if not dpg.does_item_exist("tp_locked_overlay_theme"):
    with dpg.theme(tag="tp_locked_overlay_theme"):
        with dpg.theme_component(dpg.mvAll):
            dpg.add_theme_color(dpg.mvThemeCol_Text,      (120, 120, 120, 180))
            dpg.add_theme_color(dpg.mvThemeCol_Button,    (60,  60,  60,  180))
            dpg.add_theme_color(dpg.mvThemeCol_FrameBg,   (40,  40,  40,  180))
            dpg.add_theme_color(dpg.mvThemeCol_CheckMark, (80,  80,  80,  180))
```

#### 5.1.4 `build()` — thêm section AUTO TAKE PROFIT

Sau block `SESSION CONFIG` (sau dòng `dpg.add_separator()` trước `SIGNAL CONFIG`), **chèn** section mới:

```
dpg.add_separator()
dpg.add_text("AUTO TAKE PROFIT", color=(255, 214, 10))
dpg.add_text("", tag="btca_tp_lock_notice", color=(247, 37, 133), wrap=-1)

# Toàn bộ content bọc trong group để apply theme grey-out
with dpg.group(tag="btca_tp_section_group"):

# Row 1: Controls
with dpg.group(horizontal=True):
    dpg.add_checkbox(
        label="Enable Auto TP",
        tag="btca_tp_enabled",
        default_value=False,
        callback=self._btca_tp_on_enabled_changed,  # QUAN TRỌNG
    )
    dpg.add_spacer(width=12)
    dpg.add_text("Target %")
    add_input_float(tag="btca_tp_target_pct", default_value=10.0, ...)
    dpg.add_spacer(width=8)
    dpg.add_text("Slippage %")
    add_input_float(tag="btca_tp_slippage_pct", default_value=2.0, ...)

# Row 2: Interval / Retry / Backoff / Buttons
with dpg.group(horizontal=True):
    dpg.add_text("Interval (s)")
    add_input_int(tag="btca_tp_interval_sec", default_value=5, ...)
    dpg.add_spacer(width=8)
    dpg.add_text("Retry")
    add_input_int(tag="btca_tp_retry_max", default_value=3, ...)
    dpg.add_spacer(width=8)
    dpg.add_text("Backoff (s)")
    add_input_float(tag="btca_tp_retry_backoff", default_value=1.0, ...)
    dpg.add_spacer(width=12)
    dpg.add_button(label="Start", tag="btca_tp_start_btn", callback=self._btca_tp_on_start, width=90)
    dpg.add_button(label="Stop",  tag="btca_tp_stop_btn",  callback=self._btca_tp_on_stop,  width=90)
    dpg.add_button(label="Apply", tag="btca_tp_apply_btn", callback=self._btca_tp_on_apply, width=90)

# Row 3: Engine status
with dpg.group(horizontal=True):
    dpg.add_text("Engine:", color=(76, 201, 240))
    dpg.add_text("STOPPED", tag="btca_tp_engine_state")
    dpg.add_spacer(width=10)
    dpg.add_text("Reason:", color=(76, 201, 240))
    dpg.add_text("-", tag="btca_tp_engine_reason")
dpg.add_text("", tag="btca_tp_mode_notice", color=(255, 159, 67), wrap=-1)

# Positions table (13 cột — giống hệt tab TP)
dpg.add_spacer(height=8)
with dpg.table(tag="btca_tp_table", header_row=True, ...):
    for label, weight in (
        ("", 0.25), ("Market", 1.95), ("Outcome", 0.8), ("Qty", 0.6),
        ("Avg Entry", 0.7), ("Cost (USDC)", 0.8), ("Current (USDC)", 0.8),
        ("Quote Age (s)", 0.7), ("PnL (USDC)", 0.7), ("PnL %", 0.6),
        ("Threshold", 0.6), ("Will Trigger", 0.7), ("Last Action", 0.8),
    ):
        dpg.add_table_column(label=label, init_width_or_weight=weight)

# TP Logs
dpg.add_spacer(height=8)
dpg.add_text("TP Logs", color=(255, 214, 10))
add_child_window(tag="btca_tp_log_container", width=-1, height=220, border=True)
```

Sau khi build xong, bind themes và gọi init:
```python
dpg.bind_item_theme("btca_tp_start_btn", "tp_btn_theme_green")
dpg.bind_item_theme("btca_tp_stop_btn",  "tp_btn_theme_red")
dpg.bind_item_theme("btca_tp_apply_btn", "tp_btn_theme_cyan")
self._btca_tp_bind_subscriptions()
self._btca_tp_sync_controls()
self._btca_tp_render_engine_status()
self._btca_tp_apply_mode_state()
self._btca_tp_render_positions()
self._btca_tp_render_logs()
```

#### 5.1.5 Subscriptions — `_btca_tp_bind_subscriptions()`

```python
def _btca_tp_bind_subscriptions(self) -> None:
    self._bus.subscribe("TP_ENGINE_STATUS",         self._btca_tp_on_engine_status)
    self._bus.subscribe("TP_POSITIONS_UPDATED",     self._btca_tp_on_positions_updated)
    self._bus.subscribe("TP_POSITION_TRIGGERED",    self._btca_tp_on_position_triggered)
    self._bus.subscribe("TP_POSITION_CLOSE_RESULT", self._btca_tp_on_position_close_result)
    self._bus.subscribe("CONTROL_STATUS",           self._btca_tp_on_control_status)
    self._bus.subscribe("LOG_LINE",                 self._btca_tp_on_log_line)
    self._bus.subscribe("TP_EXCLUSIVE_OWNER",       self._btca_tp_on_exclusive_owner)  # MỚI
```

> **Lưu ý:** Cùng event với tab TP — cả hai panel nhận cùng data, hiển thị song song.

#### 5.1.6 Callbacks mới cần thêm

| Method | Logic |
|--------|-------|
| `_btca_tp_on_apply()` | Đọc giá trị từ `btca_tp_*` tags → gọi `self._tp_proxy.apply_take_profit_positions_config(...)` → push config lên service |
| `_btca_tp_on_start()` | Gọi `_btca_tp_on_apply()` → gọi `_btca_tp_set_service_enabled(True)` |
| `_btca_tp_on_stop()` | Gọi `_btca_tp_set_service_enabled(False)` |
| `_btca_tp_set_service_enabled(enabled)` | Dùng `self._tp_service` — logic giống `TakeProfitPositionsPanel._set_service_enabled` |
| `_btca_tp_on_engine_status(payload)` | Update `self._tp_engine_state`, `self._tp_engine_reason` → render |
| `_btca_tp_on_positions_updated(payload)` | Update `self._tp_positions` → render table |
| `_btca_tp_on_position_triggered(payload)` | Append log |
| `_btca_tp_on_position_close_result(payload)` | Append log |
| `_btca_tp_on_control_status(_payload)` | Gọi `_btca_tp_apply_mode_state()` |
| `_btca_tp_on_log_line(payload)` | Filter `scope == "take_profit_position"` → append log |
| `_btca_tp_render_engine_status()` | Update text tags `btca_tp_engine_state`, `btca_tp_engine_reason` |
| `_btca_tp_apply_mode_state()` | Enable/disable các `btca_tp_*` widgets theo `paper_mode` / `engine_running` / `service_ready` |
| `_btca_tp_render_positions()` | Xóa và redraw `btca_tp_table` — logic giống `TakeProfitPositionsPanel._render_positions()` |
| `_btca_tp_render_logs()` | Redraw `btca_tp_log_container` |
| `_btca_tp_sync_controls()` | Đọc config từ `self._tp_proxy.get_take_profit_positions_config()` → set values vào `btca_tp_*` tags |
| `_btca_tp_append_log(msg, level)` | Append vào `self._tp_logs` → gọi `_btca_tp_render_logs()` |
| `_btca_tp_on_enabled_changed(sender, app_data)` | Publish `TP_EXCLUSIVE_OWNER {"owner": "btca" nếu checked else None}` |
| `_btca_tp_on_exclusive_owner(payload)` | Nếu `owner == "tp"` → gọi `_btca_tp_set_locked(True)` — ngược lại `_btca_tp_set_locked(False)` |
| `_btca_tp_set_locked(locked)` | Apply/remove `tp_locked_overlay_theme` lên `btca_tp_section_group`; iterate disable/enable `_BTCA_TP_INTERACTIVE_TAGS`; set `btca_tp_lock_notice` |

---

### 5.2 `src/gui/panels/take_profit_positions.py` (bổ sung cho mutual exclusion)

Những thay đổi **tối thiểu** cần thêm vào file này:

1. **Wrap content controls** trong `with dpg.group(tag="tp_panel_section_group"):` bên trong `build()`
2. **Thêm `tp_pos_lock_notice`** text widget (màu đỏ, wrap=-1, empty string ban đầu)
3. **Thêm `callback=self._on_enabled_checkbox_changed`** vào `dpg.add_checkbox(tag="tp_pos_enabled_input", ...)`
4. **Thêm subscription** `self._bus.subscribe("TP_EXCLUSIVE_OWNER", self._on_exclusive_owner)` vào `_bind_subscriptions()`
5. **Implement 2 methods mới**:

```python
def _on_enabled_checkbox_changed(self, _sender: Any, app_data: Any) -> None:
    owner = "tp" if bool(app_data) else None
    self._bus.publish("TP_EXCLUSIVE_OWNER", {"owner": owner})

def _on_exclusive_owner(self, payload: Any) -> None:
    data = self._payload_dict(payload)
    owner = str(data.get("owner") or "").strip().lower()
    locked = (owner == "btca")
    self._tp_set_locked(locked)

def _tp_set_locked(self, locked: bool) -> None:
    if dpg.does_item_exist("tp_panel_section_group"):
        dpg.bind_item_theme("tp_panel_section_group",
                            "tp_locked_overlay_theme" if locked else 0)
    for tag in _TP_PANEL_INTERACTIVE_TAGS:
        if dpg.does_item_exist(tag):
            dpg.configure_item(tag, enabled=not locked)
    notice = "Tab TP locked: BTCA TP đang nắm quyền." if locked else ""
    if dpg.does_item_exist("tp_pos_lock_notice"):
        dpg.set_value("tp_pos_lock_notice", notice)
```

6. **Thêm constant** ở đầu file:

```python
_TP_PANEL_INTERACTIVE_TAGS = [
    "tp_pos_enabled_input",
    "tp_pos_target_pct_input",
    "tp_pos_slippage_pct_input",
    "tp_pos_interval_sec_input",
    "tp_pos_retry_max_input",
    "tp_pos_retry_backoff_input",
    "tp_pos_start_btn",
    "tp_pos_stop_btn",
    "tp_pos_apply_btn",
]
```

---

### 5.3 `src/gui/__main__.py`

Tại dòng tạo `BTCAutoPanel` (hiện tại ~line 772), thêm `proxy` và `tp_service`. Không cần thay đổi gì khác — `control_proxy` và `tp_position_service` đã có sẵn trong scope:

```python
# TRƯỚC
PANEL_REGISTRY["btc_auto"] = btc_auto.BTCAutoPanel(
    bus=bus,
    clob_client=...,
)

# SAU
PANEL_REGISTRY["btc_auto"] = btc_auto.BTCAutoPanel(
    bus=bus,
    clob_client=...,
    proxy=control_proxy,          # đã có sẵn trong scope
    tp_service=tp_position_service,  # đã có sẵn trong scope (có thể là None)
)
```

---

## 6. DPG Tag Mapping

| Tab TP (hiện tại) | BTCA Tab (mới) |
|-------------------|----------------|
| `tp_pos_enabled_input` | `btca_tp_enabled` |
| `tp_pos_target_pct_input` | `btca_tp_target_pct` |
| `tp_pos_slippage_pct_input` | `btca_tp_slippage_pct` |
| `tp_pos_interval_sec_input` | `btca_tp_interval_sec` |
| `tp_pos_retry_max_input` | `btca_tp_retry_max` |
| `tp_pos_retry_backoff_input` | `btca_tp_retry_backoff` |
| `tp_pos_start_btn` | `btca_tp_start_btn` |
| `tp_pos_stop_btn` | `btca_tp_stop_btn` |
| `tp_pos_apply_btn` | `btca_tp_apply_btn` |
| `tp_pos_engine_state` | `btca_tp_engine_state` |
| `tp_pos_engine_reason` | `btca_tp_engine_reason` |
| `tp_pos_mode_notice` | `btca_tp_mode_notice` |
| `tp_pos_table` | `btca_tp_table` |
| `tp_pos_log_container` | `btca_tp_log_container` |

Button themes **dùng chung** (không đổi tên):
- `tp_btn_theme_green`, `tp_btn_theme_red`, `tp_btn_theme_cyan`, `tp_btn_theme_orange`, `tp_input_theme_dark`

---

## 7. Data Flow

```
TP Backend Service (PositionTakeProfitService)
        │
        │  publishes events on AppEventBus
        ▼
   TP_ENGINE_STATUS / TP_POSITIONS_UPDATED / ...
        │
        ├──► TakeProfitPositionsPanel (tab TP)
        │       renders tp_pos_* widgets
        │       checkbox ON  ──► publish TP_EXCLUSIVE_OWNER {"owner":"tp"}
        │       checkbox OFF ──► publish TP_EXCLUSIVE_OWNER {"owner":None}
        │       ◄── subscribe TP_EXCLUSIVE_OWNER:
        │             owner=="btca" → _tp_set_locked(True)  [grey-out]
        │             else          → _tp_set_locked(False) [normal]
        │
        └──► BTCAutoPanel (tab BTCA)
                renders btca_tp_* widgets
                checkbox ON  ──► publish TP_EXCLUSIVE_OWNER {"owner":"btca"}
                checkbox OFF ──► publish TP_EXCLUSIVE_OWNER {"owner":None}
                ◄── subscribe TP_EXCLUSIVE_OWNER:
                      owner=="tp" → _btca_tp_set_locked(True)  [grey-out]
                      else        → _btca_tp_set_locked(False) [normal]
```

---

## 8. Edge Cases & Risks

| Edge Case | Xử lý |
|-----------|--------|
| `tp_service` là `None` (MOCK_MODE hoặc paper mode) | `_btca_tp_apply_mode_state()` disable Start/Stop, hiển thị notice "service unavailable" |
| `tp_proxy` là `None` | `_btca_tp_on_apply()` kiểm tra `if self._tp_proxy is None: return` |
| Tab TP build trước BTCA | Themes đã tồn tại — guard `does_item_exist` trong `_ensure_button_themes` xử lý |
| Tab BTCA build trước tab TP | BTCA tự tạo themes — tab TP cũng guard → không conflict |
| Expand/collapse rows trong BTCA | `self._tp_expanded_rows` là set riêng của BTCA — không ảnh hưởng tab TP |
| Override TP per-row từ BTCA | Row detail view cần tag riêng: `btca_tp_override_input_{token_id}` v.v. |
| User tick BTCA rồi tick TP ngay (race) | Event cuối cùng trên bus thắng — `owner` bị ghi đè bởi "tp"; BTCA tự unlock, tab TP lock BTCA |
| App khởi động: cả hai OFF | `TP_EXCLUSIVE_OWNER` không được publish → cả hai bình thường, không cần init event |
| `tp_locked_overlay_theme` chưa tồn tại khi tab TP build trước BTCA | BTCA tạo theme trong `_ensure_button_themes` với guard — tab TP dùng lại an toàn |
| User bỏ tick nhưng engine đang RUNNING | `_btca_tp_on_enabled_changed` publish `owner=None` → tab TP unlock; engine vẫn chạy nhưng không còn exclusive lock |

---

## 9. Implementation Checklist

**`btc_auto.py`:**
- [ ] Thêm import `ControlProxy`
- [ ] Cập nhật `__init__()` — thêm `proxy`, `tp_service`, state vars (kể cả `_tp_locked`)
- [ ] Cập nhật `_ensure_button_themes()` — thêm TP themes + `tp_locked_overlay_theme` với guard
- [ ] Thêm constant `_BTCA_TP_INTERACTIVE_TAGS` ở đầu file
- [ ] Thêm section `AUTO TAKE PROFIT` vào `build()`, wrap trong `btca_tp_section_group`
- [ ] Thêm `btca_tp_lock_notice` text widget trước section group
- [ ] Checkbox `btca_tp_enabled` có `callback=self._btca_tp_on_enabled_changed`
- [ ] Bind themes cho `btca_tp_*` buttons sau khi build
- [ ] Implement `_btca_tp_bind_subscriptions()` — bao gồm `TP_EXCLUSIVE_OWNER`
- [ ] Implement 19 callback/render methods (16 cũ + 3 mới cho mutual exclusion)

**`take_profit_positions.py`:**
- [ ] Thêm constant `_TP_PANEL_INTERACTIVE_TAGS`
- [ ] Wrap content controls trong `with dpg.group(tag="tp_panel_section_group")`
- [ ] Thêm `tp_pos_lock_notice` text widget
- [ ] Thêm `callback=self._on_enabled_checkbox_changed` vào checkbox `tp_pos_enabled_input`
- [ ] Thêm `self._bus.subscribe("TP_EXCLUSIVE_OWNER", self._on_exclusive_owner)` vào `_bind_subscriptions()`
- [ ] Implement `_on_enabled_checkbox_changed()`, `_on_exclusive_owner()`, `_tp_set_locked()`

**`__main__.py`:**
- [ ] Truyền `proxy=control_proxy` và `tp_service=tp_position_service` vào `BTCAutoPanel`

**Verification:**
- [ ] Kiểm tra không có DPG tag nào bị duplicate
- [ ] Test: tick BTCA → tab TP grey-out → bỏ tick → tab TP normal
- [ ] Test: tick tab TP → BTCA section grey-out → bỏ tick → BTCA normal

---

## 10. Realtime M5 Assurance Addendum

Nội dung đã được tách sang tài liệu riêng: `docs/2026-04-12-btca-auto-tp-realtime-m5-assurance-design.md`.

