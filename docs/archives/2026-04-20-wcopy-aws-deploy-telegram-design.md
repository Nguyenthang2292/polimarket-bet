# WCOPY AWS Deploy + Telegram Monitoring — Design

**Date:** 2026-04-20  
**Status:** Design validated, implementation in progress  
**Implementation tracker:** `docs/2026-04-20-wcopy-aws-deploy-telegram-implementation-todo.md`

---

## Understanding Summary

- **Cái gì:** Chạy toàn bộ WCOPY runtime (scanner + monitor + signal + execution) headless 24/7 trên AWS EC2, không cần GUI
- **Tại sao:** Để bot hoạt động liên tục mà không cần giữ máy local bật; theo dõi qua Telegram thay vì GUI
- **Cho ai:** Operator (người dùng duy nhất) theo dõi qua Telegram
- **Constraints:** EC2 t4g.nano (ARM, 0.5 GB RAM, ~$3.4/tháng); Docker container; GitHub Actions CI/CD
- **Non-goals:** Không dùng ECS/Lambda/K8s; không có dashboard web; không có lệnh điều khiển từ Telegram; không dùng AWS Secrets Manager

---

## Assumptions

1. Secrets (Polymarket keys, Dune API key, AWS credentials) được đưa lên EC2 qua `.env` file với `chmod 600`
2. DynamoDB tables đã tồn tại trên AWS (không cần provision mới)
3. EC2 có Elastic IP để GitHub Actions SSH vào deploy
4. GitHub repo là nơi lưu code; CI/CD dùng GitHub Actions
5. Tóm tắt định kỳ gửi mỗi **1 giờ** (configurable qua env var `TELEGRAM_SUMMARY_INTERVAL_SEC`)
6. Telegram chỉ nhận log — không có lệnh điều khiển ngược lại
7. Python code chạy trên ARM (t4g) — tất cả dependencies phải tương thích (boto3, httpx, etc. đều OK)

---

## Decision Log

| # | Quyết định | Alternatives | Lý do chọn |
|---|-----------|--------------|------------|
| 1 | EC2 t4g.nano | ECS Fargate (~$9/tháng), EC2 t3.micro (~$7.5/tháng) | Rẻ nhất (~$3.4/tháng); WCOPY là Python process nhẹ |
| 2 | Full WCOPY headless | Chỉ scanner+monitor trên EC2; shadow mode | User muốn bot tự vào lệnh không cần người |
| 3 | Telegram: cả event + periodic | Event-only; periodic-only | Cần cả alert ngay (signal/error) lẫn tóm tắt sức khỏe hệ thống |
| 4 | GitHub Actions CI/CD | Script thủ công (SSH); deploy.sh local | Fully automated; push code là đủ |
| 5 | Docker `--restart=unless-stopped` | systemd; supervisor | Tái sử dụng Dockerfile có sẵn; restart tự động khi crash và khi reboot |
| 6 | Hook vào `_publish_runtime_log()` | Custom logging.Handler; sidecar log scraper | Tận dụng infrastructure có sẵn; không rủi ro spam; không đụng logging pipeline |

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────┐
│                  EC2 t4g.nano                        │
│                                                      │
│  ┌─────────────────────────────────────────────┐    │
│  │         Docker Container: wcopy              │    │
│  │                                              │    │
│  │  headless.py (entrypoint)                    │    │
│  │       │                                      │    │
│  │       ▼                                      │    │
│  │  WalletCopyRuntime                           │    │
│  │  ├── DuneWalletScanner                       │    │
│  │  ├── WalletActivityMonitor                   │    │
│  │  ├── CopySignalGenerator                     │    │
│  │  ├── CopyTradeDecisionEngine                 │    │
│  │  └── _publish_runtime_log() ──► TelegramNotifier │
│  │                                      │       │    │
│  │  SummaryThread (1h) ────────────────►│       │    │
│  └──────────────────────────────────────┼───────┘    │
│                                         │            │
└─────────────────────────────────────────┼────────────┘
                                          ▼
                                   Telegram Bot
                                   (Chat/Group)

  GitHub Actions ──► build image ──► SSH deploy ──► EC2
  AWS DynamoDB ◄──────────────────── WalletCopyRuntime
  Polymarket API ◄─────────────────── CopyTradeDecisionEngine
  Dune API ◄───────────────────────── DuneWalletScanner
```

---

## File mới cần tạo

| File | Mục đích |
|------|---------|
| `src/notifications/telegram.py` | `TelegramNotifier` class — gửi messages |
| `src/notifications/__init__.py` | Package init |
| `src/btc_auto/wallet_copy/headless.py` | Entrypoint thay GUI — load config, khởi động runtime |
| `Dockerfile.wcopy` | Image riêng cho WCOPY headless, ARM-compatible |
| `.github/workflows/deploy-wcopy.yml` | GitHub Actions pipeline |
| `scripts/deploy_wcopy.sh` | Deploy script chạy trên EC2 |

---

## Component Design

### 1. `src/notifications/telegram.py` — TelegramNotifier

```python
class TelegramNotifier:
    """
    Gửi messages về Telegram Bot API.
    Thread-safe. Có retry tối đa 3 lần với backoff.
    """

    def __init__(self, bot_token: str, chat_id: str) -> None: ...

    def send(self, text: str, *, level: str = "info") -> None:
        """Gửi message ngay. Blocks tối đa 5 giây."""

    def send_async(self, text: str, *, level: str = "info") -> None:
        """Non-blocking — đẩy vào internal queue, worker thread gửi."""
```

**Level → emoji mapping:**
| level | prefix |
|-------|--------|
| info  | `ℹ️` |
| warning | `⚠️` |
| error | `🚨` |
| signal | `📡` |
| trade | `💰` |

**Message format (event-driven):**
```
📡 [SIGNAL] 2026-04-20 14:32:01 UTC
Wallet: 0xabc...def
Market: Will BTC exceed $100k?
Side: YES $45 | Score: 82.1
```

```
💰 [TRADE] Order opened
Market: 0x1234...5678
Side: YES | Stake: $28.50
Order: 0xorder...id
```

```
🚨 [ERROR] wallet_copy_monitor
Exception: ConnectionTimeout
Wallet: 0xabc...def
```

**Periodic summary format (mỗi 1 giờ):**
```
📊 WCOPY Summary — 2026-04-20 14:00 UTC

Tracked wallets: 12
Signals (1h): 3
Trades (1h): 1 | PnL: +$4.20
Open positions: 2
Errors (1h): 0

Uptime: 6h32m ✅
```

---

### 2. `src/btc_auto/wallet_copy/headless.py` — Entrypoint

```python
"""
Headless entrypoint cho WCOPY trên EC2.
Không dùng GUI. Load config từ env + control_config.yaml.
Gắn TelegramNotifier vào runtime._publish_runtime_log().
Giữ process alive cho đến khi nhận SIGTERM/SIGINT.
"""

async def main() -> None:
    # 1. Load .env
    # 2. Load WalletCopyConfig từ control_config.yaml
    # 3. Khởi tạo WalletCopyRepository (DynamoDB)
    # 4. Khởi tạo TelegramNotifier (từ TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID)
    # 5. Khởi tạo WalletCopyRuntime với telegram_notifier
    # 6. Start runtime
    # 7. Start SummaryThread
    # 8. Await SIGTERM
    # 9. Graceful shutdown
```

**Env vars cần thêm vào `.env`:**
```
TELEGRAM_BOT_TOKEN=<from BotFather>
TELEGRAM_CHAT_ID=<group/channel chat id>
TELEGRAM_SUMMARY_INTERVAL_SEC=3600
```

---

### 3. Tích hợp vào `WalletCopyRuntime._publish_runtime_log()`

Thay vì chỉ ghi vào GUI log panel, method này sẽ đồng thời gọi `TelegramNotifier.send_async()` cho các events quan trọng:

| Event | Gửi Telegram? | Level |
|-------|--------------|-------|
| Signal detected | ✅ | signal |
| Order opened | ✅ | trade |
| Order failed | ✅ | error |
| Scanner completed | ❌ (chỉ vào summary) | — |
| Wallet disqualified | ❌ | — |
| Runtime error | ✅ | error |
| Periodic summary | ✅ | info |

Filter logic: chỉ gửi Telegram khi `level in ("signal", "trade", "error")` hoặc khi là summary.

---

### 4. `Dockerfile.wcopy`

```dockerfile
FROM python:3.12-slim

WORKDIR /app

# Cài dependencies
COPY pyproject.toml uv.lock ./
RUN pip install uv && uv sync --no-dev

# Copy source
COPY src/ ./src/
COPY control_config.yaml ./

# Entrypoint headless
CMD ["python", "-m", "src.btc_auto.wallet_copy.headless"]
```

**Build cho ARM (t4g.nano):**
```bash
docker buildx build --platform linux/arm64 -t wcopy:latest -f Dockerfile.wcopy .
```

---

### 5. GitHub Actions — `.github/workflows/deploy-wcopy.yml`

**Flow:**
```
push to main (path: src/btc_auto/wallet_copy/**)
    │
    ▼
[build] docker buildx build --platform linux/arm64
    │
    ▼
[push] docker save → gzip → scp lên EC2
    │
    ▼
[deploy] SSH vào EC2 → scripts/deploy_wcopy.sh
    │
    ▼
[verify] docker ps → kiểm tra container running
```

**Secrets cần thêm vào GitHub:**
```
EC2_HOST          # Elastic IP của EC2
EC2_SSH_KEY       # Private key để SSH
```

---

### 6. `scripts/deploy_wcopy.sh` — chạy trên EC2

```bash
#!/bin/bash
set -e

docker load -i /tmp/wcopy.tar.gz
docker stop wcopy 2>/dev/null || true
docker rm wcopy 2>/dev/null || true
docker run -d \
  --name wcopy \
  --restart unless-stopped \
  --env-file /home/ec2-user/wcopy/.env \
  wcopy:latest
docker image prune -f
```

---

## EC2 Setup (one-time)

1. Launch EC2 t4g.nano — Amazon Linux 2023 ARM
2. Install Docker: `sudo yum install docker -y && sudo systemctl enable docker`
3. Upload `.env` file: `scp .env ec2-user@<IP>:~/wcopy/.env && chmod 600 ~/wcopy/.env`
4. Add EC2 SSH key vào GitHub Secrets

---

## Risks & Mitigations

| Risk | Mitigation |
|------|-----------|
| OOM (0.5 GB RAM) | Monitor với `docker stats`; nếu OOM thì upgrade lên t4g.micro ($6.7/tháng) |
| `.env` plaintext trên EC2 | `chmod 600`; restrict SSH access; không commit lên git |
| Telegram API rate limit (30 msg/min) | `send_async()` có queue + throttle; chỉ gửi events quan trọng |
| EC2 down → WCOPY ngừng | Single point of failure được chấp nhận; Telegram sẽ ngừng nhận log là dấu hiệu cảnh báo |
| ARM compatibility | Test build locally với `docker buildx` trước khi push |
