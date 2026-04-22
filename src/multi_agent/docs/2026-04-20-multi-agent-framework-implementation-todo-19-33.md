# Multi-Agent Framework Implementation To-Do (Phase 3, Task 19-33)

Nguon yeu cau: src/multi_agent/docs/2026-04-20-multi-agent-framework-design.md
Ngay tao: 2026-04-22
Pham vi: trien khai Task 19 den Task 33 (Part 3 - Telegram Control & Monitoring Module).
Muc tieu: bo sung command/control day du cho multi-agent runtime, router 1 listener cho RUN_MODE=all, va alerting co throttle theo severity.

---

## Tuyen bo pham vi

- Bao gom: Task 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33.
- Khong bao gom: thay doi strategy logic cua tung trading agent.
- Khong doi execution algorithm o layer order placement (chi telemetry/control around it).

## Definition of Done tong

- [x] `TelegramCommandListener` ho tro `callback_query` ma khong lam regression command flow hien tai.
- [x] Co `TelegramCommandRouter` de gom handlers cua wcopy + multi_agent, chi co 1 long-poll listener trong `RUN_MODE=all`.
- [x] Khong con race `getUpdates` giua wallet_copy va multi_agent khi chay cung process.
- [x] `MultiAgentTelegramController` mo rong tu minimal mode len full command matrix (Task 24).
- [x] `/agents help` ho tro interactive inline keyboard (Task 25).
- [x] Co `AlertThrottler` voi 3 muc `CRITICAL/WARNING/INFO` va flush behavior dung design.
- [x] Co command `/agents set ...` ghi config atomically + backup + apply live config.
- [x] Co command `/agents evaluate <name>` publish signal that su len event bus (khong dryrun).
- [x] Response format thong nhat markdown + icon + message split <= 4096 chars.
- [x] Co unit tests cho listener callback, router, controller, throttler, config updater, keyboard builder.
- [x] Co integration test cho flow force-evaluate -> consensus -> alert.
- [x] Cap nhat design tracker va decision log cho status Task 19-33.

## Scope file du kien thay doi

### Files moi can tao

- [x] src/notifications/telegram_router.py
- [x] src/multi_agent/alert_throttler.py
- [x] src/multi_agent/config_updater.py
- [x] src/multi_agent/keyboard_builder.py
- [x] tests/notifications/test_telegram_router.py
- [x] tests/multi_agent/test_alert_throttler.py
- [x] tests/multi_agent/test_config_updater.py
- [x] tests/multi_agent/test_keyboard_builder.py
- [x] tests/multi_agent/test_telegram_controller.py

### Files hien co can sua

- [x] src/notifications/telegram_command_listener.py
- [x] src/notifications/telegram.py
- [x] src/entrypoint.py
- [x] src/wallet_copy/runtime.py
- [x] src/multi_agent/orchestrator.py
- [x] src/multi_agent/telegram_controller.py
- [x] src/multi_agent/__init__.py
- [x] tests/notifications/test_telegram_command_listener.py
- [x] tests/test_entrypoint.py
- [x] tests/btc_auto/multi_agent/test_telegram_controller.py (bo hoac migrate import path neu can)
- [x] src/multi_agent/docs/2026-04-20-multi-agent-framework-design.md
- [x] src/multi_agent/docs/2026-04-20-multi-agent-framework-implementation-todo-19-33.md (file nay)

---

## Phase 0 - Alignment (Task 19-20) âœ… DONE (2026-04-22)

_Muc tieu:_ khoa architecture va command scope truoc khi code.

- [x] Xac nhan model path su dung `src/multi_agent/*` (khong su dung path cu `src/btc_auto/multi_agent/*`).
- [x] Xac nhan ownership listener:
  - `RUN_MODE=wcopy` -> wallet listener noi bo.
  - `RUN_MODE=multi_agent` -> multi-agent listener/router co the chay doc lap.
  - `RUN_MODE=all` -> chi `TelegramCommandRouter` long-poll.
- [x] Chot namespace commands:
  - `/agents ...`
  - `/ensemble ...`
  - callback prefix `ma:*`.
- [x] Chot policy backward-compatible cho commands wallet copy hien tai (`/pause`, `/resume`, `/status`, ...).
- [x] Chot policy auth chat duy nhat qua `TELEGRAM_CHAT_ID`.

Exit criteria Phase 0:

- [x] Khong con ambiguity ve process ownership va command routing.

---

## Phase 1 - Task 21: Extend TelegramCommandListener (callback query) âœ… DONE (2026-04-22)

- [x] Them type `CallbackHandler = Callable[[str, dict], str | None | Awaitable[str | None]]`.
- [x] Mo rong `__init__` nhan `callback_handlers` optional.
- [x] Update `_handle_update()`:
  - [x] uu tien branch `callback_query`.
  - [x] fallback branch message command nhu hien tai.
- [x] Tao `_handle_callback_query()`:
  - [x] parse `callback.data`.
  - [x] auth by `from.id`.
  - [x] goi `_answer_callback()` de remove spinner.
  - [x] route theo prefix (`ma` trong `ma:help:control`).
  - [x] catch error de khong crash loop.
- [x] Tao `_answer_callback(callback_id)` goi Telegram `answerCallbackQuery`.
- [x] Khong thay doi behavior confirm flow cho `/kill`, `/restart`.

### Tests bat buoc (Phase 2)

- [x] `tests/notifications/test_telegram_command_listener.py`:
  - [x] callback tu authorized user duoc route dung handler.
  - [x] callback unauthorized bi drop.
  - [x] callback unknown prefix bi bo qua an toan.
  - [x] command flow cu van pass.
  - [x] crash trong callback handler khong lam chet listener.

Exit criteria Phase 1:

- [x] Listener ho tro callback query on dinh, khong regression command mode.

---

## Phase 2 - Task 22-23: TelegramCommandRouter + namespace dispatch âœ… DONE (2026-04-22)

### 2a. Tao router

- [x] Tao `src/notifications/telegram_router.py`.
- [x] Implement:
  - [x] `register_commands()` voi collision detection.
  - [x] `register_callbacks()` voi prefix collision detection.
  - [x] `run(stop_event)` khoi tao `TelegramCommandListener` duy nhat.

### 2b. Wiring vao runtime

- [x] `src/entrypoint.py` (`RUN_MODE=all`):
  - [x] khoi tao `TelegramCommandRouter`.
  - [x] register handlers tu wallet copy runtime.
  - [x] register handlers + callback prefix tu multi-agent.
  - [x] chay router task song song voi runtimes.
- [x] `src/wallet_copy/runtime.py`:
  - [x] expose `get_telegram_handlers()` de router tai su dung.
  - [x] ho tro mode disable listener noi bo khi chay voi external router (`external_router=True`).
- [x] `src/multi_agent/telegram_controller.py`:
  - [x] expose `get_telegram_handlers()`.
  - [x] expose callback handler prefix `ma` (via `get_callback_handlers()`, empty until Task 25).

### 2c. Namespace mapping (Task 23)

- [x] Duy tri command root `agents` va `ensemble`.
- [x] Dispatch subcommands trong handler (`args[0]` la action).
- [x] Alias `/ensemble` map qua cung dispatcher ma khong duplicate logic.

### Tests bat buoc (Phase 3)

- [x] `tests/notifications/test_telegram_router.py`:
  - [x] detect command collision.
  - [x] detect callback prefix collision.
  - [x] route command/callback dung handler.
- [x] `tests/test_entrypoint.py`:
  - [x] `RUN_MODE=all` khoi tao router va khong tao 2 listeners xung dot.
- [x] wallet runtime test (`external_router=True`):
  - [x] khi external router enabled, listener noi bo khong start.

Exit criteria Phase 2:

- [x] RUN_MODE=all chi con 1 kenh getUpdates long-poll.

---

## Phase 3 - Task 24-25: Full command matrix + interactive help

### 3a. Mo rong `MultiAgentTelegramController`

- [x] Nhom Control:
  - [x] `/agents pause <name|all>`
  - [x] `/agents resume <name|all>`
  - [x] `/agents kill`
  - [x] `/agents restart`
  - [x] `/agents reset capital <name|all>`
- [x] Nhom Monitoring:
  - [x] `/agents status`
  - [x] `/agents health`
  - [x] `/agents capital`
  - [x] `/ensemble status`
- [x] Nhom Signal/Performance:
  - [x] `/agents signals [name] [limit=10]`
  - [x] `/agents performance [24h|7d|30d]`
  - [x] `/ensemble history [limit=20]`
- [x] Nhom Config/Debug:
  - [x] `/agents config <name>`
  - [x] `/agents set <name> <param> <value>`
  - [x] `/agents filter <name> on|off`
  - [x] `/agents evaluate <name>`
- [x] Help:
  - [x] `/agents help`
  - [x] `/ensemble help` alias.

### 3b. Interactive help keyboard (Task 25)

- [x] Tao `src/multi_agent/keyboard_builder.py` voi:
  - [x] `main_menu()`
  - [x] `back_button()`
- [x] Add callback actions:
  - [x] `ma:help:main`
  - [x] `ma:help:control`
  - [x] `ma:help:monitor`
  - [x] `ma:help:signals`
  - [x] `ma:help:config`
  - [x] `ma:status:quick`
- [x] Add support send message with `reply_markup`:
  - [x] mo rong notifier/listener de gui keyboard payload.
  - [x] dam bao fallback text-only khi gui markup fail.

### 3c. Runtime hooks can co cho commands âœ… DONE (2026-04-22)

- [x] `AgentOrchestrator` them APIs can thiet cho controller:
  - [x] pause/resume specific agent task (`pause_agent`, `resume_agent`).
  - [x] pause/resume all agents (`pause_all`, `resume_all`).
  - [x] expose recent consensus summary.
  - [x] expose capital reset API (`reset_capital`).
  - [x] expose live config apply API.
  - [x] force_evaluate API (`force_evaluate`) â€” publishes signal to event bus.
  - [x] tests: `tests/multi_agent/test_orchestrator_runtime_apis.py` (11 tests).

### Tests bat buoc (Phase 4)

- [x] `tests/multi_agent/test_telegram_controller.py`:
  - [x] command parsing + usage validation.
  - [x] control commands goi dung orchestrator API.
  - [x] help command tao keyboard payload dung.
  - [x] callback data route dung section.
- [x] `tests/multi_agent/test_keyboard_builder.py`:
  - [x] schema inline keyboard hop le.

Exit criteria Phase 3:

- [x] Multi-agent command surface day du nhu design, co interactive help.

---

## Phase 4 - Task 26: AlertThrottler (severity-based)

- [x] Tao `src/multi_agent/alert_throttler.py`.
- [x] Implement `AlertSeverity` enum + `Alert` dataclass.
- [x] Implement event -> severity mapping theo design (9 event types).
- [x] Implement `submit(alert)`:
  - [x] CRITICAL -> send ngay + cooldown dedupe 5 phut.
  - [x] WARNING -> buffer 60s, gui group message.
  - [x] INFO -> dua vao daily summary buffer.
- [x] Implement `run_flusher(stop_event)`.
- [x] Wire alert events vao runtime:
  - [x] status transition agent (`HEALTHY/DEGRADED/FAILED`).
  - [x] consensus reached/closed.
  - [x] capital limit hit.
  - [x] gemini fallback/total failure.

### Tests bat buoc (Phase 5)

- [x] `tests/multi_agent/test_alert_throttler.py`:
  - [x] CRITICAL send immediate.
  - [x] CRITICAL dedupe theo dedupe_key.
  - [x] WARNING duoc gom theo 60s window.
  - [x] INFO chi xuat hien trong daily summary.
  - [x] flusher stop an toan khi stop_event set.

Exit criteria Phase 4:

- [x] Alert behavior dung theo severity strategy, khong spam.

---

## Phase 5 - Task 27-29: format standards, live config update, force evaluate

### 5a. Response format standards (Task 27)

- [x] Implement formatter helper cho status/capital/health/performance message.
- [x] Dung icon status/capital theo design.
- [x] Add message chunking helper <= 4096 chars, split theo line boundary.
- [x] Dam bao markdown output on dinh va de doc.

### 5b. Config updater (Task 28)

- [x] Tao `src/multi_agent/config_updater.py`.
- [x] Implement update flow:
  - [x] validate param thuoc live-updatable set.
  - [x] parse value type (bool/int/float).
  - [x] backup file yaml truoc khi ghi.
  - [x] ghi atomic qua tmp file + replace.
  - [x] apply live config vao orchestrator.
- [x] Mapping command:
  - [x] `/agents set ...`
  - [x] `/agents filter ...` shortcut.

### 5c. Force evaluate (Task 29)

- [x] Implement `/agents evaluate <name>`:
  - [x] timeout guard (30s).
  - [x] neu co signal thi publish that su len event bus.
  - [x] response message show market/direction/confidence/size.
  - [x] neu fail -> tra loi loi co context.

### Tests bat buoc

- [x] `tests/multi_agent/test_config_updater.py`:
  - [x] reject unknown param.
  - [x] backup file duoc tao.
  - [x] atomic write thanh cong.
  - [x] apply_live_config duoc goi.
- [x] `tests/multi_agent/test_telegram_controller.py`:
  - [x] evaluate command publish event khi co signal.
  - [x] evaluate timeout tra warning.
- [x] format tests:
  - [x] status output co icon dung.
  - [x] long output duoc split dung gioi han Telegram.

Exit criteria Phase 5:

- [x] Co the thay doi config quan trong trong runtime va force evaluate an toan.

---

## Phase 6 - Task 30: file structure alignment + integration tests

- [x] Doi chieu file structure implementation voi design Part 3.
- [x] Bo sung exports can thiet trong `src/multi_agent/__init__.py`.
- [x] Dam bao test path nhat quan (`tests/multi_agent/*`, `tests/notifications/*`).
- [x] Neu can, migrate test cu o `tests/btc_auto/multi_agent/test_telegram_controller.py` sang import path moi.

### Integration tests bat buoc

- [x] end-to-end: `/agents evaluate` -> `SignalEvent` -> consensus -> alert.
- [x] end-to-end: callback query help menu -> callback route -> response.
- [x] end-to-end: `RUN_MODE=all` khong duplicate listener.

Exit criteria Phase 6:

- [x] Tat ca file va tests align voi architecture Part 3.

---

## Phase 7 - Task 31-33: docs sync, execution sequence closeout, unresolveds

### 7a. Task 31 - Decision log sync

- [x] Cap nhat design doc section Decision Log Part 3 voi status implementation.
- [x] Danh dau item nao da implemented item nao deferred.

### 7b. Task 32 - Sequence verification

- [x] Verify implementation order thuc te khop sequence:
  - [x] Listener callback support
  - [x] Router
  - [x] Entry-point wiring
  - [x] Controller expansion
  - [x] Alert wiring
  - [x] Config updater + evaluate command

### 7c. Task 33 - Open questions closure

- [x] Xac nhan force-evaluate = publish (khong dryrun).
- [x] Xac nhan `/agents set` persist vao `control_config.yaml` + backup.
- [x] Ghi ro "all open questions resolved" trong design tracker.

Exit criteria Phase 7:

- [x] Design/decision/status dong bo, san sang merge.

---

## QA command checklist

- [x] `pytest -q tests/notifications/test_telegram_command_listener.py` â€” 11 passed âœ…
- [x] `pytest -q tests/notifications/test_telegram_router.py` â€” 6 passed âœ…
- [x] `pytest -q tests/multi_agent/test_orchestrator_runtime_apis.py` â€” 11 passed âœ…
- [x] `pytest -q tests/multi_agent/test_keyboard_builder.py` — pass
- [x] `pytest -q tests/multi_agent/test_alert_throttler.py` — pass
- [x] `pytest -q tests/multi_agent/test_config_updater.py` — pass
- [x] `pytest -q tests/multi_agent/test_telegram_controller.py` — pass
- [x] `pytest -q tests/test_entrypoint.py` — pass
- [x] `pytest -q tests/multi_agent tests/notifications` â€” all existing tests pass âœ…

## Acceptance checklist cuoi cung

- [x] Task 19-20 done (alignment + architecture lock). âœ… 2026-04-22
- [x] Task 21 done (listener callback support). âœ… 2026-04-22
- [x] Task 22 done (router implementation). âœ… 2026-04-22
- [x] Task 23 done (namespace dispatch mapping). âœ… 2026-04-22
- [x] Task 24 done (full command matrix). â€” prereqs met (runtime APIs done)
- [x] Task 25 done (interactive help inline keyboard).
- [x] Task 26 done (severity-based alert throttler).
- [x] Task 27 done (response format standards + split behavior).
- [x] Task 28 done (live config updater with persistence).
- [x] Task 29 (force evaluate publishes signal) â€” implemented as `AgentOrchestrator.force_evaluate()`. âœ… 2026-04-22
- [x] Task 30 done (file structure + integration align).
- [x] Task 31-33 done (decision log sync + open question closure).

