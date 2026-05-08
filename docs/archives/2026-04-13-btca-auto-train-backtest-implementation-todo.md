# BTCA Auto Train & Backtest Implementation To-Do

Nguon yeu cau: docs/2026-04-13-btca-auto-train-backtest-design.md
Ngay tao: 2026-04-13
Muc tieu: trien khai che do auto train/backtest cho BTCA theo pipeline theo lich `backtest -> train -> hot-reload model`, co lock tao lenh moi trong luc job chay, stop session khi auto job fail, va persist config vao control_config.yaml.

## Definition of Done tong

- [x] UI BTCA co toggle `Auto Train & Backtest` + input interval theo gio + status labels day du.
- [x] Gia tri auto mode (`enabled`, `interval_hours`) duoc parse/persist trong `control_config.yaml`.
- [x] Auto scheduler chi hoat dong khi session BTCA dang RUNNING.
- [x] Scheduling canh theo gio tron he thong (khong tinh tu luc start session).
- [x] Den lich se auto chay dung thu tu: `backtest -> train -> reload`.
- [x] Trong luc auto job dang RUNNING, khong duoc tao lenh moi (entry lock ON).
- [x] Manual buttons `Run Backtester` va `Train Models` bi disable khi auto job RUNNING.
- [x] Train xong thi model duoc hot-reload va dung ngay cho signal tiep theo.
- [x] Neu auto job fail o bat ky phase nao, session BTCA bi stop ngay va log ly do ro rang.
- [ ] Co unit tests + integration tests + regression checks cho scheduler/state/failure policy.

## Scope file du kien thay doi

### Files can sua

- [x] src/btc_auto/__init__.py
- [x] src/gui/panels/btc_auto.py
- [ ] src/gui/models/control_proxy.py
- [x] control_config.yaml
- [ ] src/btc_auto/ml/ml_signal_engine.py
- [ ] src/btc_auto/ml/trainer.py (neu can hardening artifact save)

### Files moi (tao)

- [x] src/btc_auto/ml/auto_orchestrator.py
- [x] tests/btc_auto/ml/test_auto_orchestrator.py
- [x] tests/gui/test_btc_auto_panel_auto_ml.py
- [x] tests/btc_auto/ml/test_auto_pipeline_integration.py
- [x] docs/2026-04-13-btca-auto-train-backtest-implementation-todo.md

## Phase 0 - Alignment va baseline

- [ ] Doc lai design va khoa scope/non-goals.
- [x] Chot event names:
- [x] - BTC_ML_AUTO_STATE
- [x] - BTC_ML_AUTO_PROGRESS
- [x] - BTC_ML_AUTO_FAILED
- [x] - BTC_ML_AUTO_SUCCEEDED
- [x] Chot scheduling rule theo gio tron he thong (`hour % interval_hours == 0`).
- [x] Chot policy skip khi busy: den slot moi ma job truoc chua xong thi bo qua, khong queue.
- [x] Chot strict failure policy: auto fail -> stop session BTCA.

Exit criteria Phase 0:

- [ ] Team thong nhat acceptance checklist va implementation order.

## Phase 1 - Config model + persistence

- [x] Them dataclass `MLAutoPipelineConfig` vao src/btc_auto/__init__.py:
- [x] - enabled: bool = False
- [x] - interval_hours: int = 1
- [x] Extend `MLConfig` de co nested field `auto_pipeline`.
- [x] Cap nhat parse `from_mapping()` cho nested `ml.auto_pipeline`.
- [x] Cap nhat serialize `as_dict()` de ghi dung schema config.
- [x] Cap nhat validator/clamp interval:
- [x] - min = 1
- [x] - max = 24
- [x] Cap nhat `control_config.yaml` voi block mac dinh:
- [x] - btc_auto.ml.auto_pipeline.enabled: false
- [x] - btc_auto.ml.auto_pipeline.interval_hours: 1
- [ ] Cap nhat `control_proxy` de read/write duoc auto_pipeline settings.

Exit criteria Phase 1:

- [x] Bat/tat auto mode va doi interval tren UI se persist sau khi restart app.

## Phase 2 - UI section Auto Train & Backtest

- [x] Them controls moi trong section `ML SIGNAL FILTER` cua BTCA panel:
- [x] - checkbox tag `btc_auto_ml_auto_enabled`
- [x] - input tag `btc_auto_ml_auto_interval_hours`
- [x] - text tag `btc_auto_ml_auto_next_run`
- [x] - text tag `btc_auto_ml_auto_status`
- [x] - text tag `btc_auto_ml_auto_lock_state`
- [x] - text tag `btc_auto_ml_auto_last_run`
- [x] Them callback cho toggle auto mode va input interval.
- [x] Render gia tri current config vao controls khi build panel.
- [x] Render status/countdown from orchestrator snapshot.
- [x] UX rules:
- [x] - cho phep doi interval khi session RUNNING
- [x] - disable manual train/backtest buttons khi auto job RUNNING
- [x] - auto mode OFF thi status/countdown dim hoac an phu hop

Exit criteria Phase 2:

- [ ] UI controls hoat dong on dinh, khong va cham tag voi controls hien co.

## Phase 3 - Tao AutoMLOrchestrator

- [x] Tao file moi `src/btc_auto/ml/auto_orchestrator.py`.
- [x] Tao dataclass runtime state `AutoMLRuntimeState` (ephemeral, khong persist).
- [x] Implement scheduling helper:
- [x] - compute_next_aligned_run(now, interval_hours)
- [x] - canh gio tron he thong
- [x] Implement methods public:
- [x] - on_session_started()
- [x] - on_session_stopped()
- [x] - on_auto_settings_changed()
- [x] - heartbeat(now)
- [x] - is_entry_locked()
- [x] - snapshot()
- [x] Implement internal state transitions:
- [x] - DISABLED -> SCHEDULED -> RUNNING -> SUCCESS -> SCHEDULED
- [x] - RUNNING -> FAILED
- [x] - RUNNING + den slot moi -> SKIPPED_BUSY
- [x] Implement event publishing cho state/progress/success/fail.

Exit criteria Phase 3:

- [x] Orchestrator co the unit test doc lap, khong phu thuoc DPG/UI.

## Phase 4 - Panel lifecycle integration

- [x] Them field vao `BTCAutoPanel`:
- [x] - _auto_ml_orchestrator
- [x] - _entry_locked_by_auto_ml
- [x] Khoi tao orchestrator trong panel build/init (voi callbacks logger + event publisher + config provider).
- [x] Session start hook:
- [x] - neu auto enabled thi goi orchestrator.on_session_started()
- [x] - log next_run_at
- [x] Session stop hook:
- [x] - goi orchestrator.on_session_stopped()
- [x] - clear lock/runtime labels
- [x] Handle event `BTC_ML_AUTO_STATE` de update UI status labels.
- [x] Handle event `BTC_ML_AUTO_FAILED` de trigger stop-session flow.

Exit criteria Phase 4:

- [x] Lifecycle start/stop cua auto mode dong bo voi lifecycle session BTCA.

## Phase 5 - Tick loop integration + entry lock

- [x] Trong `_tick()` them pha heartbeat som:
- [x] - reconcile unresolved positions
- [x] - orchestrator.heartbeat(now)
- [x] - enforce entry lock truoc khi place_order
- [x] Khi lock ON:
- [x] - van scan signal/ratio de observability
- [x] - khong duoc goi `place_order(...)`
- [x] - ghi log skip reason
- [x] Dam bao lock state phat ra UI: `Entry lock: ON/OFF`.
- [x] Dam bao manual job va auto job mutual exclusion:
- [x] - auto RUNNING => disable manual backtest/train
- [x] - manual RUNNING => auto khong duoc start job moi

Exit criteria Phase 5:

- [x] Khong co order moi duoc tao trong thoi gian auto pipeline RUNNING.

## Phase 6 - Auto pipeline execution (`backtest -> train -> reload`)

- [x] Implement auto job runner trong orchestrator (background thread).
- [x] Phase `backtest`:
- [x] - doc `months_history` tu UI/config hien tai
- [x] - publish progress event
- [x] Phase `train`:
- [x] - train model tu ket qua backtest
- [x] - publish progress event
- [x] Phase `reload`:
- [x] - rebuild MLSignalEngine
- [x] - rebind signal/candidate dependencies neu can
- [x] - publish progress event
- [x] Thanh cong:
- [x] - clear busy + clear lock
- [x] - status SUCCESS roi SCHEDULED
- [x] - compute next_run_at moi
- [x] - publish success metrics payload

Exit criteria Phase 6:

- [x] Sau auto train thanh cong, signal tiep theo dung model moi ma khong can restart app.

## Phase 7 - Failure policy + stop session

- [x] Bat loi tung phase (`backtest`, `train`, `reload`) va dong goi payload fail:
- [x] - error_type
- [x] - error
- [x] - phase
- [x] - trace_tail
- [x] - stopped_session_reason = AUTO_ML_FAILED
- [x] Trong panel, handle `BTC_ML_AUTO_FAILED`:
- [x] - append log chi tiet
- [x] - best-effort cancel pending orders
- [x] - stop session manager voi reason ro rang
- [x] - stop worker loop
- [ ] Verify sau failure:
- [ ] - khong con place order
- [ ] - status hien FAILED

Exit criteria Phase 7:

- [x] Failure o bat ky phase nao deu dung session BTCA dung policy da chot.

## Phase 8 - Logging + observability

- [x] Bo sung log format cho cac moc:
- [x] - auto enabled (interval + next run)
- [x] - auto start slot
- [x] - progress theo phase
- [x] - success metrics + next run
- [x] - skip busy
- [x] - entry lock skip order
- [x] - failure detail + trace tail + session auto-stopped
- [x] Dam bao log hien tren `btc_auto_logs` de operator theo doi.
- [x] Dam bao payload events du key de panel co the render full status.

Exit criteria Phase 8:

- [ ] Operator co du thong tin de chan doan nhanh khi auto pipeline co su co.

## Phase 9 - Unit tests

### tests/btc_auto/ml/test_auto_orchestrator.py

- [x] test_compute_next_aligned_run_interval_1h
- [x] test_compute_next_aligned_run_interval_2h
- [x] test_compute_next_aligned_run_interval_3h
- [x] test_session_started_auto_enabled_sets_scheduled
- [x] test_session_started_auto_disabled_stays_disabled
- [x] test_heartbeat_due_triggers_running
- [x] test_busy_slot_is_skipped_not_queued
- [x] test_settings_changed_recalculates_next_run
- [x] test_failure_sets_failed_and_emits_event
- [x] test_success_sets_next_scheduled_and_unlocks_entry

### tests/gui/test_btc_auto_panel_auto_ml.py

- [x] test_panel_build_renders_auto_controls
- [x] test_toggle_auto_persists_config
- [x] test_interval_change_persists_and_recomputes_next_run
- [x] test_entry_lock_blocks_place_order
- [x] test_manual_buttons_disabled_while_auto_running
- [x] test_auto_failed_event_stops_session

Exit criteria Phase 9:

- [x] Unit test suite cho auto scheduler/state machine pass.

## Phase 10 - Integration + regression tests

### tests/btc_auto/ml/test_auto_pipeline_integration.py

- [x] success path: due slot -> backtest -> train -> reload -> scheduled
- [ ] backtest fail path: stop session triggered
- [ ] train fail path: stop session triggered
- [ ] reload fail path: stop session triggered
- [x] busy skip path: khong queue luot moi

### Regression checklist

- [ ] Manual `Run Backtester` van chay dung khi auto mode OFF.
- [ ] Manual `Train Models` van chay dung khi auto mode OFF.
- [ ] BTCA runtime trading loop van binh thuong khi auto mode OFF.
- [ ] Session start/stop idempotency khong bi anh huong.

Exit criteria Phase 10:

- [ ] Khong regression flow cu khi auto mode tat; auto mode ON dat behavior theo design.

## Phase 11 - Hardening (SHOULD)

- [ ] Hardening trainer artifact write:
- [ ] - save file tam
- [ ] - atomic rename sang artifact chinh
- [ ] - tranh reload doc file dang ghi do dang
- [ ] Bo sung guard khi app tick cham (qua moc vai giay) van trigger dung slot.
- [ ] Bo sung helper format countdown de UI de doc hon.

Exit criteria Phase 11:

- [ ] Artifact reload an toan hon va logs/countdown ro rang hon cho van hanh.

## Verification checklist manual

### Functional

- [ ] Bat auto mode + start session => status SCHEDULED + next run hien dung.
- [ ] Den gio tron => auto start pipeline dung thu tu.
- [ ] Trong auto RUNNING => entry lock ON, khong vao lenh moi.
- [ ] Auto success => lock OFF, model moi duoc dung ngay.

### Failure handling

- [ ] Loi backtest => session dung, log day du phase/type/message.
- [ ] Loi train => session dung, log day du phase/type/message.
- [ ] Loi reload => session dung, log day du phase/type/message.

### Scheduling semantics

- [ ] Start 10:05 interval 1h => first run 11:00.
- [ ] Start 10:37 interval 2h => first run 12:00.
- [ ] Dang RUNNING den slot tiep theo => slot bi SKIPPED_BUSY.

### Persistence

- [ ] Toggle auto mode restart app van giu gia tri cu.
- [ ] Interval restart app van giu gia tri cu.

## Khong duoc lam (non-goals)

- [ ] Khong tach scheduler thanh service/daemon doc lap.
- [ ] Khong chay auto mode khi app dong.
- [ ] Khong them quality gate de quyet dinh train hay khong.
- [ ] Khong dua vao distributed lock hay multi-process coordination.
- [ ] Khong thay doi core algorithm backtester/trainer ngoai diem can cho orchestration.

## Milestones de giao viec

### M1 - Config + UI scaffold

- [x] Hoan tat Phase 1 + Phase 2

### M2 - Orchestrator + runtime wiring

- [x] Hoan tat Phase 3 + Phase 4 + Phase 5

### M3 - Pipeline + failure policy

- [ ] Hoan tat Phase 6 + Phase 7 + Phase 8

### M4 - Tests + hardening

- [ ] Hoan tat Phase 9 + Phase 10 + Phase 11

## Tieu chi nghiem thu cuoi

- [ ] Hoan tat M1 -> M4.
- [ ] Dat toan bo acceptance criteria trong design.
- [ ] Khong co regression cho manual train/backtest va BTCA runtime khi auto mode OFF.
- [ ] Co the van hanh auto pipeline theo gio tron on dinh voi logs ro rang.
