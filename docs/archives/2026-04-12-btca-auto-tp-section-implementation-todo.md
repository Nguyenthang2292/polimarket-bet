# BTCA Auto TP Section Implementation To-Do

Nguon yeu cau: docs/2026-04-12-btca-auto-tp-section-design.md
Ngay tao: 2026-04-12
Muc tieu: them section AUTO TAKE PROFIT vao tab BTCA, dung chung TP backend service voi tab TP, va bo sung mutual exclusion 2 chieu giua BTCA TP va tab TP.

## Definition of Done tong

- [x] Section AUTO TAKE PROFIT hien dung vi tri trong BTCA tab (duoi SESSION CONFIG, tren SIGNAL CONFIG).
- [x] BTCA TP controls hoat dong voi tp_position_service + control_proxy co san.
- [x] BTCA TP co engine status, positions table (all positions), va TP logs.
- [x] Khong co conflict DPG tag voi tab TP (`btca_tp_*` tach biet voi `tp_pos_*`).
- [x] Mutual exclusion 2 chieu hoat dong qua event `TP_EXCLUSIVE_OWNER`.
- [x] Panel bi lock duoc grey-out va disable interaction dung yeu cau UX.
- [x] Checkbox enable cua ca 2 panel trigger lock/unlock ngay (khong cho Start/Apply).
- [x] __main__.py truyen dependency day du cho BTCA panel (`proxy`, `tp_service`).
- [x] Khong them Polymarket link checker trong section nay.
- [ ] Manual verification pass cho ca hai panel trong cac tinh huong lock/unlock.

## Scope file du kien thay doi

### Files can sua

- [x] src/gui/panels/btc_auto.py
- [x] src/gui/panels/take_profit_positions.py
- [x] src/gui/__main__.py

### Files moi (tai lieu)

- [x] docs/2026-04-12-btca-auto-tp-section-design.md
- [x] docs/2026-04-12-btca-auto-tp-section-implementation-todo.md

## Phase 0 - Alignment va baseline

- [x] Doc lai design va khoa scope/non-goals.
- [x] Xac nhan event names su dung lai event TP hien co:
- [x] - TP_ENGINE_STATUS
- [x] - TP_POSITIONS_UPDATED
- [x] - TP_POSITION_TRIGGERED
- [x] - TP_POSITION_CLOSE_RESULT
- [x] - CONTROL_STATUS
- [x] - LOG_LINE
- [x] Them event moi cho mutual exclusion:
- [x] - TP_EXCLUSIVE_OWNER
- [x] Xac nhan dependency co san trong __main__.py:
- [x] - control_proxy
- [x] - tp_position_service

Exit criteria Phase 0:
- [x] Da thong nhat implementation order va acceptance checklist.

## Phase 1 - BTCA panel dependency wiring

- [x] Cap nhat constructor BTCAutoPanel:
- [x] - them tham so `proxy: ControlProxy | None = None`
- [x] - them tham so `tp_service: object | None = None`
- [x] Bo sung state vars TP trong BTCA panel:
- [x] - _tp_proxy
- [x] - _tp_service
- [x] - _tp_engine_state
- [x] - _tp_engine_reason
- [x] - _tp_positions
- [x] - _tp_expanded_rows
- [x] - _tp_logs (deque)
- [x] - _tp_locked
- [x] Them constant list widget interactive cho lock logic:
- [x] - _BTCA_TP_INTERACTIVE_TAGS

Exit criteria Phase 1:
- [x] BTCA panel co du state/dependency de goi TP backend ma khong tao service moi.

## Phase 2 - Build UI section AUTO TAKE PROFIT trong BTCA

- [x] Chen section dung vi tri trong build() (duoi SESSION CONFIG, tren SIGNAL CONFIG).
- [x] Them text title `AUTO TAKE PROFIT`.
- [x] Them notice lock tag `btca_tp_lock_notice`.
- [x] Boc toan bo section trong group `btca_tp_section_group`.

### Controls row

- [x] Checkbox `btca_tp_enabled` (co callback `_btca_tp_on_enabled_changed`).
- [x] Input `btca_tp_target_pct`.
- [x] Input `btca_tp_slippage_pct`.

### Runtime config row

- [x] Input `btca_tp_interval_sec`.
- [x] Input `btca_tp_retry_max`.
- [x] Input `btca_tp_retry_backoff`.
- [x] Buttons:
- [x] - `btca_tp_start_btn`
- [x] - `btca_tp_stop_btn`
- [x] - `btca_tp_apply_btn`

### Engine status row

- [x] Text `btca_tp_engine_state`.
- [x] Text `btca_tp_engine_reason`.
- [x] Text `btca_tp_mode_notice`.

### Positions table

- [x] Tao table `btca_tp_table` voi 13 columns theo design.
- [x] Xac nhan table hien tat ca positions (khong filter symbol).

### Logs

- [x] Tao child window `btca_tp_log_container`.
- [x] Hien section title `TP Logs`.

Exit criteria Phase 2:
- [x] UI section AUTO TAKE PROFIT render day du va khong trung tag voi tab TP.

## Phase 3 - BTCA callbacks va render pipeline

- [x] Implement `_btca_tp_bind_subscriptions()` (bao gom TP_EXCLUSIVE_OWNER).
- [x] Implement `_btca_tp_sync_controls()`.
- [x] Implement `_btca_tp_render_engine_status()`.
- [x] Implement `_btca_tp_render_positions()`.
- [x] Implement `_btca_tp_render_logs()`.
- [x] Implement `_btca_tp_append_log(msg, level)`.
- [x] Implement `_btca_tp_apply_mode_state()`.

### Service actions

- [x] Implement `_btca_tp_on_apply()` (doc values `btca_tp_*`, apply qua proxy).
- [x] Implement `_btca_tp_on_start()` (apply + enable service).
- [x] Implement `_btca_tp_on_stop()` (disable service).
- [x] Implement `_btca_tp_set_service_enabled(enabled)`.

### Event handlers

- [x] `_btca_tp_on_engine_status(payload)`.
- [x] `_btca_tp_on_positions_updated(payload)`.
- [x] `_btca_tp_on_position_triggered(payload)`.
- [x] `_btca_tp_on_position_close_result(payload)`.
- [x] `_btca_tp_on_control_status(payload)`.
- [x] `_btca_tp_on_log_line(payload)` (filter scope take_profit_position).

Exit criteria Phase 3:
- [x] BTCA section co the apply/start/stop va render state dong bo voi TP backend events.

## Phase 4 - Mutual exclusion 2 chieu (BTCA <-> TP)

### 4.1 Theme va lock mechanism

- [x] Trong BTCA `_ensure_button_themes()`:
- [x] - guard tao shared TP button themes neu chua ton tai
- [x] - guard tao `tp_input_theme_dark` neu chua ton tai
- [x] - tao lock overlay theme `tp_locked_overlay_theme` neu chua ton tai
- [x] Implement `_btca_tp_set_locked(locked)`:
- [x] - bind/unbind theme cho `btca_tp_section_group`
- [x] - disable/enable `_BTCA_TP_INTERACTIVE_TAGS`
- [x] - set text `btca_tp_lock_notice`

### 4.2 BTCA ownership publish/subscription

- [x] Implement `_btca_tp_on_enabled_changed(sender, app_data)`:
- [x] - checked -> publish `TP_EXCLUSIVE_OWNER {owner: "btca"}`
- [x] - unchecked -> publish `TP_EXCLUSIVE_OWNER {owner: None}`
- [x] Implement `_btca_tp_on_exclusive_owner(payload)`:
- [x] - owner == "tp" -> lock BTCA TP
- [x] - owner != "tp" -> unlock BTCA TP

### 4.3 TakeProfitPositionsPanel bo sung lock logic

- [x] Them constant `_TP_PANEL_INTERACTIVE_TAGS`.
- [x] Boc controls tab TP trong group `tp_panel_section_group`.
- [x] Them text `tp_pos_lock_notice`.
- [x] Them callback cho checkbox `tp_pos_enabled_input` -> `_on_enabled_checkbox_changed`.
- [x] Trong `_bind_subscriptions()` them `TP_EXCLUSIVE_OWNER`.
- [x] Implement `_on_enabled_checkbox_changed(sender, app_data)`:
- [x] - checked -> publish owner `tp`
- [x] - unchecked -> publish owner `None`
- [x] Implement `_on_exclusive_owner(payload)`:
- [x] - owner == "btca" -> lock tab TP
- [x] - owner != "btca" -> unlock tab TP
- [x] Implement `_tp_set_locked(locked)`:
- [x] - bind/unbind `tp_locked_overlay_theme` cho `tp_panel_section_group`
- [x] - disable/enable `_TP_PANEL_INTERACTIVE_TAGS`
- [x] - set `tp_pos_lock_notice`

Exit criteria Phase 4:
- [x] Tick checkbox o mot panel se lock panel con lai ngay lap tuc theo huong doi xung.

## Phase 5 - __main__.py wiring

- [x] Cap nhat khoi tao BTCA panel trong PANEL_REGISTRY:
- [x] - truyen `proxy=control_proxy`
- [x] - truyen `tp_service=tp_position_service`
- [x] Dam bao khong thay doi behavior panel khac.

Exit criteria Phase 5:
- [x] BTCA panel nhan duoc dependency TP backend runtime.

## Phase 6 - Verification checklist

### Functional verification

- [ ] BTCA section render day du controls/status/table/log.
- [ ] BTCA apply/start/stop tac dong den TP backend dung nhu tab TP.
- [ ] Positions table BTCA hien all positions.
- [ ] Logs BTCA cap nhat khi TP trigger/close result.

### Mutual exclusion verification

- [ ] Tick BTCA `btca_tp_enabled` -> tab TP bi grey-out + disable controls.
- [ ] Untick BTCA `btca_tp_enabled` -> tab TP unlock.
- [ ] Tick TP `tp_pos_enabled_input` -> BTCA TP bi grey-out + disable controls.
- [ ] Untick TP `tp_pos_enabled_input` -> BTCA TP unlock.
- [ ] Race scenario: tick BTCA roi tick TP nhanh -> owner cuoi cung (tp) co hieu luc.

### Build-order safety

- [ ] Build TP truoc BTCA: khong loi duplicate theme.
- [ ] Build BTCA truoc TP: khong loi duplicate theme.

## Phase 7 - Regression guard

- [x] Khong doi API event payload cu cua TP service.
- [x] Khong conflict tags voi tp_pos_*.
- [x] Khong crash khi `tp_service is None`.
- [x] Khong crash khi `tp_proxy is None`.
- [x] Khong them link checker vao BTCA TP section.

## Khong duoc lam (non-goals)

- [x] Khong implement Polymarket link checker trong section nay.
- [x] Khong tao TP backend service moi cho BTCA.
- [x] Khong doi event names TP hien co (ngoai viec bo sung TP_EXCLUSIVE_OWNER).
- [x] Khong filter BTCA positions theo symbol.

## Milestones de giao viec

### M1 - UI scaffold + dependencies

- [x] Hoan tat Phase 1 + Phase 2

### M2 - BTCA TP runtime integration

- [x] Hoan tat Phase 3 + Phase 5

### M3 - Mutual exclusion 2 chieu

- [x] Hoan tat Phase 4

### M4 - Verification + hardening

- [ ] Hoan tat Phase 6 + Phase 7

## Tieu chi nghiem thu cuoi

- [ ] Hoan tat toan bo checklist M1 -> M4.
- [ ] Khong co DPG duplicate tag/theme crash.
- [ ] BTCA TP va TP tab lock/unlock doi xung dung theo event owner.
- [ ] Hien thi data TP dong bo giua hai tab tren cung event stream.