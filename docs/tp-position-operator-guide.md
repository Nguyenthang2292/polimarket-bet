# TP Position Tab - Operator Guide

## 1) Scope

- TP Position tab is for Live mode only.
- In Paper mode, the scanner is disabled and no close order is sent.
- Trigger formula is position-level only:
  - current_usdc = best_bid * net_qty
  - pnl_pct = (current_usdc / cost_usdc - 1) * 100
  - close triggers when pnl_pct >= target_pct

## 2) Configuration

Default values:

- tp_pos_enabled: false
- tp_pos_target_pct: 10.0
- tp_pos_slippage_pct: 2.0
- tp_pos_scan_interval_sec: 5
- tp_pos_retry_max: 3
- tp_pos_retry_backoff_sec: 1.0

These values persist in control_config.yaml.

## 3) Standard Operation

1. Open TP tab.
2. Confirm Live mode is active.
3. Set target/slippage/interval/retry.
4. Click Apply config.
5. Click Start engine.
6. Monitor table columns:
   - Quote Age (s)
   - PnL %
   - Will Trigger
   - Last Action
   - Last Error

## 4) Common Failures and Actions

### Case A: Last Error = STALE_QUOTE

- Meaning: quote is too old.
- Action:
  - Verify CLOB/books endpoint availability.
  - Verify network path from bot host.
  - Keep scanner running only after quote freshness is restored.

### Case B: Last Error = QUOTE_MISSING

- Meaning: no usable bid/mark quote for token.
- Action:
  - Verify token exists in books response.
  - Check market status and liquidity.

### Case C: Last Action = FAILED

- Meaning: close failed after retries.
- Action:
  - Review TP log lines in TP tab.
  - Confirm slippage cap is not too strict.
  - Increase retry/backoff if needed.
  - Re-run with conservative position size.

## 5) Fast Rollback to Dry-Run

If live close behavior must be stopped immediately:

1. Click Stop engine.
2. Set DRY_RUN=true in runtime environment.
3. Restart runtime process.
4. Start TP engine again only after DRY_RUN is confirmed.

Expected behavior in dry-run:

- Trigger logic still runs.
- UI updates still happen.
- No live close order is sent.

## 6) Suggested Metrics to Monitor

- tp_scan_cycle_ms
- tp_trigger_count
- tp_close_success_count
- tp_close_failure_count
- tp_skip_reason_count

These metrics should be collected from TP scanner logs/events and dashboarded for operations.

## 7) Headless WCOPY Deploy + Telegram Monitoring

For 24/7 headless operation on EC2:

1. Build image with `Dockerfile.wcopy`.
2. Copy image archive and run `scripts/deploy_wcopy.sh`.
3. Ensure container is started with `--restart unless-stopped`.
4. Verify:
   - `docker ps --filter name=wcopy`
   - `docker logs --tail 200 wcopy`
   - Telegram receives signal/trade/error events and periodic summary.

Required env vars on server `.env`:

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `TELEGRAM_SUMMARY_INTERVAL_SEC` (default `3600`)

## 8) Wallet Copy-Trade Operations

When `wallet_copy.enabled=true`, the copy runtime runs in parallel and uses the same
TP/unresolved-close principles as BTC auto.

Operator checklist:

1. Keep `wallet_copy.dry_run=true` during paper phase.
2. Confirm Dune bootstrap completed (wallet profiles seeded) before enabling live copy.
3. Monitor tracked wallet count and unresolved queue count.
4. If resolver stalls, disable quickly with `wallet_copy.enabled=false`.
5. For rollback, keep DynamoDB `copy-trade-*` tables for forensic analysis.

Recommended canary:

- Day 1: `track_top_n=1..3`
- Day 2-3: `track_top_n=5`
- Day 4+: increase gradually if unresolved queue remains stable.

## 9) GitHub Actions Secrets (WCOPY Deploy)

Required repository secrets:

- `EC2_HOST` (Elastic IP / DNS)
- `EC2_SSH_KEY` (private key used by runner)
- `EC2_USER` (optional, default `ec2-user`)

Rotation procedure:

1. Create new EC2 keypair and update `~/.ssh/authorized_keys`.
2. Update `EC2_SSH_KEY` in GitHub Secrets.
3. If host changed, update `EC2_HOST`.
4. Trigger one deploy and verify `docker ps --filter name=wcopy`.

## 10) Rollback Runbook (Headless WCOPY)

Rollback to previous known-good image tag:

1. SSH into EC2 host.
2. Stop/remove current container.
3. Run previous tag:
   - `WCOPY_IMAGE_TAG=wcopy:<previous_sha> ~/wcopy/deploy_wcopy.sh ~/wcopy/wcopy.tar.gz`
4. Verify:
   - `docker ps --filter name=wcopy`
   - `docker logs --tail 200 wcopy`
   - Telegram receives signal/summary again.

## 11) Phase-7 One-Time EC2 Setup Baseline

Production baseline checklist:

1. EC2 is `t4g.nano` (Amazon Linux 2023, ARM64).
2. Docker installed and enabled at boot:
   - `sudo systemctl is-enabled docker` must return `enabled`.
3. Runtime folder and env:
   - `~/wcopy/.env` exists
   - permission is `600`
4. Container restart policy:
   - `docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' wcopy`
   - expected: `unless-stopped`
5. GitHub Actions deploy path:
   - workflow `Deploy WCOPY` must pass `Prepare SSH`, `Upload artifact and deploy script`, and `Remote deploy and verify`.

Security group note:

- GitHub-hosted runners use dynamic public IP pools, so strict static allowlist is not stable.
- Current production SG keeps SSH key-only auth and allows GitHub-hosted runner reachability.
- If you need strict source-IP control, move to self-hosted runner with fixed egress IP.

Minimal monitoring (must-have):

1. Runtime liveness:
   - `docker ps --filter name=wcopy --format '{{.Names}} {{.Status}}'`
2. Startup/error logs:
   - `docker logs --tail 200 wcopy`
3. Telegram heartbeat:
   - check periodic summary message every `TELEGRAM_SUMMARY_INTERVAL_SEC` (default 3600).
4. Quick incident check:
   - if no Telegram summary beyond one interval, SSH and inspect `docker ps` + `docker logs`.

## 12) WCOPY Proportional Sizing Acceptance Check

One-shot verification after deploy (or after sizing logic changes):

1. Copy and run acceptance script in container:
   - `docker cp /path/to/wcopy_phase7_acceptance.py wcopy:/app/wcopy_phase7_acceptance.py`
   - `docker exec wcopy python /app/wcopy_phase7_acceptance.py`
2. Expected output:
   - `synthetic_signal_proportional_stake` = PASS
   - `synthetic_signal_insufficient_balance_skip` = PASS
   - `telegram_signal_trade_error_flow` = PASS
   - final line `PHASE7_ACCEPTANCE_OK`
3. Balance sanity smoke:
   - `docker cp /path/to/smoke_balance_fetcher.py wcopy:/app/smoke_balance_fetcher.py`
   - `docker exec wcopy python /app/smoke_balance_fetcher.py`
4. Expected smoke result:
   - source whale balance > 0
   - zero address = 0.0
   - funder address parseable as float

## 13) WCOPY Telegram Remote Commands

When `wallet_copy.enabled=true` and env has valid Telegram credentials:

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

The runtime starts a long-poll command listener. Only `TELEGRAM_CHAT_ID` is authorized.

Supported commands:

1. `/pause` — stop opening new copy orders.
2. `/resume` — resume scanning and entry.
3. `/mode balanced|aggressive` — switch runtime gates preset.
4. `/status` — show runtime snapshot (mode, paused, tracked, open, unresolved, uptime).
5. `/kill` — emergency close all open wallet positions, then pause.
6. `/restart` — restart process (Docker policy brings container back).
7. `/help` — print command list.

Destructive command safety:

- `/kill` and `/restart` require confirmation:
  - send `/kill` or `/restart`
  - then send `/kill confirm` or `/restart confirm` within 30s.

## 14) Listener Crash Loop Rollback Runbook

Use this runbook when logs show repeated `wallet_copy_command_listener_crashed` and command replies stop.

1. Confirm runtime health first:
   - `docker ps --filter name=wcopy --format '{{.Names}} {{.Status}}'`
   - `docker logs --tail 300 wcopy`
2. If trade/monitor loops are still running, contain impact:
   - treat Telegram remote control as degraded
   - use SSH + container logs as primary control channel
3. If crash loop persists beyond 10 minutes, rollback to known-good image:
   - `docker stop wcopy && docker rm wcopy`
   - `WCOPY_IMAGE_TAG=wcopy:<previous_sha> ~/wcopy/deploy_wcopy.sh ~/wcopy/wcopy.tar.gz`
4. Verify after rollback:
   - `docker ps --filter name=wcopy`
   - `docker logs --tail 200 wcopy` contains `wallet_copy_command_listener_started`
   - Telegram `/help` receives reply
5. Keep the failed image tag and crash logs for postmortem before next deploy.

## 15) Known Limitations (Telegram Control)

1. Confirm state is in-memory only:
   - pending `/kill` or `/restart` confirmation is lost after process restart.
2. Single-admin chat only:
   - only `TELEGRAM_CHAT_ID` is authorized; other chats are ignored.
3. Long-poll transport only:
   - current implementation uses `getUpdates` long-polling, not webhook mode.
