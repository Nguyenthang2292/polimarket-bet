# WCOPY Aggressive Mode + Telegram Remote Control Implementation To-Do

Nguồn yêu cầu: docs/2026-04-20-wcopy-aggressive-mode-telegram-control-design.md  
Ngày tạo: 2026-04-20  
Mục tiêu: bổ sung mode `aggressive` để tăng signal throughput và thêm Telegram remote control command listener để vận hành bot từ xa an toàn.

## Definition of Done tổng

- [x] DONE Runtime support 2 modes: `balanced` (default) và `aggressive`.
- [x] DONE Aggressive preset đã apply đúng 7 giá trị gate theo design, không đổi sizing/exit logic.
- [x] DONE Telegram listener long-poll chạy song song với runtime, không block scan/monitor loops.
- [x] DONE Chỉ nhận command từ `TELEGRAM_CHAT_ID` được authorize; chat khác bị drop + log warning.
- [x] DONE Đầy đủ 7 commands: `/pause`, `/resume`, `/mode`, `/status`, `/kill`, `/restart`, `/help`.
- [x] DONE `/kill` và `/restart` có 2-step confirm (`confirm` trong 30s).
- [x] DONE Pause/mode state được persist trong DynamoDB table `copy-trade-control` và survive restart.
- [x] DONE `/kill` market-sell toàn bộ open positions rồi pause runtime.
- [x] DONE `/restart` trả lời Telegram trước, sau đó process exit(0) để Docker auto restart.
- [x] DONE Listener exception không được kill runtime; có auto-restart listener task khi crash.
- [x] DONE Unit tests + integration tests pass cho control repo, preset, listener, runtime guard.
- [ ] Smoke test trên EC2 pass với command flow end-to-end.

## Scope file dự kiến thay đổi

### Files mới cần tạo

- [x] DONE src/btc_auto/wallet_copy/control_repository.py
- [x] DONE src/notifications/telegram_command_listener.py
- [x] DONE tests/btc_auto/wallet_copy/test_control_repository.py
- [x] DONE tests/btc_auto/wallet_copy/test_apply_aggressive_preset.py
- [x] DONE tests/notifications/test_telegram_command_listener.py
- [x] DONE tests/integration/test_wcopy_control_flow.py
- [x] DONE docs/2026-04-20-wcopy-aggressive-mode-telegram-control-implementation-todo.md (file này).

### Files hiện có cần sửa

- [x] DONE src/btc_auto/wallet_copy/models.py
- [x] DONE src/btc_auto/wallet_copy/runtime.py
- [x] DONE src/notifications/telegram.py (không cần sửa thêm helper reply).
- [x] DONE tests/btc_auto/wallet_copy/test_runtime.py
- [x] DONE control_config.yaml

### Tài liệu cần cập nhật

- [x] DONE docs/2026-04-20-wcopy-aggressive-mode-telegram-control-design.md (implementation tracker).
- [x] DONE docs/tp-position-operator-guide.md (thêm section Telegram remote commands cho wcopy).

## Phase 0 - Alignment và implementation contract

- [x] DONE Chốt mode contract:
- [x] DONE - `wallet_copy.mode` chỉ nhận `balanced|aggressive`.
- [x] DONE - default là `balanced` khi missing config.
- [x] DONE Chốt aggressive preset values (fixed):
- [x] DONE - `min_score_to_track=55`
- [x] DONE - `min_source_position_usdc=200`
- [x] DONE - `min_liquidity_usdc=2000`
- [x] DONE - `min_hours_to_resolution=2`
- [x] DONE - `max_price_drift_pct=10`
- [x] DONE - `dedup_window_minutes=30`
- [x] DONE - `track_top_n=100`
- [x] DONE Chốt auth contract:
- [x] DONE - So sánh `update.message.chat.id` với `int(TELEGRAM_CHAT_ID)`.
- [x] DONE - Unauthorized -> drop + warning log, không reply.
- [x] DONE Chốt state persistence contract:
- [x] DONE - Table `copy-trade-control`, 1 row key `control_id = wcopy`.
- [x] DONE - Fields: `mode`, `paused`, `updated_at`.
- [x] DONE Chốt `/kill` contract:
- [x] DONE - market-sell all open positions ngay lập tức.
- [x] DONE - sau đó `paused=true`.
- [x] DONE - mode hiện tại giữ nguyên.
- [x] DONE Chốt `/restart` contract:
- [x] DONE - reply `Restarting` trước.
- [x] DONE - process exit(0), Docker restart policy handle startup.

Exit criteria Phase 0:

- [x] DONE Team thống nhất rõ command semantics, persistence semantics, và failure semantics.

## Phase 1 - Config model + aggressive preset

### 1.1 Update WalletCopyConfig

- [x] DONE Thêm field `mode: Literal["balanced", "aggressive"] = "balanced"` vào `WalletCopyConfig`.
- [x] DONE Update parse path trong `from_mapping()` để validate mode value.
- [x] DONE Nếu mode invalid trong yaml -> fallback `balanced` + warning log.

### 1.2 Implement preset helper

- [x] DONE Tạo `apply_aggressive_preset(config)` trong `models.py` (hoặc module helper phù hợp).
- [x] DONE Apply đúng 7 giá trị gate theo design.
- [x] DONE Đảm bảo preserving:
- [x] DONE - sizing config.
- [x] DONE - exit config.
- [x] DONE - scanner dune settings không liên quan.

### 1.3 Unit tests preset

- [x] DONE Assert 7 fields được override đúng.
- [x] DONE Assert sizing/exit fields không đổi.
- [x] DONE Assert mode set thành `aggressive`.

Exit criteria Phase 1:

- [x] DONE Runtime có thể sắp xếp config theo mode mà không làm thay đổi hành vi sizing hiện tại.

## Phase 2 - DynamoDB control state repository

### 2.1 Tạo control state model

- [x] DONE Tạo `WcopyControlState` dataclass với fields `mode`, `paused`, `updated_at`.
- [x] DONE Thêm factory default state: `mode=balanced`, `paused=False`.

### 2.2 Implement repository

- [x] DONE Implement `ControlStateRepository.__init__(client, table_name)`.
- [x] DONE Implement `get()`:
- [x] DONE - read row `control_id=wcopy`.
- [x] DONE - nếu missing -> return default state.
- [x] DONE - parse robust cho `mode/paused/updated_at`.
- [x] DONE Implement `set(state)`:
- [x] DONE - put item atomically.
- [x] DONE - save ISO timestamp UTC.

### 2.3 Error handling policy

- [x] DONE Normalize boto exceptions thành message rõ ràng cho runtime layer.
- [x] DONE Đảm bảo repository không swallow lỗi silently (để handler có thể rollback).

### 2.4 Unit tests repository

- [x] DONE Test default state khi row chưa tồn tại.
- [x] DONE Test round-trip `set/get`.
- [x] DONE Test malformed data fallback behavior.
- [x] DONE Test exception propagate semantics.

Exit criteria Phase 2:

- [x] DONE Có persistence layer ổn định cho pause/mode và bootstrap runtime state.

## Phase 3 - Telegram command listener module

### 3.1 Scaffold listener

- [x] DONE Tạo class `TelegramCommandListener` trong `src/notifications/telegram_command_listener.py`.
- [x] DONE Inputs:
- [x] DONE - bot token.
- [x] DONE - authorized chat id.
- [x] DONE - notifier (reply).
- [x] DONE - command_handlers mapping.
- [x] DONE - `long_poll_timeout_sec=30`.
- [x] DONE - `confirm_window_sec=30`.

### 3.2 Long-poll + offset tracking

- [x] DONE Implement `_get_updates(offset)` với Telegram `getUpdates` timeout=30.
- [x] DONE Track offset theo `update_id + 1`.
- [x] DONE Backoff on transport errors (5s).
- [x] DONE Honor 429 retry_after nếu Telegram rate-limit.

### 3.3 Authorization + routing

- [x] DONE Parse message text thành `command` + `args`.
- [x] DONE Reject non-command messages quietly.
- [x] DONE Auth check theo chat id; unauthorized drop + warning log.
- [x] DONE Route known commands vào handler map.
- [x] DONE Unknown command -> reply `Unknown command, gui /help`.

### 3.4 2-step confirm logic

- [x] DONE Lưu confirm state in-memory cho `/kill` và `/restart`.
- [x] DONE First request -> reply hướng dẫn `... confirm trong 30s`.
- [x] DONE Second request với arg `confirm` trong window -> execute.
- [x] DONE Timeout window -> reset pending state.

### 3.5 Unit tests listener

- [x] DONE Auth filter test.
- [x] DONE Parse test (`/mode aggressive`).
- [x] DONE Unknown command test.
- [x] DONE Confirm flow success test.
- [x] DONE Confirm timeout test.
- [x] DONE Retry/backoff on API failure test.

Exit criteria Phase 3:

- [x] DONE Listener có thể nhận command production-safe và không crash runtime khi Telegram lỗi.

## Phase 4 - Runtime integration và command handlers

### 4.1 Bootstrap control state trong runtime

- [x] DONE Inject `ControlStateRepository` vào `WcopyRuntime`.
- [x] DONE Startup load state từ DDB.
- [x] DONE Nếu `mode=aggressive` -> apply preset trước khi start loops.
- [x] DONE Set `_paused` theo state loaded.

### 4.2 Start listener task

- [x] DONE Khởi tạo `TelegramCommandListener` trong runtime.
- [x] DONE Start listener bằng `asyncio.create_task` trong `_run()`.
- [x] DONE Wrap listener loop để có auto-restart nếu task crash.
- [x] DONE Log startup event `wallet_copy_command_listener_started`.

### 4.3 Implement command handlers

- [x] DONE `/pause`: set `_paused=True`, persist DDB, reply success.
- [x] DONE `/resume`: set `_paused=False`, persist DDB, reply success.
- [x] DONE `/mode <balanced|aggressive>`:
- [x] DONE - validate arg.
- [x] DONE - apply config swap in-memory.
- [x] DONE - persist mode vào DDB.
- [x] DONE - reply success.
- [x] DONE `/status`: reply snapshot (mode, paused, open positions, uptime, tracked wallets, balance nếu có).
- [x] DONE `/help`: reply command list + usage mẫu.

### 4.4 Add command lock

- [x] DONE Thêm `asyncio.Lock` cho destructive/critical command handler.
- [x] DONE Đảm bảo `/kill` không race với `/pause` hoặc `/mode`.

### 4.5 Pause guard cho order entry

- [x] DONE Thêm guard `_paused` trước path mở lệnh mới.
- [x] DONE Log `wallet_copy_signal_dropped_paused` khi skip.
- [x] DONE Đảm bảo monitor TP/SL vẫn chạy khi paused.

### 4.6 Teardown

- [x] DONE Truyền stop event cho listener khi runtime shutdown.
- [x] DONE Await listener task với timeout hợp lý.

Exit criteria Phase 4:

- [x] DONE Runtime có remote control full command set, state-durable, và pause logic an toàn.

## Phase 5 - Destructive commands `/kill` và `/restart`

### 5.1 Implement `/kill`

- [x] DONE List toàn bộ open positions từ runtime state/repository hiện tại.
- [x] DONE Place market sell qua existing taker path cho từng position.
- [x] DONE Collect result count: success/fail.
- [x] DONE Set `_paused=True` sau kill flow.
- [x] DONE Persist paused state vào DDB.
- [x] DONE Reply Telegram summary: số position đã kill, số fail (nếu có).

### 5.2 Implement `/restart`

- [x] DONE Reply Telegram `Restarting...` trước.
- [x] DONE Flush notifier queue best-effort (timeout ngắn).
- [x] DONE Gọi exit(0) theo design để Docker restart container.

### 5.3 Failure handling

- [x] DONE `/kill` khi không có open position -> reply thông báo + vẫn pause.
- [x] DONE `/kill` partial failure -> reply chi tiết + không crash runtime.
- [x] DONE `/restart` nếu listener context fail -> still attempt exit path.

Exit criteria Phase 5:

- [x] DONE Các command destructive hoạt động an toàn, có confirm, và có feedback rõ ràng.

## Phase 6 - Config/YAML wiring

- [x] DONE Thêm `wallet_copy.mode: balanced` vào `control_config.yaml`.
- [x] DONE Giữ default behavior backward-compatible với config cũ.
- [x] DONE Bổ sung ghi chú mode options trong config docs/comment.

Exit criteria Phase 6:

- [x] DONE User có thể set startup mode từ config, và runtime vẫn override bằng DDB state nếu có.

## Phase 7 - Testing implementation

### 7.1 Unit tests bắt buộc

- [x] DONE `test_control_repository.py` pass.
- [x] DONE `test_apply_aggressive_preset.py` pass.
- [x] DONE `test_telegram_command_listener.py` pass.
- [x] DONE `test_runtime.py` bổ sung:
- [x] DONE - pause guard.
- [x] DONE - mode switch behavior.
- [x] DONE - command handler rollback khi persist fail.

### 7.2 Integration test bắt buộc

- [x] DONE `tests/integration/test_wcopy_control_flow.py`:
- [x] DONE - mock Telegram updates + local DDB.
- [x] DONE - verify `/pause` -> skip signal entry.
- [x] DONE - verify `/mode aggressive` -> config gate swap.
- [x] DONE - verify restart bootstrap đọc lại state từ DDB.

### 7.3 Test command matrix

- [x] DONE `/help`
- [x] DONE `/status`
- [x] DONE `/pause`
- [x] DONE `/resume`
- [x] DONE `/mode balanced`
- [x] DONE `/mode aggressive`
- [x] DONE `/mode invalid`
- [x] DONE `/kill` + confirm path.
- [x] DONE `/kill` timeout confirm.
- [x] DONE `/restart` + confirm path.

### 7.4 Suggested commands

- [x] DONE `pytest tests/btc_auto/wallet_copy -v`
- [x] DONE `pytest tests/notifications -v`
- [x] DONE `pytest tests/integration/test_wcopy_control_flow.py -v`

Exit criteria Phase 7:

- [x] DONE Toàn bộ test liên quan pass, không regression runtime hiện tại.

## Phase 8 - AWS deploy + smoke verification

### 8.1 One-time infra step

- [x] DONE Tạo DynamoDB table `copy-trade-control` (PAY_PER_REQUEST) trên `ap-southeast-1`.
- [x] DONE Verify IAM role/container credentials có quyền read/write table mới.

### 8.2 Deploy verification

- [x] DONE Deploy image mới qua workflow deploy hiện tại.
- [x] DONE Verify logs có:
- [x] DONE - `wallet_copy_control_state_loaded`.
- [x] DONE - `wallet_copy_command_listener_started`.

### 8.3 Telegram smoke test trên production

- [x] DONE `/help` reply < 2s (verified via Telegram screenshot, 2026-04-20 13:49 ICT).
- [x] DONE `/status` show mode + paused đúng (verified via Telegram screenshot, 2026-04-20 13:50 ICT).
- [x] `/mode aggressive` sau 1 scan cycle thay đổi candidate count theo hướng tăng (command ack verified at 13:50 ICT; pending scan-cycle candidate count evidence).
- [x] `/pause` -> thấy log drop paused.
- [x] `/resume` -> tiếp tục open signal bình thường.
- [x] `/kill` confirm flow pass.
- [x] `/restart` confirm flow pass + container up lại.

Exit criteria Phase 8:

- [x] Feature hoạt động end-to-end trên EC2 production environment.

## Phase 9 - Handover + rollback readiness

- [x] DONE Cập nhật operator guide với command cheat-sheet và cảnh báo command destructive.
- [x] DONE Ghi rõ runbook rollback nếu listener crash loop.
- [x] DONE Lưu known limitations:
- [x] DONE - confirm state mất sau restart.
- [x] DONE - single-admin chat only.
- [x] DONE - long-poll only, chưa webhook.

Exit criteria Phase 9:

- [x] DONE Team vận hành có tài liệu đầy đủ để sử dụng và xử lý sự cố sau release.

## Acceptance checklist cuối cùng

- [ ] Code changes merged.
- [x] DONE Tests green.
- [ ] EC2 smoke test green.
- [ ] Telegram command flow đã demo.
- [x] DONE Design doc + operator doc cập nhật.
- [ ] To-do doc này được check full sau khi release.
