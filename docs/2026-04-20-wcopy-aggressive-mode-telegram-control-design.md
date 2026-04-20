# WCOPY — Aggressive Mode + Telegram Remote Control (Design)

**Date:** 2026-04-20
**Status:** Design approved (Approach A)
**Scope:** `src/btc_auto/wallet_copy/`, `src/notifications/`, `control_config.yaml`, DynamoDB

---

## 1. Understanding Summary

- **Feature 1 — Aggressive mode:** thêm một preset mới cho wcopy nới toàn bộ 6 signal gates (wallet + market + dedup) để tăng số lệnh copy. Sizing giữ nguyên. Mode hiện tại (`balanced`) vẫn là default.
- **Feature 2 — Telegram remote control:** thêm inbound listener (long-poll `getUpdates`) chạy song song với `_telegram_summary_loop`. Chấp nhận 7 lệnh: `/pause`, `/resume`, `/mode`, `/status`, `/kill`, `/restart`, `/help`.
- **Vì sao:** hiện tại ít lệnh (gates chặt), user cần preset "bắn nhiều" + khả năng bật/tắt/đổi mode nhanh từ điện thoại mà không cần SSH vào EC2.
- **Ai dùng:** chỉ chủ bot (authorized `TELEGRAM_CHAT_ID`). Message từ chat khác bị drop + log warning.
- **Key constraints:** runtime đang chạy trong container trên EC2, state in-memory → `paused`/`mode` phải persist qua DynamoDB để survive container restart. Listener phải best-effort, exception trong listener không được kill runtime.
- **Non-goals:** không multi-user admin, không inline keyboards, không webhook (long-poll đủ cho single-user scale).

---

## 2. Assumptions (locked)

| # | Assumption |
|---|-----------|
| 1 | Aggressive preset values (fixed): `min_score_to_track=55`, `min_source_position_usdc=200`, `min_liquidity_usdc=2000`, `min_hours_to_resolution=2`, `max_price_drift_pct=10`, `dedup_window_minutes=30`, `track_top_n=100` |
| 2 | Mode activation via config `wallet_copy.mode: balanced\|aggressive` (default `balanced`). Runtime đọc preset tương ứng khi startup. |
| 3 | Auth: `update.message.chat.id == int(TELEGRAM_CHAT_ID)`. Message từ chat khác → log warning + drop (không reply). |
| 4 | Pause/mode persistence: DynamoDB table mới `copy-trade-control` (single-row schema). |
| 5 | `/kill`: market sell ngay cho tất cả open positions (dùng existing Polymarket taker path), sau đó pause. KHÔNG revert mode. |
| 6 | `/restart`: process exit(0) → Docker `--restart unless-stopped` tự start lại. KHÔNG mount docker socket. |
| 7 | Listener: class `TelegramCommandListener`, asyncio task trong `WcopyRuntime._run()`. `getUpdates` với `timeout=30` long-poll, offset tracking. |
| 8 | Reply xác nhận ngay cho mọi command (≤1s). Command lỗi → reply error message. |
| 9 | `/kill` và `/restart` yêu cầu 2-step confirm: gửi `/kill` → bot reply "Gửi `/kill confirm` trong 30s". Token confirm timeout. |

---

## 3. Decision Log

| # | Decision | Alternatives | Reason |
|---|----------|--------------|--------|
| D-1 | Aggressive = chỉ loosen gates, sizing không đổi | (B) chỉ tăng sizing; (C) cả hai | User muốn "bắn nhiều lệnh hơn", sizing đã tuned ok |
| D-2 | Nới tất cả 6 gates | (B) chỉ wallet; (C) chỉ market | User muốn mode mạnh nhất |
| D-3 | 7 commands full control | (A) chỉ pause/resume; (B) + mode | User cần full remote control |
| D-4 | DynamoDB cho pause state | Local file volume | User chuyển full lên cloud, không bật máy local thường xuyên |
| D-5 | `/kill` = market sell ngay | Pause + để TP/SL tự trigger | User muốn emergency exit thật sự |
| D-6 | `/restart` qua process exit | systemd unit | Docker restart policy đã có sẵn, không cần extra infra |
| D-7 | 2-step confirm cho destructive commands | Single-step | Tránh fat-finger trên mobile |
| D-8 | Approach A (integrated asyncio listener + hot-reload) | (B) sidecar; (C) restart-only | 1-container đơn giản, hot-reload UX tốt, isolation đạt qua try/except wrap |
| D-9 | Thêm `/help` liệt kê commands | Không có help | User yêu cầu cuối brainstorm |

---

## 4. Architecture

```
┌─────────────────── Docker container: wcopy ──────────────────┐
│                                                              │
│  ┌─────────────── WcopyRuntime (asyncio loop) ─────────────┐ │
│  │                                                         │ │
│  │  ┌──────────────┐  ┌─────────────────┐  ┌─────────────┐ │ │
│  │  │  Scanner     │  │  Monitor        │  │  Executor   │ │ │
│  │  │  (periodic)  │  │  (periodic)     │  │  (on sig)   │ │ │
│  │  └──────┬───────┘  └────────┬────────┘  └──────┬──────┘ │ │
│  │         │                   │                  │        │ │
│  │         ▼                   ▼                  ▼        │ │
│  │  ┌──────────────────────────────────────────────────┐   │ │
│  │  │  self._config  (WalletCopyConfig, hot-reload)    │   │ │
│  │  │  self._paused  (bool, hot-reload)                │   │ │
│  │  └───────────────────▲──────────────────────────────┘   │ │
│  │                      │                                  │ │
│  │  ┌───────────────────┴──────────────────────────────┐   │ │
│  │  │  TelegramCommandListener  (asyncio task)         │   │ │
│  │  │   - getUpdates long-poll (30s timeout)           │   │ │
│  │  │   - auth check (chat_id whitelist)               │   │ │
│  │  │   - command router + 2-step confirm state        │   │ │
│  │  └────────┬──────────────────────────────┬──────────┘   │ │
│  │           │                              │              │ │
│  │           ▼                              ▼              │ │
│  │  ┌───────────────────┐        ┌─────────────────────┐   │ │
│  │  │ TelegramNotifier  │        │ ControlStateRepo    │   │ │
│  │  │ (send_async)      │        │ (DynamoDB CRUD)     │   │ │
│  │  └─────────┬─────────┘        └──────────┬──────────┘   │ │
│  │            │                              │             │ │
│  └────────────┼──────────────────────────────┼─────────────┘ │
│               │                              │               │
└───────────────┼──────────────────────────────┼───────────────┘
                │                              │
                ▼                              ▼
        api.telegram.org            DynamoDB: copy-trade-control
```

**Key flows:**

1. **Startup**: runtime đọc mode từ DynamoDB (nếu có) → override `wallet_copy.mode` trong config → apply preset → start scanner/monitor/listener.
2. **`/mode aggressive`**: listener → ghi DynamoDB → swap `self._config` với preset aggressive → scan cycle kế áp dụng gates mới.
3. **`/pause`**: listener → ghi DynamoDB `paused=true` → set `self._paused=True`. Executor check flag trước khi mở order. Monitor (TP/SL + exit) vẫn chạy.
4. **`/kill`**: listener → 2-step confirm → loop qua `open_positions` → place market sell → set `self._paused=True`.
5. **`/restart`**: listener → 2-step confirm → reply "restarting" → `os._exit(0)` → Docker restart policy kick in.

---

## 5. Module Design

### 5.1 New module: `src/btc_auto/wallet_copy/control_repository.py`

```python
@dataclass(frozen=True)
class WcopyControlState:
    mode: Literal["balanced", "aggressive"]
    paused: bool
    updated_at: datetime

class ControlStateRepository:
    """DynamoDB-backed single-row control state."""

    TABLE_SUFFIX = "control"  # full name = {prefix}-{suffix}
    ROW_KEY = "wcopy"          # partition key value (hash-only table)

    def __init__(self, client, table_name: str) -> None: ...
    def get(self) -> WcopyControlState: ...      # returns default if missing
    def set(self, state: WcopyControlState) -> None: ...
```

**Table schema** (`copy-trade-control`):

- PK: `control_id` (STRING, = `"wcopy"`)
- Attrs: `mode` (STRING), `paused` (BOOL), `updated_at` (ISO string)
- Billing: PAY_PER_REQUEST

### 5.2 New module: `src/notifications/telegram_command_listener.py`

```python
class TelegramCommandListener:
    def __init__(
        self,
        bot_token: str,
        authorized_chat_id: int,
        notifier: TelegramNotifier,         # for replies
        command_handlers: dict[str, Callable[[list[str]], Awaitable[str]]],
        *,
        long_poll_timeout_sec: int = 30,
        confirm_window_sec: int = 30,
    ) -> None: ...

    async def run(self, stop_event: asyncio.Event) -> None:
        """Long-poll loop; exits when stop_event is set."""

    # Internals:
    async def _get_updates(self, offset: int) -> list[dict]: ...
    async def _handle_update(self, update: dict) -> None: ...
    def _is_authorized(self, chat_id: int) -> bool: ...
    async def _route(self, command: str, args: list[str], chat_id: int) -> None: ...
```

**2-step confirm state**: dict `{command_name: expiry_timestamp}`. First call sets expiry, second call (same command + `confirm` arg) within window triggers handler.

### 5.3 Modified: `src/btc_auto/wallet_copy/models.py`

Thêm `WalletCopyConfig.mode: Literal["balanced", "aggressive"] = "balanced"`.

Thêm hàm:

```python
def apply_aggressive_preset(config: WalletCopyConfig) -> WalletCopyConfig:
    """Return new config with aggressive gates; preserve sizing/exit/scanner.dune_*."""
    return replace(config, mode="aggressive",
        scanner=replace(config.scanner, min_score_to_track=55.0, track_top_n=100),
        monitor=replace(config.monitor, min_source_position_usdc=200.0),
        signal=replace(config.signal,
            min_liquidity_usdc=2000.0,
            min_hours_to_resolution=2.0,
            max_price_drift_pct=10.0,
            dedup_window_minutes=30,
        ),
    )
```

### 5.4 Modified: `src/btc_auto/wallet_copy/runtime.py`

**Startup** (`_run`):

```python
# NEW: load control state
control_state = self._control_repo.get()
if control_state.mode == "aggressive":
    self._config = apply_aggressive_preset(self._config)
self._paused = control_state.paused

# NEW: start command listener as background task
self._listener_task = asyncio.create_task(
    self._command_listener.run(self._stop_event),
    name="wcopy-telegram-commands",
)
```

**Executor guard** — trước khi mở lệnh mới:

```python
if self._paused:
    LOGGER.info("wallet_copy_signal_dropped_paused", extra={"signal_id": signal.id})
    return
```

**Command handlers** (register with listener):

| Command | Handler (async) | Reply |
|---------|-----------------|-------|
| `/pause` | set `_paused=True`, persist DDB | "✅ Paused. Sẽ không mở lệnh mới." |
| `/resume` | set `_paused=False`, persist DDB | "✅ Resumed. Đang scan signals." |
| `/mode <x>` | validate arg, swap config, persist | "✅ Mode → {x}. Preset gates đã áp dụng." |
| `/status` | dump current snapshot | formatted multi-line status |
| `/kill` (+confirm) | market-sell all, pause, persist | "🚨 Killed N positions. Paused." |
| `/restart` (+confirm) | reply, then `os._exit(0)` | "🔄 Restarting…" |
| `/help` | static text | list commands + usage |

**Teardown** (`_shutdown`): `self._stop_event.set()`, `await self._listener_task`.

### 5.5 Modified: `control_config.yaml`

```yaml
wallet_copy:
  enabled: true
  mode: balanced        # NEW: balanced | aggressive (default balanced)
  bankroll_usdc: 300
  # ... rest unchanged
```

Preset values **không** ghi trong yaml — hardcode trong `apply_aggressive_preset()` để user không vô tình tweak preset qua yaml (yaml chỉ toggle mode).

---

## 6. Error Handling

| Error | Response |
|-------|----------|
| `getUpdates` HTTP error | log warning, back-off 5s, retry |
| Telegram API rate-limit (429) | back-off theo `retry_after` header |
| DynamoDB write fail trong command handler | reply "❌ State persist failed: {err}"; rollback in-memory flag |
| Unknown command | reply "❓ Unknown command. Gửi /help." |
| `/mode` arg invalid | reply "❌ Mode phải là `balanced` hoặc `aggressive`." |
| `/kill` khi không có position nào | reply "ℹ️ Không có open position để kill. Đã pause." |
| Listener task crash | log exception, `asyncio.create_task` restart sau 5s, Telegram alert "⚠️ Listener crashed, restarted" |
| 2-step confirm timeout | drop pending state silently, next command bắt đầu lại |

**Isolation guarantee**: listener task exceptions được catch trong outer wrapper trong `run()` — runtime chính (scanner/monitor/executor) không bao giờ bị ảnh hưởng.

---

## 7. Edge Cases

1. **Container restart giữa lúc pending confirm** → confirm state in-memory → mất, user phải gửi lại command đầu. OK, acceptable.
2. **Hai message `/mode aggressive` liên tiếp** → handler idempotent: ghi DDB + swap config, không crash.
3. **`/kill` đang chạy thì `/pause` đến** → `/kill` handler acquire `self._command_lock` (asyncio.Lock) → `/pause` đợi.
4. **Mode switch giữa scan cycle** → gates đang đọc là config cũ tiếp tục finish cycle; cycle kế đọc config mới. Không cần interrupt.
5. **Clock skew giữa container và Telegram server** → long-poll không dựa vào local time, dùng offset từ `update_id`. OK.
6. **TELEGRAM_BOT_TOKEN invalid** → startup: notifier disabled → listener detect → log ERROR + không start task. Runtime vẫn hoạt động (không có remote control).
7. **`/restart` khi CI/CD đang deploy** → container bị kill 2 lần, Docker vẫn restart. Idempotent.
8. **Aggressive preset làm bot open quá nhiều position** → bankroll check (`our_bankroll_usdc`) vẫn enforce → khi cạn balance, new signals tự drop. Protection sẵn có.

---

## 8. Testing Strategy

### Unit tests (pytest)

- `test_control_repository.py`: get default, set/get round-trip, mock DDB.
- `test_apply_aggressive_preset.py`: verify 7 fields được swap, sizing/exit không đổi.
- `test_telegram_command_listener.py`:
  - auth filter (drop wrong chat_id)
  - command parsing (`/mode aggressive` → `command="mode"`, `args=["aggressive"]`)
  - 2-step confirm: first call → pending; second call within window → execute; second call after window → new pending.
  - unknown command → reply unknown.
- `test_runtime_pause_guard.py`: `_paused=True` → executor skips signal.

### Integration test

- `tests/integration/test_wcopy_control_flow.py`: spin up runtime with mock Telegram + local DynamoDB; send fake update JSON cho listener; assert state changes.

### Manual smoke test trên EC2 (sau deploy)

1. `/help` → reply danh sách 7 commands.
2. `/status` → reply snapshot (mode, paused, tracked count, balance, open positions).
3. `/mode aggressive` → reply OK; sau 1 scan cycle, count of candidates tăng (check logs `wallet_copy_scan_completed`).
4. `/pause` → reply OK; new signal → log `wallet_copy_signal_dropped_paused`.
5. `/resume` → reply OK.
6. `/mode balanced` → reply OK, revert preset.
7. `/kill` → 2-step confirm flow.
8. `/restart` → 2-step confirm; container restart within 5s.

---

## 9. Re-deploy steps (EC2)

Sau khi merge PR vào `main`:

1. **CI/CD tự động**:
   - Workflow `.github/workflows/deploy-wcopy.yml` trigger khi push vào paths: `src/btc_auto/wallet_copy/**`, `src/notifications/**`, `control_config.yaml`, `Dockerfile.wcopy`.
   - Build ARM64 image → scp sang EC2 → `deploy_wcopy.sh` load + restart container.

2. **Pre-deploy — tạo DynamoDB table** (chỉ 1 lần, trước deploy code):

   ```bash
   aws dynamodb create-table \
     --table-name copy-trade-control \
     --attribute-definitions AttributeName=control_id,AttributeType=S \
     --key-schema AttributeName=control_id,KeyType=HASH \
     --billing-mode PAY_PER_REQUEST \
     --region ap-southeast-1
   ```

   Hoặc nếu có Terraform/IaC: thêm resource, apply.

3. **Verify sau deploy**:

   ```bash
   ssh -i tmp/wcopy-prod-deploy-*.pem ec2-user@<EC2_IP> \
     "docker ps --filter name=wcopy && docker logs wcopy --tail 50 | grep -E 'command_listener|control_state'"
   ```

   Expected log lines:
   - `wallet_copy_control_state_loaded mode=balanced paused=False`
   - `wallet_copy_command_listener_started`

4. **Smoke test**: gửi `/help` qua Telegram, expect reply trong <2s.

5. **Rollback**: nếu listener crash loop, gửi `/restart` không có tác dụng (listener chết) → SSH vào EC2:

   ```bash
   docker stop wcopy
   docker run -d --name wcopy --restart unless-stopped \
     --env-file ~/wcopy/.env <previous-image-tag>
   ```

---

## 10. Open Items (for future iterations)

- (Nice-to-have) `/config get <key>` và `/config set <key> <value>` để tweak thresholds cá nhân mà không cần đổi mode — defer.
- (Nice-to-have) Telegram inline keyboard thay cho slash commands — defer.
- (Nice-to-have) Per-wallet block/unblock via `/block <address>` — defer.
- (Nice-to-have) Scheduled auto-pause (vd pause từ 02:00-08:00 UTC) — defer.

---

**End of design.**

---

## 11. Implementation Tracker (2026-04-20)

- DONE: Phase 0 -> Phase 7 implemented in codebase.
- DONE: unit/integration tests for preset, control repo, listener, runtime flow are passing.
- Pending: Phase 8 production deploy + EC2 smoke verification.
- Pending: Final release handover checklist (Phase 9 + final acceptance checkboxes).
