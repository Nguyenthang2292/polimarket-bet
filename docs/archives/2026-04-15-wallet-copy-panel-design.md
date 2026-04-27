# Wallet Copy Trade — GUI Panel Design

**Nguồn yêu cầu:** Brainstorming session 2026-04-15  
**Ngày tạo:** 2026-04-15  
**Mục tiêu:** Tách wallet copy-trade runtime thành tab GUI riêng (`WCOPY`) trong DearPyGui dashboard, tách hoàn toàn khỏi tab BTCA.

---

## Context & Motivation

Wallet copy-trade runtime (`WalletCopyRuntime`) hiện chạy **ẩn hoàn toàn** dưới dạng daemon thread trong `_WalletCopyRuntimeController`. Không có UI visibility, không có log hiển thị, không có cách start/stop thủ công từ dashboard.

- Runtime wired tại: `src/gui/__main__.py:710`
- Start tại: `src/gui/__main__.py:735`
- `PANEL_REGISTRY` không có entry cho `wallet_copy`

---

## Definition of Done

- Tab `WCOPY` xuất hiện trên sidebar
- Hiển thị runtime status (RUNNING / STOPPED / ERROR / DISABLED)
- Nút Start/Stop persist `wallet_copy.enabled` vào `control_config.yaml`
- Log stream với filter theo level (INFO / WARNING / ERROR)
- Bảng tracked wallets đầy đủ columns
- Bảng copy positions đầy đủ columns
- Data nhận qua event bus (không poll DynamoDB)

---

## Architecture

### Class hierarchy

```python
class WalletCopyPanel(WalletCopyUIMixin, WalletCopyRuntimeMixin, BasePanel):
    """Thin class — zero logic, chỉ kết hợp mixins."""
    pass
```

Giống hệt pattern `BTCAutoPanel(BTCAutoUIMixin, BTCAutoRuntimeMixin, ..., BasePanel)`.

### File structure

```
src/gui/panels/wallet_copy_parts/
    __init__.py
    wallet_copy_ui_mixin.py        ← build() layout: status bar, tab bar, tables, log
    wallet_copy_runtime_mixin.py   ← event subscriptions, in-memory state, callbacks

src/gui/panels/wallet_copy.py      ← WalletCopyPanel (thin class)
```

### Modified files

| File | Thay đổi |
|---|---|
| `src/gui/app.py` | Thêm `"wallet_copy"` vào `PANELS` + `PANEL_LABELS` |
| `src/gui/__main__.py` | Register `WalletCopyPanel`, thêm `toggle_enabled()` vào controller |
| `src/btc_auto/wallet_copy/runtime.py` | Publish 2 events mới |

---

## In-memory State (WalletCopyRuntimeMixin)

```python
_wc_status: str                          # RUNNING / STOPPED / ERROR / DISABLED
_wc_status_reason: str                   # reason từ event
_wc_wallets: list[dict]                  # snapshot tracked wallets
_wc_positions: list[dict]                # snapshot copy positions
_wc_logs: deque[tuple[str, color]]       # log lines với màu
_wc_log_filter: str                      # "INFO" | "WARNING" | "ERROR"
_wc_btn_locked: bool                     # tránh double-click Start/Stop
```

---

## Event Flow

### Events subscribe (đã có)

| Event | Payload | Xử lý |
|---|---|---|
| `WALLET_COPY_RUNTIME_STATUS` | `{state, reason, enabled}` | Update status bar, unlock buttons |
| `LOG_LINE` (scope=`wallet_copy`) | `{scope, source, level, message}` | Append log với filter level |

### Events mới cần thêm vào `WalletCopyRuntime`

| Event | Payload | Publish khi |
|---|---|---|
| `WALLET_COPY_WALLETS_UPDATE` | `{wallets: list[dict]}` | Sau `_rescore_and_update_tracked()` hoàn thành |
| `WALLET_COPY_POSITIONS_UPDATE` | `{positions: list[dict]}` | Sau `record_copy_position_open()`, `close_copy_position()`, `_reconcile_unresolved_positions()` settle |

**Refresh strategy:** Payload là **snapshot đầy đủ** (replace toàn bộ list, không phải diff) — tránh desync giữa UI và backend state.

### Flow diagram

```
WalletCopyRuntime          EventBus              WalletCopyPanel
  │─rescore done─────────→ WALLETS_UPDATE ──────→ _on_wallets_update()
  │─position change──────→ POSITIONS_UPDATE ────→ _on_positions_update()
  │─status change────────→ RUNTIME_STATUS ───────→ _on_runtime_status()
  │─log line─────────────→ LOG_LINE ─────────────→ _on_log_line()

Panel ──Start/Stop──→ _WalletCopyRuntimeController.toggle_enabled(bool)
                              │─ read yaml
                              │─ set wallet_copy.enabled
                              │─ write yaml
                              └─ start() / stop() thread
```

---

## UI Layout (DearPyGui widget tree)

```
WalletCopyPanel (tag="panel_wallet_copy")
├── [Group horizontal] Status bar
│     ├── Text: "WALLET COPY"              (static label)
│     ├── Text: "● RUNNING"               (tag="wc_status_text", color động)
│     ├── Spacer
│     ├── Button: "START"                 (tag="wc_btn_start", callback=_on_start)
│     └── Button: "STOP"                  (tag="wc_btn_stop",  callback=_on_stop)
│
├── [Separator]
│
└── [Tab bar]
      ├── Tab "Wallets"
      │     └── Table (tag="wc_wallets_table", scrollable, resizable)
      │           Columns:
      │             address | score | win_rate | roi_90d
      │             total_trades | tracked | disqualified | reason
      │
      ├── Tab "Positions"
      │     └── Table (tag="wc_positions_table", scrollable, resizable)
      │           Columns:
      │             market_id | side | stake_usdc | wallet
      │             status | opened_at | closes_at | pnl_usdc
      │
      └── Tab "Log"
            ├── [Group horizontal] Filter buttons
            │     ├── Button: "INFO"    (tag="wc_filter_info")
            │     ├── Button: "WARN"    (tag="wc_filter_warn")
            │     └── Button: "ERROR"   (tag="wc_filter_error")
            └── child_window (tag="wc_log_container", auto_scroll=True)
                  └── Text items appended động (màu theo level)
```

### Status text colors

| State | Color (RGB) |
|---|---|
| RUNNING | (100, 220, 100) — green |
| STOPPED | (160, 160, 160) — grey |
| ERROR | (220, 80, 80) — red |
| DISABLED | (120, 120, 120) — dim grey |

### Log level colors

| Level | Color |
|---|---|
| info | (200, 200, 200) |
| warning | (220, 180, 60) |
| error | (220, 80, 80) |
| debug | (120, 120, 120) |

---

## Start/Stop Implementation

### `toggle_enabled()` — thêm vào `_WalletCopyRuntimeController`

```python
def toggle_enabled(self, enabled: bool, config_path: Path) -> None:
    """Ghi wallet_copy.enabled vào yaml rồi start/stop thread."""
    import yaml
    path = Path(config_path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    wc = raw.setdefault("wallet_copy", {})
    wc["enabled"] = enabled
    path.write_text(yaml.dump(raw, allow_unicode=True), encoding="utf-8")
    if enabled:
        self.start()
    else:
        self.stop()
```

### Panel callbacks

```python
# WalletCopyRuntimeMixin
def _on_start(self) -> None:
    self._wc_btn_locked = True
    dpg.disable_item("wc_btn_start")
    dpg.disable_item("wc_btn_stop")
    self._controller.toggle_enabled(True, self._config_path)

def _on_stop(self) -> None:
    self._wc_btn_locked = True
    dpg.disable_item("wc_btn_start")
    dpg.disable_item("wc_btn_stop")
    self._controller.toggle_enabled(False, self._config_path)

def _on_runtime_status(self, payload: dict) -> None:
    self._wc_status = payload.get("state", "UNKNOWN")
    self._wc_status_reason = payload.get("reason", "")
    self._wc_btn_locked = False
    dpg.enable_item("wc_btn_start")
    dpg.enable_item("wc_btn_stop")
    self._refresh_status_bar()
```

---

## Table Refresh Strategy

Mỗi khi nhận `WALLET_COPY_WALLETS_UPDATE` hoặc `WALLET_COPY_POSITIONS_UPDATE`:

1. Update in-memory list (`_wc_wallets` / `_wc_positions`)
2. Xóa toàn bộ rows cũ: `dpg.delete_item("wc_wallets_table", children_only=True, slot=1)`
3. Re-render từ snapshot mới

Pattern giống `_refresh_tp_table()` trong `BTCAutoTPMixin`.

## Pagination / Sort / Filter

See [2026-04-15-wallet-copy-panel-pagination-design.md](2026-04-15-wallet-copy-panel-pagination-design.md) for the extracted pagination, sort, and filter design.

---

## Wiring trong `__main__.py`

```python
from src.gui.panels import wallet_copy

# Sau khi wallet_copy_controller được tạo:
PANEL_REGISTRY["wallet_copy"] = wallet_copy.WalletCopyPanel(
    bus=bus,
    controller=wallet_copy_controller,
    control_config_path=Path("control_config.yaml"),
)
```

---

## `app.py` changes

```python
PANELS = ["control", "tp", "iching", "btc_auto", "hedge", "pipeline", "paper", "wallet_copy"]

PANEL_LABELS = {
    ...existing...,
    "wallet_copy": "WCOPY",
}
```

---

## Non-goals

- Không có config editor trên UI (sửa qua file trực tiếp)
- Không có chart/visualization cho wallet performance
- Không backfill data khi tab mở (chỉ nhận event từ lúc khởi động app)
- Không thay đổi logic `BTCAutoPanel`

---

## Decision Log

| Quyết định | Alternatives | Lý do chọn |
|---|---|---|
| Mixin pattern (2 file parts) | Flat single file | User chọn; dễ mở rộng thêm config editor, chart sau |
| Event bus only (no DynamoDB poll) | Poll DynamoDB, hybrid | Lightweight; tránh thêm query load |
| Snapshot replace (không diff) | Incremental diff | Tránh desync giữa UI và runtime state |
| `toggle_enabled()` trong controller | Panel ghi yaml trực tiếp | Tách concern: panel không biết về thread lifecycle |
| Tab bar (Wallets / Positions / Log) | Stacked sections | 3 data stream, tab tránh UI chật hẹp |
| Server-side pagination + multi-sort | Client-side paging | Giữ UI ổn định khi bootstrap lớn và dữ liệu đổi liên tục |
| Button lock sau click | Không lock | Tránh double-click gây race condition start/stop |
| Sidebar label `WCOPY` | `COPY`, `WBOT` | User chọn; phân biệt rõ với các tab khác |

---

## Open Questions

- [x] `WalletCopyRuntime.run()` có access đến `event_bus` không, hay cần inject qua constructor? -> Chốt: inject qua constructor (runtime nhận `event_bus` từ `_WalletCopyRuntimeController`).
- [x] Số lượng wallets tối đa hiển thị trong table? -> Chốt: UI không giới hạn bởi `track_top_n`; `track_top_n` mặc định là `10`, `scanner.top_wallet_limit` là `500`.
- [x] Có cần pagination cho bảng wallets không nếu có 500 wallets từ Dune bootstrap? -> Chốt: có, dùng server-side offset pagination cho cả `Wallets` và `Positions`.
