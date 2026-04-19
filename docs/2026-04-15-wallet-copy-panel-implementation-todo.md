# Wallet Copy Panel Implementation To-Do

Nguon yeu cau: docs/2026-04-15-wallet-copy-panel-design.md
Ngay tao: 2026-04-15
Muc tieu: trien khai tab GUI rieng WCOPY cho wallet copy runtime, tach hoan toan khoi BTCA panel, co start/stop runtime, status, tables, log stream qua event bus.

## Definition of Done tong

- [x] Sidebar co tab `WCOPY` va switch panel hoat dong on dinh.
- [x] Co `WalletCopyPanel` theo mixin pattern (thin class, zero business logic).
- [x] Status bar hien dung `RUNNING | STOPPED | ERROR | DISABLED` + reason.
- [x] Start/Stop button goi controller `toggle_enabled()` va persist `wallet_copy.enabled` vao `control_config.yaml`.
- [x] Runtime status event `WALLET_COPY_RUNTIME_STATUS` duoc consume va sync UI state.
- [x] Log stream hien thi theo level filter `INFO | WARNING | ERROR`.
- [x] Wallet table render day du columns theo design.
- [x] Position table render day du columns theo design.
- [x] Runtime publish snapshot events `WALLET_COPY_WALLETS_UPDATE` va `WALLET_COPY_POSITIONS_UPDATE`.
- [x] Panel update du lieu bang event bus (khong poll DB).
- [x] Co unit tests cho panel callbacks/event mapping/controller toggle.
- [x] Co regression test cho app panel registry + sidebar label.

## Scope file du kien thay doi

### Files moi can tao

- [x] src/gui/panels/wallet_copy.py
- [x] src/gui/panels/wallet_copy_parts/__init__.py
- [x] src/gui/panels/wallet_copy_parts/wallet_copy_ui_mixin.py
- [x] src/gui/panels/wallet_copy_parts/wallet_copy_runtime_mixin.py
- [x] tests/gui/test_wallet_copy_panel.py
- [x] tests/gui/test_wallet_copy_runtime_controller.py

### Files hien co can sua

- [x] src/gui/app.py
- [x] src/gui/panels/__init__.py
- [x] src/gui/__main__.py
- [x] src/btc_auto/wallet_copy/runtime.py

### Tai lieu can cap nhat

- [ ] docs/2026-04-15-wallet-copy-panel-design.md (link implementation status neu can)
- [x] docs/2026-04-15-wallet-copy-panel-implementation-todo.md (file nay)

## Phase 0 - Alignment va implementation contract

- [x] Chot panel naming + tag namespace de tranh trung voi panel khac.
- [x] Chot event payload schema cuoi cung:
- [x] - `WALLET_COPY_RUNTIME_STATUS`: `{state, reason, enabled}`
- [x] - `WALLET_COPY_WALLETS_UPDATE`: `{wallets: list[dict]}`
- [x] - `WALLET_COPY_POSITIONS_UPDATE`: `{positions: list[dict]}`
- [x] - `LOG_LINE` scope=`wallet_copy`: `{scope, source, level, message}`
- [x] Chot lock policy Start/Stop button trong luc request dang xu ly.
- [x] Chot max log lines giu trong memory (de xuat: 400, giong pattern TP panel).

Exit criteria Phase 0:

- [x] Co payload contract ro rang de panel/runtime test theo cung schema.

## Phase 1 - Panel scaffold va app wiring

### 1.1 Tao wallet copy panel scaffold

- [x] Tao thin class `WalletCopyPanel(WalletCopyUIMixin, WalletCopyRuntimeMixin, BasePanel)` trong `src/gui/panels/wallet_copy.py`.
- [x] Panel `__init__` nhan:
- [x] - `bus: AppEventBus`
- [x] - `controller: _WalletCopyRuntimeController`
- [x] - `control_config_path: Path`
- [x] Dam bao panel tag root la `panel_wallet_copy`.

### 1.2 Export panel module

- [x] Bo sung import `wallet_copy` vao `src/gui/panels/__init__.py`.
- [x] Them `wallet_copy` vao `__all__`.

### 1.3 App sidebar wiring

- [x] Them `wallet_copy` vao `PANELS` trong `src/gui/app.py`.
- [x] Them `PANEL_LABELS["wallet_copy"] = "WCOPY"`.
- [x] Verify thu tu panel theo design (sau `paper` la `wallet_copy` hoac vi tri user muon).

### 1.4 Main registry wiring

- [x] Import module `wallet_copy` trong `src/gui/__main__.py`.
- [x] Dang ky `PANEL_REGISTRY["wallet_copy"] = wallet_copy.WalletCopyPanel(...)`.
- [x] Truyen dung `wallet_copy_controller` + `Path("control_config.yaml")`.

Exit criteria Phase 1:

- [x] App boot thanh cong, sidebar co nut `WCOPY`, khong crash khi switch tab.

## Phase 2 - UI layout (WalletCopyUIMixin)

### 2.1 Status bar

- [x] Tao status group ngang gom:
- [x] - Label co dinh `WALLET COPY`
- [x] - Text status dong `wc_status_text`
- [x] - Nut `START` tag `wc_btn_start`
- [x] - Nut `STOP` tag `wc_btn_stop`
- [x] Them `_refresh_status_bar()` map color theo state:
- [x] - RUNNING -> (100, 220, 100)
- [x] - STOPPED -> (160, 160, 160)
- [x] - ERROR -> (220, 80, 80)
- [x] - DISABLED -> (120, 120, 120)

### 2.2 Tab Wallets

- [x] Tao table `wc_wallets_table` voi columns:
- [x] - address
- [x] - score
- [x] - win_rate
- [x] - roi_90d
- [x] - total_trades
- [x] - tracked
- [x] - disqualified
- [x] - reason
- [x] Tao helper `_refresh_wallets_table()` theo snapshot replace.

### 2.3 Tab Positions

- [x] Tao table `wc_positions_table` voi columns:
- [x] - market_id
- [x] - side
- [x] - stake_usdc
- [x] - wallet
- [x] - status
- [x] - opened_at
- [x] - closes_at
- [x] - pnl_usdc
- [x] Tao helper `_refresh_positions_table()` theo snapshot replace.

### 2.4 Tab Log

- [x] Tao filter buttons:
- [x] - `wc_filter_info`
- [x] - `wc_filter_warn`
- [x] - `wc_filter_error`
- [x] Tao `child_window` log container `wc_log_container`.
- [x] Tao helper `_refresh_log_view()` + auto scroll cuoi.
- [x] Map log level color:
- [x] - info -> (200, 200, 200)
- [x] - warning -> (220, 180, 60)
- [x] - error -> (220, 80, 80)
- [x] - debug -> (120, 120, 120)

Exit criteria Phase 2:

- [x] UI render du 3 tab + status bar dung layout, khong loi DPG tags.

## Phase 3 - Runtime mixin state + callbacks

### 3.1 In-memory state

- [x] Khai bao fields trong mixin:
- [x] - `_wc_status: str`
- [x] - `_wc_status_reason: str`
- [x] - `_wc_wallets: list[dict[str, Any]]`
- [x] - `_wc_positions: list[dict[str, Any]]`
- [x] - `_wc_logs: deque[tuple[str, tuple[int, int, int]]]`
- [x] - `_wc_log_filter: str`
- [x] - `_wc_btn_locked: bool`

### 3.2 Start/Stop callbacks

- [x] Implement `_on_start()`:
- [x] - lock buttons
- [x] - disable `wc_btn_start`, `wc_btn_stop`
- [x] - goi `self._controller.toggle_enabled(True, self._config_path)`
- [x] Implement `_on_stop()` voi flow tuong tu `False`.

### 3.3 Runtime status callback

- [x] Implement `_on_runtime_status(payload)`:
- [x] - cap nhat status + reason
- [x] - unlock buttons
- [x] - enable lai start/stop
- [x] - refresh status bar

### 3.4 Data callbacks

- [x] Implement `_on_wallets_update(payload)`:
- [x] - parse list `wallets`
- [x] - replace `_wc_wallets`
- [x] - refresh table
- [x] Implement `_on_positions_update(payload)`:
- [x] - parse list `positions`
- [x] - replace `_wc_positions`
- [x] - refresh table

### 3.5 Log callback

- [x] Implement `_on_log_line(payload)`:
- [x] - bo qua neu scope khong phai `wallet_copy`
- [x] - map level -> color
- [x] - append vao deque maxlen
- [x] - render theo filter hien tai

Exit criteria Phase 3:

- [x] Button va data state trong panel dong bo 1-1 voi event payload.

## Phase 4 - Event subscription wiring trong panel

- [x] Subscribe cac events trong panel init/build:
- [x] - `WALLET_COPY_RUNTIME_STATUS`
- [x] - `WALLET_COPY_WALLETS_UPDATE`
- [x] - `WALLET_COPY_POSITIONS_UPDATE`
- [x] - `LOG_LINE`
- [x] Dam bao callback idempotent, khong duplicate subscribe khi panel show/hide.
- [x] Dam bao payload parse an toan khi payload loi kieu.

Exit criteria Phase 4:

- [x] Event tu bus den panel de update UI real-time khong can polling.

## Phase 5 - Controller toggle_enabled trong __main__.py

- [x] Them method `toggle_enabled(self, enabled: bool, config_path: Path) -> None` vao `_WalletCopyRuntimeController`.
- [x] Trong method:
- [x] - read yaml
- [x] - update `wallet_copy.enabled`
- [x] - write yaml
- [x] - refresh `self._config` tu file moi
- [x] - neu `enabled=True` va chua co runtime -> tao `WalletCopyRuntime(config=self._config)`
- [x] - neu `enabled=False` -> goi `stop()`
- [x] - neu `enabled=True` -> goi `start()`
- [x] Publish status event sau toggle voi state/reason phu hop.

Exit criteria Phase 5:

- [x] Toggle tu UI persist dung file config va start/stop runtime dung y.

## Phase 6 - Runtime event publish bo sung

### 6.1 Wallet snapshot event

- [x] Trong `WalletCopyRuntime._rescore_and_update_tracked()` publish:
- [x] - event `WALLET_COPY_WALLETS_UPDATE`
- [x] - payload snapshot full list wallets
- [x] Chuan hoa field names phu hop columns table.

### 6.2 Position snapshot event

- [x] Publish `WALLET_COPY_POSITIONS_UPDATE` sau cac diem thay doi state:
- [x] - sau `record_copy_position_open(...)`
- [x] - sau `close_copy_position(...)`
- [x] - sau `_reconcile_unresolved_positions()` khi co settle
- [x] Tao helper `_publish_positions_snapshot()` de gom logic.

### 6.3 Runtime status event consistency

- [x] Dam bao lifecycle start/stop/error/disabled deu publish `WALLET_COPY_RUNTIME_STATUS` day du.
- [x] Dam bao reason ro rang, de panel hien thi va debug.

Exit criteria Phase 6:

- [x] Panel nhan duoc snapshots day du va khong can query truc tiep repository.

## Phase 7 - Table refresh strategy va performance guard

- [x] Wallet table refresh theo replace-all rows (`delete_item(..., children_only=True, slot=1)`).
- [x] Position table refresh theo replace-all rows.
- [x] Gioi han so log hien thi de tranh lag UI.
- [x] Coerce gia tri float/time de hien thi on dinh (khong crash khi null/invalid).

Exit criteria Phase 7:

- [x] Update lien tuc van muot voi payload real-time thong thuong.

## Phase 8 - Test plan

### 8.1 Unit tests panel

- [x] test_build_wallet_copy_panel_renders_status_tabs_tables
- [x] test_runtime_status_event_updates_status_text_and_color
- [x] test_start_stop_callbacks_lock_buttons_and_call_controller
- [x] test_log_line_scope_wallet_copy_only
- [x] test_log_filter_info_warning_error
- [x] test_wallets_update_replaces_rows
- [x] test_positions_update_replaces_rows

### 8.2 Unit tests controller

- [x] test_toggle_enabled_true_persists_yaml_and_starts_runtime
- [x] test_toggle_enabled_false_persists_yaml_and_stops_runtime
- [x] test_toggle_enabled_creates_runtime_when_missing
- [x] test_toggle_enabled_handles_yaml_missing_wallet_copy_block

### 8.3 Runtime event tests

- [x] test_rescore_publishes_wallets_snapshot_event
- [x] test_open_position_publishes_positions_snapshot_event
- [x] test_close_position_publishes_positions_snapshot_event

### 8.4 Regression tests app wiring

- [x] test_app_panels_contains_wallet_copy
- [x] test_panel_labels_contains_wcopy
- [x] test_main_registers_wallet_copy_panel

Exit criteria Phase 8:

- [x] Test suite lien quan panel/controller/runtime events pass.

## Phase 9 - Manual QA checklist

- [ ] Mo app, thay nut `WCOPY` tren sidebar.
- [ ] Chuyen tab qua lai giua `BTCA` va `WCOPY` khong crash.
- [ ] Khi `wallet_copy.enabled=false`, status hien `DISABLED`.
- [ ] Bam START, file `control_config.yaml` doi sang `wallet_copy.enabled=true`.
- [ ] Bam STOP, file `control_config.yaml` doi sang `wallet_copy.enabled=false`.
- [ ] Khi runtime RUNNING, status xanh va logs vao dung filter.
- [ ] Wallet table cap nhat sau scanner/rescore event.
- [ ] Positions table cap nhat sau open/close/reconcile.
- [ ] Bam START/STOP lien tiep nhanh khong bi race/double-run.

Exit criteria Phase 9:

- [ ] QA pass tren local dashboard voi runtime that.

## Open questions can chot truoc khi code

- [x] `WalletCopyRuntime` se publish event qua event bus nao? (inject bus vao constructor hay callback publisher?)
- [x] Gioi han so rows wallets hien thi tren table la bao nhieu (theo `track_top_n` hay full profile list)? -> Chot: hien thi full snapshot `wallets` tu runtime (khong cat theo `track_top_n` o layer UI).
- [x] Can pagination/sorting local cho table wallets ngay phase nay khong? -> Chot: khong; defer sang phase sau neu so dong lon (vi du >500) gay lag.
- [x] `toggle_enabled()` co can reload toan bo config runtime hay chi cap nhat truong enabled?

## Rollback plan

- [ ] Neu panel moi gay regression GUI, co the disable bang cach bo `wallet_copy` khoi `PANELS` tam thoi.
- [ ] Neu runtime event publish gay noisy logs, fallback ve status + log only, defer wallets/positions snapshot sang patch sau.
- [ ] Giu nguyen behavior BTCA panel, khong doi logic cu.
