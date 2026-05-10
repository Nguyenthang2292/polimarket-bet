# Hermes Live Trading Control Design

**Date:** 2026-05-09
**Status:** Design approved for implementation planning
**Scope:** Move all live trading Telegram slash-command control behind Hermes.

## Understanding Summary

- Telegram command input must be centralized in Hermes.
- `live_trading` must no longer poll Telegram, register slash commands, or create a `TelegramCommandListener`.
- Existing live commands remain available through Hermes under the `/live ...` namespace.
- Runtime commands such as `/live scan_now` and `/live provider_reset` must take effect immediately.
- Hermes is responsible for Telegram auth, command parsing, help text, audit logging, and user-facing replies.
- `live_trading` may continue outbound Telegram notifications, summaries, and alerts, but not inbound command handling.
- If direct live runtime control is unavailable, Hermes should still be able to report service/log status through systemd tooling.

## Assumptions

- Hermes and `live_trading` run on the same EC2 host.
- One or a small number of operators are allowed through Telegram allowlist config.
- Expected command latency is under a few seconds for normal status/action calls.
- The control interface is local-only and not exposed on a public network interface.
- Hermes is the only process allowed to call the live control interface.
- Backward compatibility for old top-level live commands such as `/scan_now` is not required.
- `control_config.yaml` remains the durable config source for tunables that should survive restart.

## Non-Functional Requirements

### Performance

- `/live status`, `/live balance`, `/live prefilter`, `/live take_profit`, and `/live order_cap` should reply within 2 seconds in healthy conditions.
- `/live scan_now` and `/live provider_reset` should acknowledge after the runtime accepts the command, not after a full scan finishes.
- Hermes should use short client timeouts, recommended 3 seconds for control calls and 5 seconds for balance/status calls that may touch DynamoDB.

### Scale

- Designed for one host and one active `live_trading` runtime.
- Designed for low command volume from human operators, not high-throughput automation.
- The API contract should allow future multi-instance extension by adding an `instance_id`, but v1 should not implement routing complexity.

### Security

- Telegram auth remains in Hermes.
- The live control socket must be local-only.
- Prefer Unix domain socket with filesystem permissions over localhost TCP.
- Socket path should live under `/run/polimarket/live-trading-control.sock`.
- Socket owner/group should allow `hermes` to connect and prevent arbitrary local users from controlling live trading.
- Dangerous actions should be logged with command name, Telegram user/chat metadata, requested args, result, and latency.

### Reliability

- Hermes must degrade cleanly when the live socket is missing, timed out, or returns an error.
- Hermes must distinguish runtime-control failures from service status failures.
- `live_trading` must not crash if the control server fails to bind; it should log the failure and continue trading only if the failure mode is explicitly allowed.
- Control request handlers must not block scan loops for long-running work.

### Maintenance

- Live command behavior should move out of Telegram-specific handler code into reusable live control service functions.
- Hermes should own command text, namespace routing, and Telegram reply formatting.
- Keep a small, versioned JSON contract between Hermes and live.

## Recommended Architecture

Use a local Unix domain socket control API exposed by `live_trading` and consumed by Hermes.

```
Telegram operator
  -> Hermes Telegram listener
  -> Hermes /live command router
  -> LiveControlClient
  -> /run/polimarket/live-trading-control.sock
  -> live_trading LiveControlServer
  -> LiveTradingRuntime / control_config.yaml / TP service / balance reader
```

Only Hermes polls Telegram. `live_trading` removes its inbound Telegram listener path and no longer sets bot commands. Its Telegram bridge remains outbound-only.

## Command Namespace

Hermes should expose these commands:

| Telegram command | Live control action | Notes |
| --- | --- | --- |
| `/live help` | none | Hermes-rendered help. |
| `/live status` | `status` | Scan state, provider circuits, service/runtime health. |
| `/live balance` | `balance` | Account balance and allowances. |
| `/live scan_now` | `scan_now` | Reset provider circuits and wake scan immediately. |
| `/live provider_reset [all|grok|gemini]` | `provider_reset` | Reset provider circuit state. |
| `/live prefilter [on|off]` | `prefilter_get` / `prefilter_set` | Persist in `control_config.yaml`; runtime controller applies shortly. |
| `/live take_profit [on|off]` | `take_profit_get` / `take_profit_set` | Persist config and apply to TP service if available. |
| `/live order_cap [amount]` | `order_cap_get` / `order_cap_set` | Persist `order_max_usdc`; `0` disables cap. |

Old top-level commands such as `/scan_now`, `/provider_reset`, `/balance`, `/prefilter`, `/take_profit`, and `/order_cap` should not be registered by live trading.

## Live Control API Contract

Use newline-delimited JSON over Unix domain socket for v1. Each request and response is one JSON object followed by `\n`.

Request:

```json
{
  "version": 1,
  "request_id": "uuid",
  "action": "status",
  "args": {},
  "actor": {
    "source": "telegram",
    "user_id": "123456",
    "chat_id": "123456"
  }
}
```

Response:

```json
{
  "version": 1,
  "request_id": "uuid",
  "ok": true,
  "message": "[LIVE] Status\nScan enabled: true",
  "data": {
    "scan_enabled": true
  }
}
```

Error response:

```json
{
  "version": 1,
  "request_id": "uuid",
  "ok": false,
  "error_code": "invalid_provider",
  "message": "Usage: /live provider_reset [all|grok|gemini]"
}
```

Recommended error codes:

- `invalid_request`
- `unknown_action`
- `invalid_args`
- `runtime_unavailable`
- `control_config_write_failed`
- `balance_unavailable`
- `internal_error`
- `timeout`

## Component Design

### live_trading: LiveControlServer

Add a small async server owned by the live headless runtime lifecycle.

Responsibilities:

- Bind `/run/polimarket/live-trading-control.sock`.
- Remove stale socket file on clean startup.
- Accept one request per connection.
- Validate `version`, `request_id`, `action`, and `args`.
- Dispatch to live control handlers.
- Return structured JSON response.
- Close connections after response.

The server should run as a background task next to `fast_scan_control_task` and `order_cap_control_task`.

### live_trading: LiveControlHandlers

Refactor existing command behavior from `src/live_trading/headless_mod/commands.py` into Telegram-agnostic functions.

Suggested split:

- `src/live_trading/headless_mod/control.py`
- Keep pure formatting and dispatch in one place.
- Let old `commands.py` disappear or become test-only compatibility during migration.

Handlers should receive:

- `runtime`
- `tp_position_service`
- balance/dynamo reader access
- config load/write functions

They should not import Telegram listener classes or Telegram notifier classes.

### Hermes: LiveControlClient

Add a Hermes-side client that connects to the Unix socket, sends one JSON request, waits for one JSON response, and maps transport failures to operator-friendly replies.

Responsibilities:

- Generate `request_id`.
- Add actor metadata from Telegram.
- Enforce per-command timeout.
- Validate response `version` and `request_id`.
- Return structured result to the Hermes command router.

### Hermes: `/live` Command Router

Add a Hermes Telegram handler for top-level `/live`.

Parsing:

- First arg is subcommand.
- Missing subcommand defaults to help.
- Unknown subcommand returns `/live help`.
- Preserve args after subcommand and pass them to the relevant action.

Examples:

```text
/live status
/live scan_now
/live provider_reset grok
/live prefilter off
/live take_profit on
/live order_cap 250
```

## Runtime Behavior By Command

### `/live status`

Live returns:

- `scan_enabled`
- provider circuit state for `grok` and `gemini`
- TP scan enabled state if available
- fast scanner enabled state from current config/runtime controller
- order cap
- optional last scan timestamps if already available

Hermes may append systemd service state if socket is down.

### `/live scan_now`

Live calls:

```python
runtime.trigger_scan_now(reset_provider_circuits=True)
```

Return immediately after wake signal is accepted. Do not wait for scan completion.

### `/live provider_reset`

Live calls:

```python
runtime.reset_provider_circuit(provider)
```

Allowed provider args: `all`, `grok`, `gemini`.

### `/live balance`

Reuse current balance lookup behavior:

- Prefer `runtime.get_account_balance_allowance()`.
- Fallback to Dynamo reader `get_account_balance_allowance()`.
- Return `balance`, `allowance`, `wallet`, and `clob` fields where available.

### `/live prefilter`

Without args, return current state.

With `on|off`:

- Write `fast_scan_enabled` to `control_config.yaml`.
- Let existing fast-scan controller pick up the change.
- Return "applies within 5 seconds" if current controller behavior is preserved.

### `/live take_profit`

Without args, return current TP state.

With `on|off`:

- Write `tp_pos_enabled` to `control_config.yaml`.
- If TP service is available, call `apply_config` and/or `set_scan_enabled`.
- Return runtime apply status.

### `/live order_cap`

Without args, return current cap.

With amount:

- Validate numeric value `>= 0`.
- Write `order_max_usdc` to `control_config.yaml`.
- `0` means disabled.
- Existing order-cap controller applies shortly.

## Security Model

### Preferred Unix Socket Permissions

Systemd should create or allow:

```text
/run/polimarket
  owner: polimarket
  group: hermes
  mode: 0770
```

Socket:

```text
/run/polimarket/live-trading-control.sock
  owner: polimarket
  group: hermes
  mode: 0660
```

`live-trading.service` runs as `polimarket`.
Hermes service user belongs to group `hermes` or a shared control group.

### Optional Shared Secret

Filesystem permissions should be enough for v1 on one host. If the deployment has untrusted local users, add an `HERMES_LIVE_CONTROL_TOKEN` env var and require it in the request envelope.

## Failure Modes

| Failure | Hermes response | Follow-up path |
| --- | --- | --- |
| Socket missing | "live runtime control unavailable" | Include systemd active state and suggest `/polymarket-bot-manager logs live_trading`. |
| Socket timeout | "live runtime did not respond before timeout" | Log timeout with request id. |
| Invalid args | Usage text for `/live <subcommand>`. | No service action. |
| Config write fails | Clear failed-to-persist message. | Include config path if safe. |
| Live handler exception | Generic internal error to Telegram, full stack in live logs. | Hermes logs request id. |
| Hermes command parse failure | `/live help`. | No socket call. |

## Migration Plan

1. Add Telegram-agnostic live control handlers that preserve current behavior.
2. Add live Unix socket control server and lifecycle wiring.
3. Add Hermes LiveControlClient.
4. Add Hermes `/live` command router and help text.
5. Remove live Telegram command listener startup from `live_trading`.
6. Remove live bot command registration from `live_trading`.
7. Update deploy/systemd config to stop setting `TELEGRAM_COMMAND_LISTENER_ENABLED=true` for live.
8. Update runbook to document `/live ...` commands and one-poller invariant.
9. Keep outbound Telegram notifier/bridge intact unless explicitly disabled by deployment.

## Backward Compatibility

No backward compatibility is required for old live top-level slash commands.

During rollout, do not register both old and new command sets on the same Telegram bot. The production invariant should be:

```text
Only Hermes polls Telegram getUpdates.
```

## Testing Strategy

### Unit Tests

- Live control handler tests for each action and invalid args.
- Config write tests for `prefilter`, `take_profit`, and `order_cap`.
- Hermes client tests for success, timeout, bad JSON, request id mismatch, and `ok=false`.
- Hermes `/live` parser tests for missing/unknown subcommands and arg forwarding.

### Integration Tests

- Start a temporary Unix socket server and verify Hermes client request/response.
- Start live control server with fake runtime and call `scan_now` and `provider_reset`.
- Verify `live_trading` headless runtime does not instantiate `TelegramCommandListener`.

### Deployment Verification

- `systemctl status live-trading.service`
- `systemctl status hermes.service`
- Send `/live status` to Hermes bot.
- Send `/live scan_now` and verify live logs show wake signal.
- Send `/live provider_reset grok` and verify provider circuit reset log.
- Verify no Telegram HTTP 409 `getUpdates` conflict appears in logs.

## Decision Log

| Decision | Alternatives | Rationale |
| --- | --- | --- |
| Centralize Telegram polling in Hermes | Let live and Hermes both poll | Prevents `getUpdates` conflict and gives one auth/audit surface. |
| Use `/live ...` namespace | Keep top-level commands | Avoids command collision with other bot/service commands. |
| Use Unix domain socket local control API | File queue, config+restart, public HTTP | Provides immediate runtime actions with small attack surface. |
| Keep outbound live notifications | Disable all Telegram in live | Alerts/summaries are useful and do not conflict with polling. |
| Preserve `control_config.yaml` for durable tunables | Keep all changes in memory | Existing controllers already consume config and persistence survives restart. |
| No old command compatibility | Add aliases `/scan_now`, `/balance`, etc. | Avoids ambiguity and enforces Hermes namespace. |

## Implementation Handoff Checklist

- [ ] Define `LiveControlRequest` and `LiveControlResponse` models.
- [ ] Extract live command behavior into Telegram-agnostic handlers.
- [ ] Add live Unix socket server lifecycle.
- [ ] Add Hermes live control client.
- [ ] Add Hermes `/live` Telegram handler.
- [ ] Remove live inbound Telegram command listener wiring.
- [ ] Remove live `set_my_commands` registration.
- [ ] Update systemd/deploy docs and env examples.
- [ ] Add unit and integration tests.
- [ ] Verify production has only one `getUpdates` poller.

