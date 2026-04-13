# BTCA Auto Train & Backtest - Design Document

**Date:** 2026-04-13  
**Status:** Validated Design (Pre-Implementation)  
**Depends on:** `2026-04-11-btc-auto-ml-signal-enhancement-design.md`

---

## 1. Understanding Summary

| # | Hang muc | Chi tiet |
|---|----------|----------|
| 1 | **Muc tieu** | Bo sung che do auto train/backtest cho tab BTCA de giam thao tac tay |
| 2 | **Phat sinh** | Hien tai BTCA chi co 2 nut manual: `Run Backtester` va `Train Models` |
| 3 | **Auto pipeline** | Den lich se luon chay `backtest -> train` lien tiep |
| 4 | **Trigger** | Chay theo lich thoi gian co cau hinh tren UI; mong muon mac dinh hien tai la moi 1 gio |
| 5 | **Lifecycle** | Auto mode chi hoat dong khi session BTCA dang `RUNNING` |
| 6 | **Entry behavior** | Trong luc auto job dang chay, BTCA khong duoc tao lenh moi |
| 7 | **Model publish** | Train xong phai hot-reload model moi va dung ngay cho cac tin hieu tiep theo |
| 8 | **Failure policy** | Neu auto job loi thi dung han session BTCA va ghi logs cu the |
| 9 | **Persistence** | Toggle auto mode va interval phai duoc luu vao `control_config.yaml` |
| 10 | **Scheduling rule** | Lich tinh theo gio tron he thong; session start giua gio thi cho den gio tron tiep theo |

---

## 2. Assumptions

| ID | Assumption |
|----|------------|
| A1 | Auto mode chi can hoat dong khi app dang mo va tab BTCA da duoc khoi tao |
| A2 | Scheduler khong can tach thanh service rieng; chi can runtime-level orchestration trong BTCA panel lifecycle |
| A3 | Gia tri `BT months` cho auto mode lay truc tiep tu UI hien tai, khong co profile backtest rieng |
| A4 | Interval auto duoc user cau hinh tren UI, nhung scheduling van canh theo gio tron he thong |
| A5 | Neu den lich moi ma job truoc do van chay, he thong bo qua luot moi, khong queue |
| A6 | Model artifacts van su dung thu muc hien tai: `models/btc_ml/` |
| A7 | Session BTCA la single-session tren may local; khong can xu ly multi-tenant hay multi-tab tranh chap |
| A8 | During auto job, "khoa tao lenh moi" co nghia la vong scan van co the chay nhung khong duoc vao lenh |
| A9 | Hot-reload model moi khong can restart app va khong can user bam Apply |
| A10 | Logs chi tiet se duoc dua vao log text box hien tai cua BTCA va co the ket hop event bus noi bo |

---

## 3. Non-Goals

- Khong chay auto mode khi app da dong
- Khong tach scheduler thanh Windows service / daemon rieng
- Khong them quality gate de quyet dinh co train hay khong
- Khong tao version registry phuc tap cho model
- Khong bo sung distributed lock hay coordination giua nhieu process
- Khong thay doi trainer/backtester core algorithm ngoai cac diem can cho orchestration

---

## 4. Decision Log

| ID | Quyet dinh | Lua chon thay the | Ly do chon |
|----|------------|-------------------|------------|
| D1 | Chon **Approach 2**: tach `AutoMLOrchestrator` khoi `BTCAutoPanel`, nhung van song trong lifecycle cua tab BTCA | Nhung thang vao panel; service rieng | Giu panel gon hon, de test hon, van dung muc do phuc tap phu hop yeu cau hien tai |
| D2 | Auto mode chay theo **lich thoi gian** thay vi data-driven | Theo so trade / so candles | User da chot nhu vay |
| D3 | Pipeline den lich luon la `backtest -> train` | Backtest-only gate; train-only | Don gian, ro rang, dung intent cua user |
| D4 | Scheduling canh theo **gio tron he thong** | Tinh tu luc start session | Phu hop mong muon van hanh |
| D5 | Trong luc auto job dang chay, **khoa tao lenh moi** | Van trade binh thuong; dung toan bo panel | Can bang giua an toan va khong bo sung freeze toan bo UI/runtime |
| D6 | Train xong se **hot-reload model ngay** | Cho user apply; doi session sau | User muon full auto |
| D7 | Neu auto job loi thi **stop session BTCA** | Giu session voi model cu; fallback ve rule-based | User da chot policy bao thu cao |
| D8 | Cac thiet lap auto mode duoc **persist** vao `control_config.yaml` | Session-only state | User muon luu ben vung |
| D9 | Neu job truoc chua xong thi **bo qua luot moi** | Queue; cancel job cu | Don gian va an toan nhat |

---

## 5. Design Approaches Considered

### Option A - Nhet scheduler truc tiep vao `BTCAutoPanel`

Tat ca state ve lich, next run, thread job, lock tao lenh, log, hot-reload deu nam trong panel.

**Pros**

- It file moi hon
- Tich hop nhanh vao flow hien tai

**Cons**

- `BTCAutoPanel` da lon va dang o vai tro "god object"
- Kho unit test lich chay va failure transitions
- Kho mo rong them trong tuong lai

### Option B - Tao `AutoMLOrchestrator` rieng trong BTCA runtime

Panel chi quan ly UI/config/render. Orchestrator quan ly lich, state auto job, invocation, failure policy, va model reload.

**Pros**

- Tach trach nhiem ro
- De test scheduling/state machine
- Van phu hop scope hien tai
- Giam nguy co lam panel phinh them

**Cons**

- Them mot abstraction moi va can event interface ro rang

### Option C - Worker/service nen doc lap

Scheduler song ben ngoai panel va dong bo voi config.

**Pros**

- Kien truc sach nhat cho long-term

**Cons**

- Vuot scope yeu cau hien tai
- Tang complexity deployment/lifecycle

**Selected:** Option B

---

## 6. Proposed Architecture

### 6.1 New Component

Them module moi:

```text
src/btc_auto/ml/
├── auto_orchestrator.py
```

Module nay khong thay the `BTCBacktester` hay `BTCMLTrainer`. No chi phoi hop:

1. tinh lich gio tron
2. xac dinh job co den han chua
3. lock entry creation
4. chay `backtest -> train`
5. reload lai `MLSignalEngine`
6. phat event/log
7. fail-fast va stop session neu loi

### 6.2 Ownership Boundary

**`BTCAutoPanel`**

- Render UI auto mode
- Read/write config
- Tao va cap nhat orchestrator
- Nhan event de hien status/countdown/log
- Enforce lock tao lenh tai runtime loop

**`AutoMLOrchestrator`**

- Giu runtime state cua auto mode
- Tinh next run theo gio tron
- Trigger background job
- Biet khi nao dang busy
- Tra ve ket qua thanh cong / that bai duoi dang event payload

**`BTCBacktester`**

- Van giu nguyen logic fetch + label dataset

**`BTCMLTrainer`**

- Van giu nguyen logic train + evaluate + save artifacts

**`MLSignalEngine`**

- Van giu vai tro load model va predict
- Se duoc rebuild/reload sau khi train xong

---

## 7. Runtime State Model

### 7.1 New Persistent Config

Can mo rong `BTCAutoConfig.ml` hoac them nested block moi trong `ml`:

```yaml
btc_auto:
  ml:
    enabled: true
    probability_threshold: 0.60
    sequence_length: 20
    online_update_batch_size: 10
    ensemble_weights:
      xgboost: 0.50
      lstm: 0.35
      bayesian: 0.15
    model_dir: models/btc_ml
    backtester:
      months_history: 6
      symbol: BTC/USDT
      timeframe: 1m
    auto_pipeline:
      enabled: false
      interval_hours: 1
```

`interval_hours` la gia tri toi thieu can co de dap ung yeu cau hien tai.  
Neu muon UI mo rong sau nay, co the doi ten sang `interval_minutes`, nhung hien tai chua can.

### 7.2 New Ephemeral Runtime State

Khong luu vao config:

```python
@dataclass(slots=True)
class AutoMLRuntimeState:
    enabled: bool
    interval_hours: int
    next_run_at: datetime | None
    last_run_started_at: datetime | None
    last_run_finished_at: datetime | None
    last_run_status: Literal["IDLE", "SCHEDULED", "RUNNING", "SUCCESS", "FAILED", "SKIPPED_BUSY"]
    last_error: str | None
    trading_locked: bool
    busy: bool
```

### 7.3 State Transitions

```text
DISABLED
  -> (session start + auto enabled) -> SCHEDULED

SCHEDULED
  -> (reach next_run_at) -> RUNNING

RUNNING
  -> (success) -> SUCCESS -> SCHEDULED
  -> (error) -> FAILED -> SESSION_STOPPED

RUNNING
  -> (reach another aligned slot while busy) -> SKIPPED_BUSY
  -> remain RUNNING
```

---

## 8. Scheduling Semantics

### 8.1 Rule

Auto mode canh theo **gio tron he thong**, khong tinh tu luc start session.

Vi du:

| Session Start | Interval | First Run | Next Runs |
|---------------|----------|-----------|-----------|
| 10:05 | 1h | 11:00 | 12:00, 13:00 |
| 10:37 | 1h | 11:00 | 12:00, 13:00 |
| 10:37 | 2h | 12:00 | 14:00, 16:00 |
| 10:37 | 3h | 12:00 | 15:00, 18:00 |

### 8.2 Alignment Rule

Cho `interval_hours = N`, run slots la cac gio ma:

```text
hour % N == 0
minute == 0
second == 0 (hoac tick dau tien sau moc do)
```

Neu runtime tick cham va qua moc vai giay, job van hop le neu:

```text
now >= next_run_at and busy == False
```

### 8.3 Next Run Calculation

Pseudo:

```python
def compute_next_aligned_run(now: datetime, interval_hours: int) -> datetime:
    base = now.replace(minute=0, second=0, microsecond=0)
    candidate = base + timedelta(hours=1)
    while candidate.hour % interval_hours != 0:
        candidate += timedelta(hours=1)
    return candidate
```

Ghi chu:

- Neu user doi `interval_hours` trong luc session dang RUNNING, next run phai duoc tinh lai ngay lap tuc
- Khong can backfill cac slot da bo lo

---

## 9. UI Design

### 9.1 New Controls in BTCA ML Section

Them trong khu `ML SIGNAL FILTER` cua [`src/gui/panels/btc_auto.py`](D:\NGUYEN QUANG THANG\polimarket-bet\src\gui\panels\btc_auto.py):

```text
[ ] Auto Train & Backtest
Interval (hours): [ 1 ]
Next run: 2026-04-13 11:00:00
Auto status: IDLE / SCHEDULED / RUNNING / FAILED
Entry lock: ON / OFF
Last auto run: 2026-04-13 10:00:14
```

### 9.2 Minimum New UI Tags

```text
btc_auto_ml_auto_enabled
btc_auto_ml_auto_interval_hours
btc_auto_ml_auto_next_run
btc_auto_ml_auto_status
btc_auto_ml_auto_lock_state
btc_auto_ml_auto_last_run
```

### 9.3 UX Rules

- Toggle auto mode co the bat/tat duoc khi session chua RUNNING
- Khi session dang RUNNING:
  - cho phep doi interval
  - next run duoc tinh lai ngay
- Khi auto job dang RUNNING:
  - disable manual `Run Backtester`
  - disable manual `Train Models`
  - show ro `Entry lock: ON`
- Neu auto mode OFF:
  - an hoac dim countdown/status phu

---

## 10. Integration with Existing BTCA Loop

### 10.1 Where the Trigger Lives

Hien tai worker loop cua panel goi `_tick()` theo `poll_interval_sec`.

Trong `_tick()` can them pha dau:

```text
1. reconcile unresolved positions
2. auto ML scheduler heartbeat
3. neu auto ML dang lock entry -> khong cho place_order
4. tiep tuc signal scan / ratio gate / execution
```

### 10.2 Entry Lock Behavior

User yeu cau: trong luc auto job dang chay, BTCA khong duoc tao lenh moi.

Nghia la:

- van co the scan market
- van co the tinh signal
- van co the update UI
- nhung **khong duoc goi `self._executor.place_order(...)`**

Thay vao do, phat runtime skip log:

```text
skip [BTC/USDT]: auto ml job running, entry locked
```

Day la muc can thiet de tranh:

- model artifact dang bi ghi de
- model engine dang duoc reload
- race condition giua prediction state va execution state

### 10.3 Manual Buttons vs Auto Job

Khi auto job dang RUNNING:

- nut manual backtest/train bi disable

Khi auto job xong:

- nut manual duoc enable lai

Neu user bam manual job khi auto mode da bat nhung chua den lich:

- behavior hien tai duoc giu nguyen
- manual job khong doi next_run_at

---

## 11. `AutoMLOrchestrator` Design

### 11.1 Public Interface

```python
class AutoMLOrchestrator:
    def __init__(
        self,
        *,
        config_provider: Callable[[], BTCAutoConfig],
        event_publisher: Callable[[str, dict[str, Any]], None],
        logger: Callable[[str], None],
    ) -> None: ...

    def on_session_started(self) -> None: ...
    def on_session_stopped(self) -> None: ...
    def on_auto_settings_changed(self) -> None: ...
    def heartbeat(self, now: datetime) -> None: ...
    def is_entry_locked(self) -> bool: ...
    def snapshot(self) -> AutoMLRuntimeState: ...
```

### 11.2 Internal Responsibilities

1. Lay config hien tai
2. Tinh `next_run_at`
3. Phat event UI khi next run doi
4. Tao background thread cho auto pipeline
5. Dat `busy=True`, `trading_locked=True`
6. Publish progress event
7. Clear lock khi xong
8. Neu fail -> publish failed event; panel se stop session

### 11.3 Why Orchestrator Should Not Stop Session Directly

Du co the goi stop session tu orchestrator, nhung nen de panel xu ly action do vi:

- panel dang la noi so huu `BTCSessionManager`
- panel co san log + UI refresh + `_stop_worker()`
- event-driven flow de test hon

Vi vay:

- orchestrator publish event `BTC_ML_AUTO_FAILED`
- panel receive event va:
  - append logs chi tiet
  - `await cancel_all()` neu can
  - stop session voi reason ro rang

---

## 12. Event Model

Them event moi:

```text
BTC_ML_AUTO_STATE
BTC_ML_AUTO_PROGRESS
BTC_ML_AUTO_FAILED
BTC_ML_AUTO_SUCCEEDED
```

### 12.1 `BTC_ML_AUTO_STATE`

Payload:

```python
{
    "status": "SCHEDULED",
    "next_run_at": "2026-04-13T11:00:00+07:00",
    "entry_lock": False,
    "busy": False,
    "last_run_started_at": None,
    "last_run_finished_at": None,
}
```

### 12.2 `BTC_ML_AUTO_PROGRESS`

Payload:

```python
{
    "phase": "backtest" | "train" | "reload",
    "progress": 0.0..1.0,
    "message": "human-readable detail"
}
```

### 12.3 `BTC_ML_AUTO_FAILED`

Payload:

```python
{
    "error_type": "RuntimeError",
    "error": "Not enough historical candles for backtester",
    "phase": "backtest",
    "trace_tail": "RuntimeError: Not enough historical candles for backtester",
    "stopped_session_reason": "AUTO_ML_FAILED",
}
```

### 12.4 `BTC_ML_AUTO_SUCCEEDED`

Payload:

```python
{
    "metrics": {
        "ensemble_accuracy": 0.71,
        "ensemble_auc": 0.74,
        "samples_train": 12345,
        "samples_validation": 3086,
    },
    "started_at": "...",
    "finished_at": "...",
    "next_run_at": "...",
}
```

---

## 13. Auto Pipeline Execution Flow

### 13.1 Success Path

```text
1. heartbeat() thay now >= next_run_at va busy == False
2. orchestrator dat:
   - busy = True
   - trading_locked = True
   - status = RUNNING
3. start background thread
4. thread chay backtester.run(...)
5. thread chay trainer.train_from_backtest(...)
6. thread yeu cau panel rebuild ML engine
7. panel tao lai MLSignalEngine va rebind candidate selector/signal engine neu can
8. orchestrator dat:
   - busy = False
   - trading_locked = False
   - status = SUCCESS -> SCHEDULED
   - compute next_run_at moi
9. event/log/update UI
```

### 13.2 Failure Path

```text
1. failure xay ra o phase backtest/train/reload
2. orchestrator publish BTC_ML_AUTO_FAILED voi detail day du
3. panel append logs:
   - phase
   - exception type
   - message
   - trace tail
4. panel huy lenh dang cho neu can
5. panel stop session BTCA
6. worker loop dung
7. UI hien status FAILED
```

### 13.3 Busy-Skip Path

Neu den slot moi ma `busy == True`:

- khong queue
- khong cancel
- ghi log:

```text
auto ml slot skipped: previous job still running
```

- tinh `next_run_at` cho slot tiep theo

---

## 14. Hot Reload Strategy

### 14.1 Required Behavior

Sau khi train xong:

- model artifacts moi da duoc ghi vao disk
- `MLSignalEngine` phai load lai artifact moi
- tu tin hieu ke tiep, BTCA dung model moi

### 14.2 Recommended Implementation

Tai panel:

```python
def _reload_ml_engine_after_auto_train(self, cfg: BTCAutoConfig) -> None:
    self._ml_engine = self._build_ml_engine(cfg)
    self._signal_engine = self._make_signal_engine(self._selected_symbol)
    self._candidate_selector = self._build_candidate_selector()
```

Ly do:

- phu hop voi flow da dung sau manual train
- tranh partially-mutating object cu
- reload theo "replace whole dependency graph" de giam risk state stale

### 14.3 Risk

Neu reload fail sau khi train artifact thanh cong:

- coi la auto job failure
- stop session theo policy user

Ly do: user da chot "train xong dung ngay". Reload that bai thi khong dat expectation van hanh.

---

## 15. Logging Design

User yeu cau logs phai cu the khi auto job loi.

### 15.1 Minimum Logs

Khi scheduler duoc bat:

```text
auto ml enabled: interval=1h next_run=2026-04-13 11:00:00
```

Khi den lich:

```text
auto ml start: slot=2026-04-13 11:00:00 months=6
auto ml phase=backtest progress=0.40
auto ml phase=train progress=0.85
auto ml reload: loading fresh artifacts
auto ml success: acc=0.71 auc=0.74 next_run=2026-04-13 12:00:00
```

Khi skip vi busy:

```text
auto ml slot skipped: previous job still running slot=2026-04-13 12:00:00
```

Khi lock entry:

```text
skip [BTC/USDT]: auto ml job running, entry locked
```

Khi failure:

```text
auto ml failed phase=backtest type=RuntimeError message=Not enough historical candles for backtester
auto ml failed trace=RuntimeError: Not enough historical candles for backtester
session auto-stopped: AUTO_ML_FAILED
```

### 15.2 Log Placement

- Dua vao `btc_auto_logs`
- Khong can them file log rieng trong phase dau
- Neu sau nay can audit, co the them structured logger sau

---

## 16. Config and Data Model Changes

### 16.1 `src/btc_auto/__init__.py`

Can them dataclass:

```python
@dataclass(slots=True)
class MLAutoPipelineConfig:
    enabled: bool = False
    interval_hours: int = 1
```

Sau do extend `MLConfig`:

```python
auto_pipeline: MLAutoPipelineConfig = field(default_factory=MLAutoPipelineConfig)
```

`from_mapping()` va `as_dict()` phai parse/persist nested block nay.

### 16.2 Validation Rules

- `interval_hours >= 1`
- co the clamp max ve 24 hoac 168 tuy UI policy
- khuyen nghi initial clamp:

```text
min=1, max=24
```

Ly do: user hien tai dang nghi theo cadence theo gio, chua can weekly-level scheduling.

---

## 17. Panel-Level Changes

### 17.1 New Fields in `BTCAutoPanel`

```python
self._auto_ml_orchestrator: AutoMLOrchestrator | None
self._entry_locked_by_auto_ml: bool
```

### 17.2 Build Phase

Trong `build()`:

- render UI controls moi
- subscribe events moi cua auto mode
- sync UI tu orchestrator snapshot

### 17.3 Session Start

Trong `_on_start_session()`:

1. collect config
2. start worker
3. if auto mode enabled:
   - orchestrator.on_session_started()
   - compute first next_run_at
   - log next slot

### 17.4 Session Stop

Trong `_on_stop_session()`:

- orchestrator.on_session_stopped()
- clear entry lock
- reset auto status ve IDLE hoac DISABLED

### 17.5 Tick Integration

Trong `_tick()`:

```python
orchestrator.heartbeat(now)

if orchestrator.is_entry_locked():
    # evaluate signal as usual if desired
    # but do not place order
```

---

## 18. Failure Semantics

### 18.1 Phases That Can Fail

1. schedule computation
2. backtester fetch/build
3. trainer fit/evaluate/save
4. ml engine reload
5. event publishing / state reset

### 18.2 Stop Session Policy

Neu xuat hien `BTC_ML_AUTO_FAILED`, panel phai:

1. append logs chi tiet
2. best-effort cancel pending orders
3. `self._session_manager.stop_session("AUTO_ML_FAILED")`
4. `_stop_worker()`
5. refresh UI

### 18.3 Why This Is Intentionally Strict

User da chot failure policy la:

- loi auto ML la su kien van hanh nghiem trong
- khong tiep tuc session trong trang thai mo ho

Dieu nay giam rui ro:

- model artifact dang do dang
- model cu / model moi khong ro dang active cai nao
- entry lock bi bo sot

---

## 19. Concurrency and Safety

### 19.1 Current Concurrency Shape

Code hien tai da dung:

- worker thread cho `_run_loop()`
- background thread cho manual backtest/train

Auto mode se them:

- 1 orchestration-controlled background thread cho auto pipeline

### 19.2 Safety Rules

- Khong cho chay >1 auto job cung luc
- Khong cho manual job start khi auto job dang chay
- Khong cho auto job start khi manual job dang chay

Vi vay `_ml_busy` can duoc xem lai thanh:

```text
single source of truth cho tat ca ML jobs
```

Khuyen nghi:

- panel van giu `_ml_busy`
- orchestrator doc/ghi thong qua callback hoac method cua panel

### 19.3 Artifact Safety

Trainer hien tai save truc tiep vao file final. Rủi ro:

- dang ghi file thi engine reload

Khuyen nghi implementation:

- save sang file tam
- atomic rename sang file final

Day la implementation detail nen chua bat buoc cho design MVP, nhung la **SHOULD**.

---

## 20. Testing Strategy

### 20.1 Unit Tests

Them test cho scheduler:

- `compute_next_aligned_run(10:37, 1h) -> 11:00`
- `compute_next_aligned_run(10:37, 2h) -> 12:00`
- doi interval trong luc RUNNING se tinh lai `next_run_at`
- busy slot bi skip

Them test cho panel:

- build render du cac control moi
- bat auto mode -> persist vao config
- session start voi auto enabled -> state = SCHEDULED
- den lich -> start auto job
- auto job RUNNING -> `place_order` khong duoc goi
- auto success -> reload ML engine, unlock entry, next run duoc cap nhat
- auto fail -> stop session, log du thong tin

### 20.2 Integration Tests

Mock backtester/trainer:

- success path
- backtest fail
- trainer fail
- reload fail

### 20.3 Regression Tests

Can dam bao khong lam hong:

- manual backtest/train flow cu
- normal BTCA trade loop khi auto mode OFF
- ML signal display event cu
- session stop/start idempotency

---

## 21. Implementation Phasing

### Phase 1 - Config + UI

- Them config dataclass `auto_pipeline`
- Them parse/persist
- Them UI toggle + interval + status labels

### Phase 2 - Orchestrator Core

- Tao `auto_orchestrator.py`
- Implement schedule alignment
- Implement runtime state + events

### Phase 3 - Panel Integration

- Wire session start/stop
- Wire tick heartbeat
- Wire entry lock
- Wire failure stop-session policy

### Phase 4 - Tests

- Unit tests scheduler
- Panel tests cho success/failure/busy-skip

### Phase 5 - Hardening

- atomic artifact replace
- richer logs
- optional countdown display formatting

---

## 22. Acceptance Criteria

1. UI BTCA co toggle rieng `Auto Train & Backtest`
2. User co the cau hinh interval tren UI va gia tri nay duoc luu vao `control_config.yaml`
3. Khi session RUNNING va auto mode enabled, he thong tinh duoc `next_run_at` theo gio tron
4. Den lich thi he thong tu dong chay `backtest -> train`
5. Trong luc auto job dang chay, BTCA khong duoc tao lenh moi
6. Train xong thi `MLSignalEngine` duoc hot-reload va model moi duoc dung ngay
7. Neu auto job loi o bat ky phase nao, session BTCA bi stop
8. Logs the hien ro:
   - start slot
   - current phase
   - success metrics
   - skip vi busy
   - failure type/message/trace tail
9. Manual ML buttons khong bi hong khi auto mode OFF

---

## 23. Final Recommendation

Implement theo **Approach 2**:

- Tao `AutoMLOrchestrator` rieng trong `src/btc_auto/ml/auto_orchestrator.py`
- Giu `BTCAutoPanel` lam owner cua UI, session state, va final failure action
- Dung event-driven wiring de cap nhat UI va logs
- Enforce `entry lock` trong luc auto job dang chay
- Stop session ngay neu auto pipeline fail

Day la diem can bang tot nhat giua:

- dung yeu cau van hanh hien tai
- it xam lan vao code ML core
- de test
- khong day complexity len muc service architecture qua som
