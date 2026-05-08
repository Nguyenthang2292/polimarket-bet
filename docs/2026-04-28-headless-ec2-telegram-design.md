# Headless Live Trading — EC2 Deploy + Telegram Notifications

**Date:** 2026-04-28  
**Status:** Revised and ready for implementation

---

## Understanding Summary

- **What:** Deploy `src/live_trading/headless.py` to a dedicated ARM64 EC2 (`t4g.micro`) and add Telegram notifications for startup failures, trading events, runtime errors, and periodic summaries.
- **Why:** The current live trading loop runs locally. It needs 24/7 uptime plus operator visibility without relying on the local machine.
- **Operator model:** Single operator, same shared Telegram bot/chat already used by wcopy and multi-agents.
- **Constraints:**
  - Dedicated EC2 instance: `t4g.micro`, Amazon Linux 2023, ARM64.
  - Reuse existing `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
  - `.env` is copied manually to the server on first setup. No automatic secret provisioning in this phase.
  - Deploy via GitHub Actions on push to `main` plus manual `workflow_dispatch`.
- **Non-goals:**
  - No changes to wcopy or multi-agents deployment.
  - No Telegram command listener. This is push-only.
  - No ECS, Fargate, or Kubernetes.
  - No refactor of `runtime.py` unless a very small backward-compatible payload addition becomes necessary. The design below avoids requiring it.

---

## Why The Previous Version Was Not Yet Implementable

The earlier draft had five concrete mismatches with the current codebase:

1. `requirements-headless.txt` used `google-generativeai`, but the live enrichment code imports `google.genai` and requires `google-genai`.
2. The workflow watched too few paths, so many real runtime-affecting changes would not redeploy.
3. Startup validation errors were claimed to be Telegram-alerted before the notifier existed.
4. The document assumed a raw `⚡ [LIVE-BOT] ...` message format that conflicts with the current `TelegramNotifier` prefixing behavior.
5. The proposed structlog-only capture path would miss stdlib warnings such as `telegram_send_failed`, and would duplicate some runtime failures already published on the event bus.

This revision resolves all five and is the version to implement.

---

## Assumptions

1. GitHub secret `EC2_SSH_KEY` can be reused; only `EC2_HEADLESS_HOST` and `EC2_HEADLESS_USER` are new.
2. The new EC2 has a stable Elastic IP.
3. DynamoDB tables already exist and remain shared with the current environment.
4. Telegram bot credentials already exist and are valid for shared-chat use.
5. `TELEGRAM_SUMMARY_INTERVAL_SEC` defaults to **900** seconds.
6. A text marker such as `[LIVE-BOT]` inside the message body is sufficient to distinguish messages in the shared Telegram chat.

---

## Final Design Decisions

| # | Decision | Alternatives | Why this version is chosen |
|---|----------|--------------|----------------------------|
| 1 | `t4g.micro` | `t4g.nano`, `t3.micro` | Safer memory headroom for Grok + Gemini + HTTP clients |
| 2 | `AppEventBus` for trade/status events + root `logging.Handler` for runtime warnings/errors | Bus-only, structlog-processor-only | Matches the current codebase more reliably |
| 3 | Call `configure_logging()` in headless instead of `logging.basicConfig()` | Keep current basicConfig | Needed so structlog and stdlib records both flow through root logging |
| 4 | Bootstrap notifier before `asyncio.run(main())` and catch startup failures in `main_sync()` | Catch only inside `main()` | Ensures `_validate_env()` and other startup crashes can still alert Telegram |
| 5 | Reuse shared Telegram bot/chat; put `[LIVE-BOT]` in the body, not as a custom notifier prefix | New bot, or modify `TelegramNotifier` formatting | No notifier refactor required |
| 6 | Minimal ARM64 image with explicit direct deps including `google-genai` and `eth-account` | Full repo install, or rely on transitive deps | Faster, smaller, and deterministic |
| 7 | Workflow watches `src/**` plus deploy artifacts | Narrow path allowlist | Prevents silent drift between `main` and EC2 runtime |
| 8 | Deploy script validates new container and rolls back to the previous image if startup fails | Replace in place with no rollback | Safer for a 24/7 live bot |

---

## Architecture Overview

```text
EC2 t4g.micro (linux/arm64)
|
+-- Docker container: headless
    |
    +-- src.live_trading.headless
        |
        +-- bootstrap phase
        |   +-- _bootstrap_load_env()
        |   +-- configure_logging()
        |   +-- build TelegramNotifier early
        |   +-- try/except around asyncio.run(main(...))
        |
        +-- main runtime phase
            |
            +-- AppEventBus
            |   +-- LIVE_SIGNAL_EVENT -> TelegramBridge.safe_on_signal()
            |   +-- LIVE_STATUS       -> TelegramBridge.safe_on_status()
            |
            +-- TelegramBridge [new: src/live_trading/telegram_bridge.py]
            |   +-- subscribes to bus
            |   +-- installs TelegramLogHandler on root logger
            |   +-- deduplicates bus-vs-log alerts
            |   +-- sends periodic summaries
            |
            +-- LiveTradingRuntime (existing)
            |
            +-- TelegramNotifier (existing)
                +-- async queue
                +-- retry
                +-- throttle
```

---

## Logging And Alert Capture Strategy

### 1. Bus events remain the source of truth for trade lifecycle

Use existing `LIVE_SIGNAL_EVENT` and `LIVE_STATUS` payloads published by `LiveTradingRuntime`.

- `LIVE_SIGNAL_EVENT` handles:
  - successful executed/filled/accepted trades
  - skip/block decisions when needed for counters only
  - runtime failures already emitted as `phase=ERROR`
- `LIVE_STATUS` handles:
  - `RUNNING / IDLE / SCANNING / ERROR / STOPPED`
  - lock state visibility via `grok_status=LOCKED`, `gemini_status=LOCKED`

### 2. Root logging handler captures non-bus runtime failures

Do **not** use a structlog processor injected ad hoc into headless.

Instead:

- replace `logging.basicConfig()` in headless with `src.observability.logging_setup.configure_logging()`
- attach a custom root `logging.Handler` after logging is configured
- that handler forwards only WARNING and ERROR records that are operationally relevant

This matters because:

- the project currently emits a mix of structlog and stdlib logging
- `TelegramNotifier` itself uses stdlib logging
- with `configure_logging()`, structlog is routed through stdlib/root, so one handler can observe both

### 3. Deduplication rules

The log handler must ignore events already represented on the bus:

- ignore `live.enrichment_failed`
- ignore `live.execution_failed`
- ignore `telegram_send_failed` to avoid recursion/noise

It should still forward:

- `live.runtime_cycle_failed`
- `live.fetch_failed`
- `live.dynamo_reader_failed`
- `headless.dynamo_reader_unavailable`
- `headless.open_orders_fetcher_unavailable`
- `live.iching_filter_failed`
- any other unexpected WARNING/ERROR record not on the ignore list

Use a short in-memory dedupe window, for example 60 seconds, keyed by:

- logger name
- event/message text
- market id if present
- error text if present

---

## Error Coverage

This is the implementable coverage model.

### A. Startup failures

Handled in `main_sync()` wrapper, before the async runtime is entered.

Examples:

- missing env keys
- missing Gemini key string
- import/init failure before `runtime.start()`

Behavior:

- if Telegram credentials exist, send one startup alert
- flush and close notifier
- re-raise so the container exits non-zero

### B. Runtime failures already on the event bus

These are emitted as `LIVE_SIGNAL_EVENT` with `phase=ERROR`.

Examples:

- enrichment failed
- quote resolution failed
- order execution failed

Behavior:

- send exactly one Telegram alert per event bus payload
- do not re-alert the corresponding log record

### C. Runtime failures only present in logs

Examples:

- `live.runtime_cycle_failed`
- `live.fetch_failed`
- `live.dynamo_reader_failed`
- `headless.dynamo_reader_unavailable`
- `headless.open_orders_fetcher_unavailable`
- `live.iching_filter_failed`

Behavior:

- send via `TelegramLogHandler`
- dedupe within a short TTL

### D. Notifier self-failure

Example:

- `telegram_send_failed`

Behavior:

- log locally only
- never resend to Telegram

This is the only sane behavior because attempting to alert Telegram about Telegram failure creates recursion.

---

## Telegram Message Format

`TelegramNotifier` already prepends level prefixes such as `💰 [TRADE]` and `🚨 [ERROR]`.

Therefore the message body should **not** try to replace that contract.  
Use `[LIVE-BOT]` as an inline marker inside the text body.

### Trade success

Triggered when:

- `payload["success"] is True`
- `payload["phase"] in {"EXECUTED", "FILLED", "ACCEPTED"}`

Format:

```text
[LIVE-BOT] EXECUTED
Market: <market_id>
Side: YES
Stake: $12.50
Confidence: 0.78
Agreement: 0.64
Order: <order_id>
Status: LIVE
Summary: order is LIVE on book
```

Notes:

- do not include `edge` because current payload does not expose it
- do not send `SKIP`
- `BLOCKED` may be counted in summary but should not page the operator

### Runtime error

Format:

```text
[LIVE-BOT] Runtime error
Event: live.fetch_failed
Market: <optional market_id>
Error: <error text>
```

### Startup failure

Format:

```text
[LIVE-BOT] Startup failed
Stage: bootstrap
Error: Missing required env keys: ...
```

### Status alert

Send only on materially bad states:

- `engine_state=ERROR`
- `engine_state=STOPPED` when not part of an expected deploy shutdown

Format:

```text
[LIVE-BOT] Engine status alert
Engine: ERROR
Scan: ERROR
Grok: IDLE
Gemini: IDLE
```

---

## Periodic Summary

The summary must use fields that can be computed from current signals/logs without changing `runtime.py`.

### Summary interval

- env var: `TELEGRAM_SUMMARY_INTERVAL_SEC`
- default: `900`

### Rolling counters per interval

- cycles started
- trades executed
- total stake executed
- bus errors
- log-only runtime errors
- lock occurrences
- last known balance
- last known open positions
- uptime

### Summary format

```text
[LIVE-BOT] Summary - 2026-04-28 10:15 UTC

Cycles started: 12
Trades executed: 2
Total stake: $25.00
Bus errors: 1
Runtime log errors: 0
Lock events: 3
Balance: $842.30 USDC
Open positions: 3
Uptime: 2h 15m
```

Reset the interval counters after each send.

---

## `TelegramBridge` Design

### File

`src/live_trading/telegram_bridge.py`

### Responsibilities

1. Subscribe to bus events.
2. Install/remove root logging handler.
3. Maintain interval counters.
4. Format Telegram messages using current payload shape.
5. Prevent callback exceptions from escaping into `AppEventBus.drain()`.

### Suggested interface

```python
class TelegramBridge:
    def __init__(
        self,
        notifier: TelegramNotifier,
        *,
        summary_interval_sec: float = 900.0,
        dynamo_reader: Any | None = None,
    ) -> None: ...

    def attach(self, bus: AppEventBus) -> None: ...
    def install_log_handler(self) -> None: ...
    def uninstall_log_handler(self) -> None: ...
    async def run_summary_loop(self, stop_event: asyncio.Event) -> None: ...

    # safe wrappers subscribed to the bus
    def safe_on_signal(self, payload: dict[str, Any] | None) -> None: ...
    def safe_on_status(self, payload: dict[str, Any] | None) -> None: ...
```

### Important implementation notes

- Subscribe `safe_on_signal` and `safe_on_status`, not raw handlers.
- Each safe wrapper must `try/except Exception` and log locally.
- The log handler must be a standard `logging.Handler`, not a structlog processor.
- The bridge should keep a small `dict[str, float]` or LRU cache for dedupe timestamps.
- `run_summary_loop()` should tolerate transient failures when reading balance/positions.

---

## `headless.py` Wiring

### Required headless changes

1. Replace `logging.basicConfig()` with `configure_logging()`.
2. Hoist notifier creation into `main_sync()` so startup failures are alertable.
3. Pass notifier into `main()`.
4. Install/uninstall bridge log handler cleanly.

### Revised wiring shape

```python
def main_sync() -> None:
    _bootstrap_load_env()
    configure_logging()
    notifier = build_telegram_notifier()
    try:
        asyncio.run(main(notifier=notifier))
    except Exception as exc:
        if notifier is not None and notifier.enabled:
            notifier.send_async(
                "[LIVE-BOT] Startup failed\n"
                f"Stage: bootstrap\n"
                f"Error: {type(exc).__name__}: {exc}",
                level="error",
            )
            notifier.flush(timeout_sec=3.0)
            notifier.close()
        raise


async def main(notifier: TelegramNotifier | None = None) -> None:
    _validate_env()

    bus = AppEventBus()
    bridge = None
    if notifier is not None and notifier.enabled:
        bridge = TelegramBridge(
            notifier,
            summary_interval_sec=float(os.getenv("TELEGRAM_SUMMARY_INTERVAL_SEC", "900")),
            dynamo_reader=dynamo_reader,
        )
        bridge.attach(bus)
        bridge.install_log_handler()
        summary_task = asyncio.create_task(bridge.run_summary_loop(stop_event))
```

### Shutdown behavior

On shutdown:

1. stop runtime
2. stop summary task
3. uninstall log handler
4. flush and close notifier

---

## ARM64 Container Image

### `Dockerfile.headless`

```dockerfile
FROM python:3.12-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

RUN pip install --no-cache-dir uv==0.4.29

COPY requirements-headless.txt ./
RUN uv pip install --system --no-cache -r requirements-headless.txt

COPY src/ ./src/
COPY control_config.yaml ./control_config.yaml

CMD ["python", "-m", "src.live_trading.headless"]
```

### `requirements-headless.txt`

```text
# Minimal direct dependencies for headless live trading on linux/arm64
# Explicitly avoid GUI / ML / PDF stacks.
httpx>=0.27
boto3>=1.34
pydantic>=2.7
pydantic-settings>=2.3
python-dotenv>=1.0
PyYAML>=6.0
py-clob-client>=0.25.0
eth-account>=0.13
structlog>=24.1
google-genai>=0.7.0
tenacity>=8.3
```

Rationale:

- `google-genai` is required by `GeminiTextClient`
- `eth-account` is imported directly by `DynamoReader` and `OpenOrdersFetcher`
- do not rely on either as an accidental transitive dependency

---

## GitHub Actions Workflow

### File

`.github/workflows/deploy-headless.yml`

### Trigger policy

Watch all runtime-affecting source changes rather than a narrow subset.

```yaml
name: Deploy Headless Live Trading

on:
  workflow_dispatch:
  push:
    branches:
      - main
    paths:
      - "src/**"
      - "Dockerfile.headless"
      - "requirements-headless.txt"
      - "src/live_trading/docs/runbook/scripts/deploy_headless.sh"
      - "control_config.yaml"
      - "pyproject.toml"
      - "uv.lock"
      - ".github/workflows/deploy-headless.yml"
```

### Job shape

Keep the existing build-upload-ssh pattern, but keep rollback support in the server script.

```yaml
jobs:
  deploy:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    env:
      EC2_HOST: ${{ secrets.EC2_HEADLESS_HOST }}
      EC2_USER: ${{ secrets.EC2_HEADLESS_USER }}

    steps:
      - uses: actions/checkout@v4
      - uses: docker/setup-qemu-action@v3
      - uses: docker/setup-buildx-action@v3

      - name: Build ARM64 image archive
        run: |
          short_sha="${GITHUB_SHA::12}"
          docker buildx build \
            --platform linux/arm64 \
            -f Dockerfile.headless \
            -t "headless:${short_sha}" \
            --output type=docker,dest=/tmp/headless.tar \
            .
          gzip -f /tmp/headless.tar

      - name: Prepare SSH
        run: |
          test -n "$EC2_HOST" || { echo "Missing EC2_HEADLESS_HOST secret" >&2; exit 1; }
          install -m 700 -d ~/.ssh
          printf '%s\n' "${{ secrets.EC2_SSH_KEY }}" > ~/.ssh/id_rsa
          chmod 600 ~/.ssh/id_rsa
          ssh-keyscan -H "$EC2_HOST" >> ~/.ssh/known_hosts

      - name: Upload and deploy
        run: |
          user="${EC2_USER:-ec2-user}"
          target="$user@$EC2_HOST"
          short_sha="${GITHUB_SHA::12}"
          ssh "$target" "mkdir -p ~/headless"
          scp /tmp/headless.tar.gz "$target:~/headless/headless.tar.gz"
          scp src/live_trading/docs/runbook/scripts/deploy_headless.sh "$target:~/headless/deploy_headless.sh"
          ssh "$target" "chmod +x ~/headless/deploy_headless.sh && \
            HEADLESS_IMAGE_TAG=headless:${short_sha} \
            ~/headless/deploy_headless.sh ~/headless/headless.tar.gz"

      - name: Verify container running
        run: |
          user="${EC2_USER:-ec2-user}"
          target="$user@$EC2_HOST"
          status="$(ssh "$target" "docker ps --filter name=headless --format '{{.Names}} {{.Status}}'")"
          echo "$status"
          echo "$status" | grep -E '^headless .*Up' >/dev/null
```

### Required GitHub secrets

| Secret | Value |
|--------|-------|
| `EC2_HEADLESS_HOST` | Elastic IP / stable hostname |
| `EC2_HEADLESS_USER` | `ec2-user` or `ubuntu` |
| `EC2_SSH_KEY` | Existing private key |

---

## Server Deploy Script

### File

`src/live_trading/docs/runbook/scripts/deploy_headless.sh`

### Requirements

- fail fast if `.env` missing
- load new image
- remember previous image if any
- start new container
- if startup fails, rollback to previous image

```bash
#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${HEADLESS_APP_DIR:-$HOME/headless}"
ARCHIVE_PATH="${1:-$APP_DIR/headless.tar.gz}"
ENV_FILE="${HEADLESS_ENV_FILE:-$APP_DIR/.env}"
CONTAINER_NAME="${HEADLESS_CONTAINER_NAME:-headless}"
IMAGE_TAG="${HEADLESS_IMAGE_TAG:-headless:latest}"
STARTUP_TIMEOUT_SEC="${HEADLESS_STARTUP_TIMEOUT_SEC:-30}"

if ! command -v docker >/dev/null 2>&1; then
  echo "[deploy] docker not found" >&2
  exit 1
fi

if [[ ! -f "$ENV_FILE" ]]; then
  echo "[deploy] env file not found: $ENV_FILE" >&2
  exit 1
fi

mkdir -p "$APP_DIR"

PREV_IMAGE_ID="$(docker inspect -f '{{.Image}}' "$CONTAINER_NAME" 2>/dev/null || true)"
docker load -i "$ARCHIVE_PATH" >/tmp/headless-docker-load.log

if docker ps -a --format '{{.Names}}' | grep -Fxq "$CONTAINER_NAME"; then
  docker stop "$CONTAINER_NAME" >/dev/null 2>&1 || true
  docker rm "$CONTAINER_NAME" >/dev/null 2>&1 || true
fi

docker run -d \
  --name "$CONTAINER_NAME" \
  --restart unless-stopped \
  --env-file "$ENV_FILE" \
  --log-opt max-size=10m \
  --log-opt max-file=3 \
  "$IMAGE_TAG"

deadline=$(( $(date +%s) + STARTUP_TIMEOUT_SEC ))
while true; do
  running="$(docker inspect -f '{{.State.Running}}' "$CONTAINER_NAME" 2>/dev/null || echo false)"
  [[ "$running" == "true" ]] && break

  if [[ $(date +%s) -ge $deadline ]]; then
    echo "[deploy] startup timeout" >&2
    docker logs --tail 200 "$CONTAINER_NAME" >&2 || true
    docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true

    if [[ -n "$PREV_IMAGE_ID" ]]; then
      echo "[deploy] rolling back to previous image" >&2
      docker run -d \
        --name "$CONTAINER_NAME" \
        --restart unless-stopped \
        --env-file "$ENV_FILE" \
        --log-opt max-size=10m \
        --log-opt max-file=3 \
        "$PREV_IMAGE_ID" >/dev/null
    fi
    exit 1
  fi

  sleep 1
done

echo "[deploy] success - $(docker inspect -f '{{.State.StartedAt}}' "$CONTAINER_NAME")"
docker image prune -f >/dev/null 2>&1 || true
```

---

## EC2 One-Time Setup

```bash
# 1. Launch EC2
#    - Instance type: t4g.micro
#    - AMI: Amazon Linux 2023 ARM64
#    - Attach Elastic IP

# 2. Install Docker
sudo yum update -y
sudo yum install -y docker
sudo systemctl enable --now docker
sudo usermod -aG docker ec2-user

# 3. Reconnect SSH session so docker group takes effect

# 4. Create app directory
mkdir -p ~/headless

# 5. Copy .env from local machine
scp .env ec2-user@<EC2_HEADLESS_HOST>:~/headless/.env

# 6. On EC2, lock down permissions
chmod 600 ~/headless/.env

# 7. Add GitHub secrets
#    EC2_HEADLESS_HOST=<Elastic IP>
#    EC2_HEADLESS_USER=ec2-user
```

---

## `.env` Additions

```dotenv
# Reuse shared Telegram bot/chat
TELEGRAM_BOT_TOKEN=<same as existing bot>
TELEGRAM_CHAT_ID=<same as existing chat>
TELEGRAM_SUMMARY_INTERVAL_SEC=900
```

No new Telegram credentials are required.

---

## Implementation Checklist

- [ ] Create `src/live_trading/telegram_bridge.py`
- [ ] Add `TelegramLogHandler` inside the bridge module or a colocated helper
- [ ] Update `src/live_trading/headless.py`
- [ ] Replace `logging.basicConfig()` with `configure_logging()`
- [ ] Hoist notifier bootstrap into `main_sync()`
- [ ] Add startup failure Telegram alert path
- [ ] Add summary task lifecycle management
- [ ] Add `requirements-headless.txt`
- [ ] Add `Dockerfile.headless`
- [ ] Add `src/live_trading/docs/runbook/scripts/deploy_headless.sh`
- [ ] Add `.github/workflows/deploy-headless.yml`
- [ ] Add GitHub secrets
- [ ] Launch EC2 and copy `.env`

---

## Verification Criteria

The implementation is considered complete only when all of the following are true:

1. `docker buildx build --platform linux/arm64 -f Dockerfile.headless .` succeeds on CI.
2. A clean boot on EC2 starts the `headless` container successfully.
3. A forced startup failure (for example removing a required env key) sends exactly one Telegram startup alert and exits non-zero.
4. A simulated `LIVE_SIGNAL_EVENT` success sends exactly one trade notification.
5. A simulated `live.fetch_failed` sends exactly one runtime error notification.
6. `live.enrichment_failed` and `live.execution_failed` do not send duplicates when both log and bus paths fire.
7. A manual workflow deploy rolls back to the previous image if the new container fails startup.
8. Periodic summary is delivered after the configured interval.

---

## Ready-To-Implement Scope

This design is now aligned with the current repository:

- dependency set matches actual imports
- message formats match the current notifier contract
- startup errors are alertable
- runtime warning/error capture matches the current logging model
- workflow scope is broad enough for real runtime changes
- deploy flow includes rollback

This is the version to implement.
