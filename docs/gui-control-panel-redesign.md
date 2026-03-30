# GUI Redesign — Control Panel Hub

**Ngày:** 2026-03-30
**Trạng thái:** Design đã xác nhận — sẵn sàng implement
**Tác giả:** Brainstorming session

---

## 1. Tóm tắt

Redesign **Control Panel** thành một hub tổng hợp duy nhất gồm 3 khối:

| Khối | Nội dung | Nguồn gốc |
|------|----------|-----------|
| **Config** | Kill Switch, Circuit Breaker, Risk, Toggles, Strategy | Giữ nguyên hiện tại |
| **Live Trade Monitoring** | Status, Signal Card, Signals Table, Positions, Session, Replay | Layout mượn từ Paper Panel — data từ live pipeline |
| **Logs** | Level filter, text filter, log output đầy đủ | Merge từ tab LOGS (tab bị xóa) |

**Tab PAPER giữ nguyên.** Tab LOGS bị xóa. Sidebar: `CTRL | AWS | PIPE | POS | PAPER`.

---

## 2. Hiện trạng

### 2.1 Tabs hiện tại (6 tabs)
```
CTRL | AWS | PIPE | LOGS | POS | PAPER
```

### 2.2 Control Panel hiện tại
- Left column: Kill Switch → Circuit Breaker → Risk Profile → Toggles → Strategy
- Right column: Summary Box (CURRENT CONFIG)
- Subscriptions: `CONTROL_STATUS` (3 callbacks)

### 2.3 Logs Panel hiện tại
- Level filter buttons: DEBUG / INFO / WARNING / ERROR
- Text filter input
- Log output (500 lines, circular buffer)
- Subscriptions: `LOG_LINE`, `DATA_UPDATED`, `AWS_STATUS`

### 2.4 Paper Panel (không thay đổi)
- 8 sections: Status bar, Current Signal Card, Latest Signals Table, Paper Logs, Session Info, Open Positions, Closed Positions, Martingale Replay
- Subscriptions: `PAPER_STATUS`, `PAPER_API_STATUS`, `PAPER_SIGNAL_EVENT`, `PAPER_LOG_LINE`, `LOG_LINE`, `PAPER_DATA_UPDATED`, `PAPER_RESOLVED`

### 2.5 Phát hiện kiến trúc quan trọng ⚠️
Live trading hiện dùng **SQS**, không qua `AppEventBus`:
```
Polymarket → Ingestion (SQS) → Enrichment (SQS) → Pipeline (SQS) → Execution (SQS)
```
`AppEventBus` chỉ được dùng cho paper trading và GUI internal communication.
→ **Cần thêm AppEventBus publish calls trong pipeline live** để feed data vào Live Monitoring section.

---

## 3. Target State

### 3.1 Tabs mới (5 tabs)
```
CTRL | AWS | PIPE | POS | PAPER
```
Tab `LOGS` bị xóa. Tất cả log functionality chuyển vào cuối Control Panel.

### 3.2 Layout Control Panel (vertical scroll)

```
┌─────────────────────────────────────────────────────────┐
│  CONTROL PANEL                                    [?]    │
│  ─────────────────────────────────────────────────────  │
│                                                          │
│  ┌─────────────────────────┐  ┌─────────────────────┐  │
│  │  Kill Switch            │  │  CURRENT CONFIG      │  │
│  │  Circuit Breaker        │  │  ks_status: ...      │  │
│  │  Risk Profile           │  │  cb_state: ...       │  │
│  │  [LIGHT] [BALANCED]     │  │  risk_profile: ...   │  │
│  │  [AGGRESSIVE]           │  │  dry_run: ...        │  │
│  │  ☐ Dry Run              │  │  martingale: ...     │  │
│  │  ☐ Martingale Enabled   │  │  paper: ...          │  │
│  │  ☐ Paper Mode           │  │  strategy: ...       │  │
│  │  Martingale Strategy    │  └─────────────────────┘  │
│  │  [CLASSIC ▼]            │                            │
│  └─────────────────────────┘                            │
│                                                          │
│  ══════════════ LIVE TRADING ══════════════             │
│                                                          │
│  Engine: RUNNING  Scan: IDLE  Grok: OK  Gemini: OK      │
│                                                          │
│  ┌─── Current Signal ─────────────────────────────┐    │
│  │  Market: ---   Action: ---   Confidence: ---    │    │
│  │  Phase:  ---   Agreement: ---  Source Q: ---    │    │
│  │  Profile: ---                                   │    │
│  │  Summary: ---                                   │    │
│  │  Reasons: [                                   ] │    │
│  └────────────────────────────────────────────────┘    │
│                                                          │
│  Latest Signals (last 20)                               │
│  ┌────────────────────────────────────────────────┐    │
│  │ Time │Market│Phase│Action│Conf│Agr│SrcQ│...    │    │  ← height: 220px, scrollable
│  └────────────────────────────────────────────────┘    │
│                                                          │
│  Session Info                                           │
│  Bankroll: $1,000  Allocated: $350  PnL: +$12.50       │
│  Trades: 5  Wins: 3  Losses: 2  Win Rate: 60%          │
│                                                          │
│  Open Positions                                         │
│  ┌────────────────────────────────────────────────┐    │
│  │ Market│Side│Entry│Stake│Current│PnL│Age│Expires│    │
│  └────────────────────────────────────────────────┘    │
│                                                          │
│  Closed Positions                                       │
│  ┌────────────────────────────────────────────────┐    │
│  │ Market│Side│Entry│Exit│PnL│Outcome│Duration    │    │
│  └────────────────────────────────────────────────┘    │
│                                                          │
│  Martingale Strategy Replay                             │
│  From: [2026-03-01]  To: [2026-03-30]  [Run Replay]    │
│  ┌────────────────────────────────────────────────┐    │
│  │ Strategy│Total PnL│Max DD│Win Rate│Max CL       │    │
│  └────────────────────────────────────────────────┘    │
│                                                          │
│  ══════════════════ LOGS ══════════════════════         │
│                                                          │
│  [DEBUG] [INFO] [WARNING] [ERROR]  [filter...    ]  [X] │
│  ┌────────────────────────────────────────────────┐    │
│  │ 03:25:13 INFO  market scan started...          │    │
│  │ 03:25:14 WARN  spread too high: 0.07           │    │
│  │ ...                                            │    │
│  └────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────┘
```

---

## 4. Đặc tả chi tiết từng section

### 4.1 Khối 1 — Config (giữ nguyên)

Không thay đổi bất kỳ widget hoặc logic nào.
Tất cả tags hiện tại (`ks_btn_activate`, `cb_progress`, `rp_btn_*`, v.v.) giữ nguyên.

---

### 4.2 Khối 2 — Live Trade Monitoring

**Header:**
```python
dpg.add_separator()
dpg.add_spacer(height=8)
dpg.add_text("LIVE TRADING", color=(76, 201, 240))
dpg.add_separator()
```

#### 4.2.1 Status Bar
```
Tag widgets:
  live_engine_status     — "STOPPED" / "RUNNING"
  live_scan_state        — "IDLE" / "SCANNING" / "ERROR"
  live_api_grok_status   — "IDLE" / "RUNNING" / "OK" / "ERROR"
  live_api_gemini_status — "IDLE" / "RUNNING" / "OK" / "ERROR"

Subscribe: LIVE_STATUS (xem mục 5)
Màu sắc: dùng lại _status_color() helper từ BasePanel
```

#### 4.2.2 Current Signal Card
```
Tag: live_signal_card  (child_window, border=True, height=180px)

Widgets:
  live_signal_market       — Market ID
  live_signal_phase        — ENRICHED / DECIDED
  live_signal_profile      — aggressive / balanced / light
  live_signal_action       — ENTER / SKIP (màu theo _action_color())
  live_signal_confidence   — formatted ratio
  live_signal_agreement    — formatted ratio
  live_signal_source_quality
  live_signal_summary      — text, wrap=-1
  live_signal_reasons      — multiline input, readonly, height=72px

Subscribe: LIVE_SIGNAL_EVENT (xem mục 5)
```

#### 4.2.3 Latest Signals Table
```
Container: live_latest_signals_scroll
  child_window: border=False, width=-1, height=220px

Table: live_latest_signals_table
  scrollY=True, resizable=True, row_background=True
  Columns: Time | Market | Phase | Action | Confidence | Agreement | Source Q | Profile | Reason Summary

Buffer: _live_signals list, giới hạn 20 entries
Subscribe: LIVE_SIGNAL_EVENT
```

#### 4.2.4 Session Info
```
Tag: live_session_info  (text widget, multiline display)

Hiển thị:
  Bankroll: $X,XXX.XX | Allocated: $XXX | Available: $XXX
  Total Trades: X | Wins: X | Losses: X | Win Rate: XX%
  Total PnL: ±$XX.XX | Max Drawdown: X.X%

Subscribe: DATA_UPDATED (field: session hoặc tương đương)
```

#### 4.2.5 Open Positions Table
```
Table: live_open_table
  Columns: Market | Side | Entry | Stake | Current | Unreal PnL | Age | Expires
  (layout giống paper_open_table, dùng lại _compute_age() và _compute_time_to_close())

Subscribe: DATA_UPDATED (field: positions)
```

#### 4.2.6 Closed Positions Table
```
Table: live_closed_table
  Columns: Market | Side | Entry | Exit | PnL | Outcome | Duration
  Hiển thị tối đa 200 entries gần nhất

Subscribe: DATA_UPDATED (field: closed_positions)
```

#### 4.2.7 Martingale Strategy Replay
```
Inputs:
  live_replay_from  — date input (default: month start)
  live_replay_to    — date input (default: today)
  live_btn_run_replay — "Run Replay" button

Table: live_replay_table
  Columns: Strategy | Total PnL | Max DD | Win Rate | Max Consec Loss

Logic: tái dùng MartingaleReplayEngine (đã có trong paper panel)
```

---

### 4.3 Khối 3 — Logs

**Header:**
```python
dpg.add_separator()
dpg.add_spacer(height=8)
dpg.add_text("LOGS", color=(255, 214, 10))
```

**Filter controls (horizontal group):**
```
Buttons (toggle): ctrl_log_filter_debug / _info / _warning / _error  (width=70px each)
Text input:       ctrl_log_filter_text  (hint="filter...", width=220px)
Clear button:     callback xóa buffer
```

**Log output:**
```
Tag: ctrl_log_output
  multiline input, readonly=True, width=-1, height=300px
  (tăng lên 300px so với 160px trong paper panel — đây là log chính của app)
```

**Logic:**
Copy toàn bộ từ `LogPanel`: circular buffer 500 lines, `_active_levels` set, `_filter_text`.
Tích hợp trực tiếp vào `ControlPanel` class (không import LogPanel).

**Subscriptions:**
```
LOG_LINE      → _on_ctrl_log_line()
DATA_UPDATED  → _ctrl_sync_capture()
AWS_STATUS    → _ctrl_sync_capture()
```

---

## 5. New Event Types cần thêm

### 5.1 Vấn đề
Live trading dùng SQS — AppEventBus hiện **không nhận** live signal/trade events.
Cần thêm publish calls trong pipeline để feed GUI.

### 5.2 Event Types mới

#### `LIVE_STATUS`
```python
# Published by: live trading runtime (khi có)
# Payload:
{
    "engine_state": "RUNNING" | "STOPPED",
    "scan_state": "IDLE" | "SCANNING" | "ERROR",
    "source": str,
    "timestamp": str  # ISO
}
```

#### `LIVE_SIGNAL_EVENT`
```python
# Published by: DecisionEngine (live path)
# Payload: tương tự PAPER_SIGNAL_EVENT
{
    "market_id": str,
    "phase": "ENRICHED" | "DECIDED",
    "action": "ENTER" | "SKIP" | None,
    "side": "YES" | "NO" | None,
    "stake_usdc": float | None,
    "profile": str | None,
    "sizing_mode": str | None,
    "grok_status": str,
    "grok_model": str | None,
    "confidence_score": float | None,
    "agreement_ratio": float | None,
    "source_quality": float | None,
    "reasons": list[str],
    "summary": str,
    "timestamp": str  # ISO
}
```

### 5.3 Nơi cần thêm publish calls

| File | Vị trí | Event |
|------|--------|-------|
| `src/pipeline/decision_engine.py` | `decide()` — live path | `LIVE_SIGNAL_EVENT` |
| `src/ingestion/worker.py` | scan cycle start/end | `LIVE_STATUS` |

> **Ghi chú**: Trong giai đoạn đầu implement, Live Monitoring section có thể hiển thị `"-"` placeholder nếu chưa có `LIVE_SIGNAL_EVENT`. Section vẫn functional với `DATA_UPDATED` cho positions.

---

## 6. Widget Tag Map đầy đủ

### Tags mới trong ControlPanel

| Tag | Widget | Section |
|-----|--------|---------|
| `live_engine_status` | Text | Status bar |
| `live_scan_state` | Text | Status bar |
| `live_api_grok_status` | Text | Status bar |
| `live_api_gemini_status` | Text | Status bar |
| `live_signal_card` | Child window | Signal card |
| `live_signal_market` | Text | Signal card |
| `live_signal_phase` | Text | Signal card |
| `live_signal_profile` | Text | Signal card |
| `live_signal_action` | Text | Signal card |
| `live_signal_confidence` | Text | Signal card |
| `live_signal_agreement` | Text | Signal card |
| `live_signal_source_quality` | Text | Signal card |
| `live_signal_summary` | Text | Signal card |
| `live_signal_reasons` | Input multiline | Signal card |
| `live_latest_signals_scroll` | Child window | Signals table |
| `live_latest_signals_table` | Table | Signals table |
| `live_session_info` | Text | Session info |
| `live_open_table` | Table | Open positions |
| `live_closed_table` | Table | Closed positions |
| `live_replay_from` | Input text | Replay |
| `live_replay_to` | Input text | Replay |
| `live_btn_run_replay` | Button | Replay |
| `live_replay_table` | Table | Replay |
| `ctrl_log_filter_debug` | Button | Logs |
| `ctrl_log_filter_info` | Button | Logs |
| `ctrl_log_filter_warning` | Button | Logs |
| `ctrl_log_filter_error` | Button | Logs |
| `ctrl_log_filter_text` | Input text | Logs |
| `ctrl_log_output` | Input multiline | Logs |

### Tags xóa / thay thế

| Tag cũ | Hành động |
|--------|-----------|
| `panel_logs` | Xóa (LogPanel bị remove) |
| `log_output` | Xóa (thay bằng `ctrl_log_output`) |
| `log_filter_*` | Xóa (thay bằng `ctrl_log_filter_*`) |
| `sidebar_btn_logs` | Xóa |

---

## 7. Thay đổi file

| File | Thay đổi |
|------|----------|
| `src/gui/panels/control.py` | Thêm `_build_live_monitoring_section()` và `_build_logs_section()` vào `build()`. Thêm state vars và subscription callbacks. |
| `src/gui/app.py` | Xóa `"logs"` khỏi `PANELS` list và `PANEL_LABELS`. Xóa import `LogPanel`. |
| `src/gui/panels/logs.py` | **Xóa file** (hoặc giữ nhưng không đăng ký). |
| `src/pipeline/decision_engine.py` | Thêm `bus.publish("LIVE_SIGNAL_EVENT", ...)` cho live path (optional trong phase 1). |
| `src/ingestion/worker.py` | Thêm `bus.publish("LIVE_STATUS", ...)` (optional trong phase 1). |

---

## 8. Implementation Plan

### Phase 1 — Core restructure (không cần live events)
1. Xóa `"logs"` khỏi `app.py` PANELS list
2. Thêm Logs section vào `control.py` với đầy đủ filter logic
3. Thêm `_build_live_monitoring_section()` với layout hoàn chỉnh nhưng hiển thị `"-"` placeholder
4. Wire `DATA_UPDATED` → live positions tables (reuse PositionsPanel logic)
5. Test: logs hiển thị đúng, tab LOGS biến mất, positions hiển thị từ DATA_UPDATED

### Phase 2 — Live signal events
6. Thêm `LIVE_SIGNAL_EVENT` publish trong `decision_engine.py` (live path)
7. Subscribe `LIVE_SIGNAL_EVENT` → live signal card + latest signals table
8. Test: signal card cập nhật khi có live trade decision

### Phase 3 — Status và polish
9. Thêm `LIVE_STATUS` publish trong ingestion worker
10. Subscribe `LIVE_STATUS` → status bar
11. Enable/disable live section widgets theo trạng thái paper mode (live mode = paper off)

---

## 9. Decision Log

| # | Quyết định | Alternatives đã cân nhắc | Lý do chọn |
|---|-----------|--------------------------|------------|
| 1 | Xóa tab LOGS hoàn toàn | Giữ tab LOGS + nhúng thêm vào Control | User yêu cầu merge, không nhân đôi |
| 2 | Layout vertical scroll cho Control Panel | Split layout, Sub-tabs | User chọn A — đơn giản nhất, ít code nhất |
| 3 | Mirror toàn bộ 8 sections từ Paper Panel | Chỉ mirror subset | User chọn A — Control Panel = live hub đầy đủ |
| 4 | Tab PAPER giữ nguyên | Xóa PAPER tab | User yêu cầu tách riêng paper và live |
| 5 | Widget prefix `live_` cho live monitoring | `ctrl_live_`, không có prefix | Rõ ràng, không conflict với `paper_` tags |
| 6 | Widget prefix `ctrl_log_` cho logs | Giữ `log_` prefix cũ | Tránh conflict khi LogPanel còn tồn tại trong cùng process |
| 7 | Phase 1 dùng DATA_UPDATED thay LIVE_SIGNAL_EVENT | Chờ live events sẵn mới implement | Unblock UI development, live positions đã available qua DATA_UPDATED |
| 8 | Tăng log height lên 300px (từ 160px) | Giữ 160px | Control Panel là log chính — cần nhiều không gian hơn paper logs |

---

## 10. Assumptions

- `MartingaleReplayEngine` có thể được khởi tạo trong `ControlPanel` tương tự `PaperPanel`
- `DATA_UPDATED` event payload chứa đủ thông tin session (bankroll, PnL, wins/losses) cho live session info
- `PositionsPanel` (`POS` tab) vẫn tồn tại và hoạt động độc lập — live positions hiển thị ở cả 2 nơi
- Helper methods `_compute_age()`, `_compute_time_to_close()`, `_format_ratio()` sẽ được move lên `BasePanel` để tái dùng

---

*Document này là output của brainstorming session. Ready for implementation.*

---

## 11. Task Checklist (Completed 2026-03-30)

- [x] Phase 1.1: Remove "logs" from app.py PANELS list
- [x] Phase 1.2: Merge Logs section into ControlPanel with filter + circular buffer logic
- [x] Phase 1.3: Add Live Monitoring section with full layout and placeholder-safe rendering
- [x] Phase 1.4: Wire DATA_UPDATED into live positions/session rendering
- [x] Phase 1.5: Verify LOGS tab removed and CTRL logs/positions flow works
- [x] Phase 2.6: Add LIVE_SIGNAL_EVENT publish in src/pipeline/decision_engine.py
- [x] Phase 2.7: Subscribe LIVE_SIGNAL_EVENT in ControlPanel (signal card + latest signals)
- [x] Phase 2.8: Add/verify tests for LIVE_SIGNAL_EVENT publication
- [x] Phase 3.9: Add LIVE_STATUS publish in src/ingestion/worker.py
- [x] Phase 3.10: Subscribe LIVE_STATUS in ControlPanel for status bar updates
- [x] Phase 3.11: Apply live/paper mode gating (disable live replay controls when paper mode is ON)
