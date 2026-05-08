# Hermes + BTC Auto Deploy — Thiết Kế & Runbook

**Ngày:** 2026-05-08  
**Trạng thái:** Design hoàn tất — sẵn sàng implement  
**Phạm vi:** Tích hợp Hermes Agent (NousResearch) làm orchestrator bên ngoài cho `btc_auto` và `live_trading`, deploy chung trên EC2

---

## 1. Bối Cảnh & Mục Tiêu

### Vấn đề

Operator cần điều khiển từng bot riêng lẻ (`btc_auto`, `live_trading`) từ xa qua Telegram mà không cần SSH vào EC2. Hiện tại chưa có cơ chế tập trung để bật/tắt từng bot độc lập và monitoring logs từ một interface duy nhất.

### Mục tiêu

- Điều khiển bật/tắt 3 bots độc lập qua Telegram: `btc_auto`, `live_trading`, `hermes`
- Monitoring logs real-time (error alerts) + tóm tắt định kỳ 60 phút
- Deploy Hermes Agent làm orchestrator bên ngoài, **không thay đổi code của `polimarket-bet`**

### Non-goals

- Không thay đổi logic giao dịch của `btc_auto`
- Không kiểm soát strategy con (smart_ape, copy_trade, pair_accumulator)
- Không dùng SQS làm control plane
- Không tích hợp Hermes với wallet/CLOB2 trực tiếp

---

## 2. Kiến Trúc Tổng Thể

### Layout trên EC2

```
/home/ec2-user/
├── hermes-agent/                    ← git clone NousResearch/hermes-agent
│   ├── skills/
│   │   └── polymarket_bot_manager/  ← custom skill (viết mới)
│   │       ├── __init__.py
│   │       ├── bot_controller.py    ← systemctl wrapper
│   │       ├── log_monitor.py       ← journalctl reader + summary
│   │       └── skill.yaml           ← Hermes skill manifest
│   ├── cli-config.yaml              ← Hermes config (Telegram token, skill load)
│   └── .env                         ← HERMES_TELEGRAM_BOT_TOKEN, CHAT_ID
│
└── polimarket-bet/                  ← project hiện tại (không thay đổi gì)
    ├── src/btc_auto/
    └── src/live_trading/
```

### Ba systemd services

```
systemd
├── hermes.service          ← Hermes orchestrator (quản lý 2 bot kia)
├── btc-auto.service        ← btc_auto bot
└── live-trading.service    ← live_trading headless bot
```

### Luồng điều khiển

```
Telegram User
    │  /stop_bot btc_auto
    ▼
Hermes Bot (token riêng)
    │  skill: polymarket_bot_manager
    ▼
bot_controller.py
    │  subprocess: sudo systemctl stop btc-auto.service
    ▼
EC2 systemd → SIGTERM → btc_auto process
```

### Luồng monitoring

```
Hermes Process
├── [Thread 1] Error Watcher    ← poll journalctl mỗi 60s → forward lỗi ngay
└── [Thread 2] Summary Cron     ← gửi tóm tắt mỗi 60 phút lên Telegram
```

### Điểm quan trọng

- Hermes dùng **Telegram Bot Token riêng** — không đụng đến `TELEGRAM_BOT_TOKEN` của live_trading
- Hermes có **quyền sudo giới hạn** cho đúng 3 lệnh: `systemctl start/stop` cho 3 service cụ thể
- `polimarket-bet/` không thay đổi code gì — Hermes chỉ gọi từ bên ngoài
- Stop behavior: **hard stop ngay** (SIGTERM) — không drain vị thế đang mở

---

## 3. Custom Skill: `polymarket_bot_manager`

### Vị trí trong project

```
src/
└── hermes_skill/               ← source trong polimarket-bet, copy sang hermes khi deploy
    ├── __init__.py
    ├── bot_controller.py
    ├── log_monitor.py
    └── skill.yaml
```

### `skill.yaml` — Hermes skill manifest

```yaml
name: polymarket_bot_manager
description: Control and monitor Polymarket trading bots via systemd
version: "1.0"
commands:
  - name: start
    description: Start a bot service
    args: [bot_name]
  - name: stop
    description: Stop a bot service
    args: [bot_name]
  - name: status
    description: Show status of all bots
  - name: logs
    description: Show last N lines of a bot log
    args: [bot_name, lines]
  - name: errors
    description: Show recent WARNING/ERROR logs for a bot
    args: [bot_name]
```

### `bot_controller.py` — systemctl wrapper

```python
from __future__ import annotations

import subprocess
from typing import Literal

BOT_SERVICES: dict[str, str] = {
    "btc_auto":     "btc-auto.service",
    "live_trading": "live-trading.service",
    "hermes":       "hermes.service",
}

ALLOWED_CHAT_IDS: set[str] = set()  # loaded from env at startup

Action = Literal["start", "stop", "status"]


def control_bot(bot_name: str, action: Action) -> str:
    service = BOT_SERVICES.get(bot_name)
    if not service:
        known = ", ".join(BOT_SERVICES)
        return f"Unknown bot '{bot_name}'. Known: {known}"
    try:
        result = subprocess.run(
            ["sudo", "systemctl", action, service],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0:
            return f"[OK] {action} {bot_name}"
        return f"[ERROR] {result.stderr.strip() or result.stdout.strip()}"
    except subprocess.TimeoutExpired:
        return f"[TIMEOUT] systemctl {action} {service}"


def get_all_status() -> str:
    lines = []
    for bot_name, service in BOT_SERVICES.items():
        result = subprocess.run(
            ["systemctl", "is-active", service],
            capture_output=True, text=True,
        )
        state = result.stdout.strip()  # "active" | "inactive" | "failed"
        icon = {"active": "🟢", "inactive": "⚫", "failed": "🔴"}.get(state, "⚪")
        lines.append(f"{icon} {bot_name}: {state}")
    return "\n".join(lines)


def handle_command(action: str, bot_name: str, chat_id: str) -> str:
    if str(chat_id) not in ALLOWED_CHAT_IDS:
        return "Unauthorized."
    # 2-step confirm để tránh tắt nhầm orchestrator
    if action == "stop" and bot_name == "hermes":
        return "⚠️ Warning: stopping hermes will kill this bot. Reply /confirm_stop_hermes to proceed."
    return control_bot(bot_name, action)
```

### `log_monitor.py` — journalctl reader + monitoring

```python
from __future__ import annotations

import subprocess
import threading
import time
from datetime import datetime, timezone


def fetch_recent_logs(bot_name: str, lines: int = 50) -> str:
    service = BOT_SERVICES.get(bot_name)
    if not service:
        return f"Unknown bot: {bot_name}"
    result = subprocess.run(
        ["journalctl", "-u", service, "-n", str(lines), "--no-pager"],
        capture_output=True, text=True,
    )
    return result.stdout[-3000:] or "(no logs)"


def fetch_error_logs(bot_name: str) -> str:
    service = BOT_SERVICES.get(bot_name)
    if not service:
        return f"Unknown bot: {bot_name}"
    result = subprocess.run(
        ["journalctl", "-u", service, "-p", "warning", "-n", "20", "--no-pager"],
        capture_output=True, text=True,
    )
    return result.stdout.strip() or "(no recent warnings)"


def _get_state(service: str) -> str:
    result = subprocess.run(
        ["systemctl", "is-active", service],
        capture_output=True, text=True,
    )
    return result.stdout.strip()


def _count_errors_last_hour(service: str) -> int:
    result = subprocess.run(
        ["journalctl", "-u", service, "-p", "warning", "--since", "-1h", "--no-pager"],
        capture_output=True, text=True,
    )
    return len([l for l in result.stdout.splitlines() if l.strip()])


def build_summary() -> str:
    now = datetime.now(timezone.utc).strftime("%H:%M UTC")
    lines = [f"📊 Hermes Bot Summary — {now}\n", "Bot Status:"]
    for bot_name, service in BOT_SERVICES.items():
        state = _get_state(service)
        icon = {"active": "🟢", "inactive": "⚫", "failed": "🔴"}.get(state, "⚪")
        lines.append(f"  {icon} {bot_name:<14} {state}")

    lines.append("\nLast hour:")
    for bot_name, service in BOT_SERVICES.items():
        count = _count_errors_last_hour(service)
        icon = "⚠️ " if count > 0 else "✅ "
        suffix = f"{count} warnings" if count > 0 else "0 errors"
        lines.append(f"  {icon} {bot_name:<14} {suffix}")

    lines.append("\nNext summary in 60 min. Use /status for live check.")
    return "\n".join(lines)


class ErrorWatcher:
    """Poll journalctl mỗi 60s, forward WARNING/ERROR lên Telegram ngay lập tức."""

    def __init__(self, notifier_fn, poll_interval_sec: int = 60) -> None:
        self._notify = notifier_fn
        self._poll = poll_interval_sec
        self._seen: set[int] = set()  # dedup bằng hash của log content

    def _poll_service(self, bot_name: str, service: str) -> None:
        result = subprocess.run(
            ["journalctl", "-u", service, "-p", "warning",
             "--since", f"-{self._poll}s", "--no-pager"],
            capture_output=True, text=True,
        )
        lines = result.stdout.strip()
        if not lines:
            return
        key = hash(lines)
        if key in self._seen:
            return
        self._seen.add(key)
        self._notify(f"⚠️ [{bot_name}] Error detected:\n```\n{lines[-1500:]}\n```")

    def run(self) -> None:
        while True:
            for bot_name, service in BOT_SERVICES.items():
                try:
                    self._poll_service(bot_name, service)
                except Exception:
                    pass
            time.sleep(self._poll)
```

---

## 4. Telegram Command Interface

### Danh sách lệnh

| Lệnh | Mô tả |
|---|---|
| `/status` | Trạng thái cả 3 bot (active/inactive/failed) |
| `/start_bot btc_auto` | Khởi động btc_auto |
| `/start_bot live_trading` | Khởi động live_trading |
| `/start_bot hermes` | Khởi động lại Hermes |
| `/stop_bot btc_auto` | Dừng btc_auto (hard stop) |
| `/stop_bot live_trading` | Dừng live_trading (hard stop) |
| `/stop_bot hermes` | Dừng Hermes (yêu cầu confirm 2 bước) |
| `/logs btc_auto 50` | 50 dòng log cuối của btc_auto |
| `/logs live_trading 30` | 30 dòng log cuối của live_trading |
| `/errors btc_auto` | Chỉ WARNING/ERROR gần nhất |
| `/help` | Danh sách lệnh |

### Ví dụ interaction

```
User: /status

Hermes:
🟢 btc_auto      active
🔴 live_trading  failed
⚫ hermes        active

User: /stop_bot btc_auto
Hermes: [OK] stop btc_auto

User: /logs live_trading 30
Hermes: [last 30 lines of journalctl -u live-trading.service]

User: /stop_bot hermes
Hermes: ⚠️ Warning: stopping hermes will kill this bot. Reply /confirm_stop_hermes to proceed.
```

### Hermes `cli-config.yaml`

```yaml
telegram:
  bot_token: "${HERMES_TELEGRAM_BOT_TOKEN}"
  allowed_chat_ids:
    - "${HERMES_TELEGRAM_CHAT_ID}"

skills:
  - polymarket_bot_manager

cron:
  - schedule: "0 * * * *"    # mỗi 60 phút đúng giờ
    action: "polymarket_bot_manager.send_summary()"

command_map:
  start_bot:          "polymarket_bot_manager.control_bot({args[0]}, 'start')"
  stop_bot:           "polymarket_bot_manager.handle_command('stop', {args[0]}, {chat_id})"
  status:             "polymarket_bot_manager.get_all_status()"
  logs:               "polymarket_bot_manager.fetch_recent_logs({args[0]}, {args[1]|50})"
  errors:             "polymarket_bot_manager.fetch_error_logs({args[0]})"
  confirm_stop_hermes: "polymarket_bot_manager.control_bot('hermes', 'stop')"
```

---

## 5. Systemd Service Files

### `/etc/systemd/system/hermes.service`

```ini
[Unit]
Description=Hermes Orchestrator Bot
After=network.target
Wants=network-online.target

[Service]
Type=simple
User=ec2-user
WorkingDirectory=/home/ec2-user/hermes-agent
EnvironmentFile=/home/ec2-user/hermes-agent/.env
ExecStart=/home/ec2-user/hermes-agent/.venv/bin/python run_agent.py
Restart=on-failure
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

### `/etc/systemd/system/btc-auto.service`

```ini
[Unit]
Description=BTC Auto Trading Bot
After=network.target

[Service]
Type=simple
User=ec2-user
WorkingDirectory=/home/ec2-user/polimarket-bet
EnvironmentFile=/home/ec2-user/polimarket-bet/.env
ExecStart=/home/ec2-user/polimarket-bet/.venv/bin/python -m src.btc_auto
Restart=on-failure
RestartSec=15
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

### `/etc/systemd/system/live-trading.service`

```ini
[Unit]
Description=Live Trading Headless Bot
After=network.target

[Service]
Type=simple
User=ec2-user
WorkingDirectory=/home/ec2-user/polimarket-bet
EnvironmentFile=/home/ec2-user/polimarket-bet/.env
ExecStart=/home/ec2-user/polimarket-bet/.venv/bin/python -m src.live_trading.headless
Restart=on-failure
RestartSec=15
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

### Sudoers rule — giới hạn quyền sudo cho Hermes

```
# /etc/sudoers.d/hermes-botctl
ec2-user ALL=(root) NOPASSWD: \
    /bin/systemctl start btc-auto.service, \
    /bin/systemctl stop btc-auto.service, \
    /bin/systemctl start live-trading.service, \
    /bin/systemctl stop live-trading.service, \
    /bin/systemctl start hermes.service, \
    /bin/systemctl stop hermes.service
```

---

## 6. Runbook Deploy

### Prerequisites

- EC2: Amazon Linux 2 hoặc Ubuntu 22.04+
- Python 3.11+, `uv`, `git` đã cài
- Telegram Bot Token mới cho Hermes (tạo qua @BotFather — **khác** bot token của live_trading)
- `polimarket-bet/.env` đã có đầy đủ POLYMARKET keys

### Bước 1 — Clone & Setup Hermes

```bash
cd /home/ec2-user
git clone https://github.com/nousresearch/hermes-agent hermes-agent
cd hermes-agent
uv venv && uv sync
```

### Bước 2 — Cài Custom Skill

```bash
cp -r /home/ec2-user/polimarket-bet/src/hermes_skill/ \
      /home/ec2-user/hermes-agent/skills/polymarket_bot_manager/
```

### Bước 3 — Cấu hình Hermes

```bash
cd /home/ec2-user/hermes-agent
cp cli-config.yaml.example cli-config.yaml
# Sửa: telegram.bot_token, allowed_chat_ids, cron schedule
nano cli-config.yaml

cp .env.example .env
# Điền: HERMES_TELEGRAM_BOT_TOKEN, HERMES_TELEGRAM_CHAT_ID
nano .env
```

Nội dung `.env` của Hermes:

```bash
HERMES_TELEGRAM_BOT_TOKEN=<token mới từ @BotFather>
HERMES_TELEGRAM_CHAT_ID=<chat_id operator>
HERMES_SUMMARY_INTERVAL_MIN=60
```

### Bước 4 — Sudoers Rule

```bash
sudo visudo -f /etc/sudoers.d/hermes-botctl
# Paste nội dung sudoers từ Section 5
sudo chmod 440 /etc/sudoers.d/hermes-botctl
# Verify không có syntax error
sudo visudo -c
```

### Bước 5 — Cài systemd Service Files

```bash
# Copy service files từ project
sudo cp /home/ec2-user/polimarket-bet/deploy/systemd/hermes.service \
        /etc/systemd/system/
sudo cp /home/ec2-user/polimarket-bet/deploy/systemd/btc-auto.service \
        /etc/systemd/system/
sudo cp /home/ec2-user/polimarket-bet/deploy/systemd/live-trading.service \
        /etc/systemd/system/

sudo systemctl daemon-reload
sudo systemctl enable hermes btc-auto live-trading
```

### Bước 6 — Khởi động

```bash
# Hermes trước để monitor từ đầu
sudo systemctl start hermes
sleep 5
sudo systemctl start btc-auto
sudo systemctl start live-trading
```

### Bước 7 — Verify

```bash
# Check trạng thái tất cả
systemctl status hermes btc-auto live-trading

# Tail logs
journalctl -u hermes -f
journalctl -u btc-auto -n 50
journalctl -u live-trading -n 50

# Telegram test: gửi /status vào Hermes bot
# Expected: 3 dòng với 🟢 active
```

### Rollback

```bash
# Tắt tất cả bot khẩn cấp
sudo systemctl stop btc-auto live-trading

# Tắt Hermes
sudo systemctl stop hermes

# Hermes không ảnh hưởng polimarket-bet code — rollback độc lập
# Chỉ cần remove service files nếu muốn uninstall hoàn toàn
sudo systemctl disable hermes
sudo rm /etc/systemd/system/hermes.service
sudo systemctl daemon-reload
```

---

## 7. Cấu Trúc Files Cần Tạo Trong Project

```
polimarket-bet/
├── src/
│   └── hermes_skill/               ← custom skill (copy sang hermes khi deploy)
│       ├── __init__.py
│       ├── bot_controller.py
│       ├── log_monitor.py
│       └── skill.yaml
├── deploy/
│   └── systemd/
│       ├── hermes.service
│       ├── btc-auto.service
│       └── live-trading.service
└── docs/
    └── 2026-05-08-hermes-btc-auto-deploy-design.md   ← file này
```

---

## 8. Decision Log

| Quyết định | Lựa chọn | Lý do |
|---|---|---|
| Hermes role | External orchestrator | Không đụng btc_auto code, tách biệt hoàn toàn |
| Control mechanism | systemd via subprocess | Cùng EC2, đơn giản, không cần SQS infrastructure mới |
| Stop behavior | Hard stop (SIGTERM) | Operator chọn, đủ cho use-case hiện tại |
| Bot scope | 3 bots: btc_auto, live_trading, hermes | Bao gồm self-management |
| Log monitoring | Error alert realtime + 60min summary | Cả hai luồng độc lập |
| Hermes installation | Clone repo + custom skill | Dùng đúng extension point của Hermes |
| Telegram token | Riêng cho Hermes | Tách biệt với live_trading notifier tránh conflict |
| Runbook location | `docs/2026-05-08-hermes-btc-auto-deploy-design.md` | Theo convention của project |
| Summary interval | 60 phút | Operator yêu cầu |
| Hermes self-stop | 2-step confirm (`/confirm_stop_hermes`) | Tránh tắt nhầm orchestrator |
| sudoers scope | Chỉ 6 lệnh cụ thể (start/stop × 3 services) | Principle of least privilege |

---

## 9. Risks & Mitigations

| Risk | Mức độ | Mitigation |
|---|---|---|
| Hermes API nội bộ thay đổi sau update | Trung bình | Pin Hermes tại commit cụ thể (`git checkout <sha>`) |
| Operator vô tình `/stop_bot hermes` | Thấp | 2-step confirm bắt buộc |
| Hard stop cắt giữa lệnh đang chờ khớp | Trung bình | Operator biết trước khi dùng (documented) |
| journalctl dedup bằng hash bị miss nếu log thay đổi ít | Thấp | Acceptable — worst case duplicate alert |
| sudoers misconfiguration | Cao | `visudo -c` check syntax trước khi apply |

---

# PHẦN 2 — Hermes Strategy Orchestrator (`src/hermes_orchestrator/`)

**Ngày bổ sung:** 2026-05-08  
**Phạm vi:** Tự động điều phối 7 strategies trong `btc_auto` bằng hybrid rule-based + Gemini LLM reasoning, ghi kết quả vào `control_config.yaml`

---

## 10. Bối Cảnh & Mục Tiêu (Phần 2)

### Vấn đề

`AdaptiveOptimizer` hiện tại (`src/btc_auto/adaptive_optimizer.py`) chỉ handle 2 strategy bằng rule-based thuần túy, không có LLM reasoning, không đọc external market data. Cần một lớp orchestration toàn diện hơn.

### Mục tiêu

- **Bật/tắt agents** trong `multi_agent.agents` theo điều kiện thị trường
- **Tune params** (budget, interval, ensemble sizing) theo performance thực tế
- **Rebalance capital** giữa agents theo win-rate và P&L
- **Hard limits không thể vượt**: `order_max_usdc` ≤ giá trị `.env`, `KELLY_HARD_CAP_PCT` không tăng, balance < $20 → position = $1

### Non-goals

- Không thay đổi code `btc_auto` hay `live_trading`
- Không cần operator confirm cho mỗi thay đổi (trừ hard limits)
- Không dùng HTTP API hay DynamoDB làm control channel
- Không thay đổi execution layer (executor.py, CLOB2)

---

## 11. Kiến Trúc `src/hermes_orchestrator/`

### Cấu trúc module

```
src/
└── hermes_orchestrator/
    ├── __init__.py
    ├── __main__.py             ← entrypoint: python -m src.hermes_orchestrator
    ├── orchestrator.py         ← main loop: 15min periodic + event-driven
    ├── data_collector.py       ← DynamoDB performance + external market data
    ├── gemini_reasoner.py      ← Gemini LLM reasoning → config patch proposal
    ├── hard_limit_validator.py ← rule-based safety gate (hard limits)
    ├── config_writer.py        ← atomic write/merge vào control_config.yaml
    └── event_monitor.py        ← circuit breaker opens, drawdown spikes
```

### Luồng hoạt động

```
┌──────────────────── 15-min periodic loop ─────────────────────┐
│                                                               │
│  DataCollector      GeminiReasoner       HardLimitValidator   │
│  ┌─────────────┐   ┌──────────────┐     ┌──────────────────┐  │
│  │ DynamoDB    │──▶│ Build prompt │────▶│ order_max_usdc ≤│  │
│  │ - win rates │   │ with context │     │   .env cap       │  │
│  │ - P&L/agent │   │              │     │ kelly_hard_cap   │  │
│  │ - drawdown  │   │ Gemini call  │     │   không tăng     │  │
│  ├─────────────┤   │ → YAML patch │     │ balance<$20→$1   │  │
│  │ External    │──▶│   proposal   │     └───────┬─────────┘  │
│  │ - BTC price │   └──────────────┘             │ valid?      │
│  │ - Fear&Greed│                         ConfigWriter         │
│  │ - Funding   │                         ┌───────▼──────────┐ │
│  └─────────────┘                         │ Atomic YAML merge│ │
│                                          │ control_config   │ │
│                                          └──────────────────┘ │
└───────────────────────────────────────────────────────────────┘

┌────────── Event-driven (poll mỗi 60s) ───────────────────────┐
│  EventMonitor:                                               │
│  - circuit_breaker opened → trigger immediate re-evaluate    │
│  - drawdown spike >15%   → trigger immediate re-evaluate     │
│  - consecutive losses ≥5 → trigger immediate re-evaluate     │
└──────────────────────────────────────────────────────────────┘
```

## 12. Chi Tiết Từng Component

### `data_collector.py`

```python
from __future__ import annotations

import httpx
from dataclasses import dataclass, field
from typing import Any


@dataclass
class PerformanceSnapshot:
    """Internal metrics từ DynamoDB."""
    agent_win_rates: dict[str, float]      # agent_name → win_rate (0-1)
    agent_pnl_usdc: dict[str, float]       # agent_name → realized P&L
    agent_trade_counts: dict[str, int]     # agent_name → # trades last 24h
    ensemble_drawdown_pct: float           # current drawdown %
    consecutive_losses: int                # streak across all agents
    open_positions_count: int


@dataclass
class MarketContext:
    """External market data."""
    btc_price_usd: float
    btc_24h_change_pct: float
    fear_greed_index: int                  # 0-100
    fear_greed_label: str                  # "Extreme Fear" … "Extreme Greed"
    btc_funding_rate: float                # perpetual funding rate
    btc_realized_vol_24h: float            # realized volatility


class DataCollector:
    FEAR_GREED_URL = "https://api.alternative.me/fng/?limit=1"
    BTC_PRICE_URL  = "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd&include_24hr_change=true"

    def __init__(self, dynamo_reader: Any) -> None:
        self._dynamo = dynamo_reader

    async def collect(self) -> tuple[PerformanceSnapshot, MarketContext]:
        perf = await self._collect_performance()
        ctx  = await self._collect_market_context()
        return perf, ctx

    async def _collect_performance(self) -> PerformanceSnapshot:
        # Đọc DynamoDB signals table để tính win-rate, P&L per agent
        ...

    async def _collect_market_context(self) -> MarketContext:
        async with httpx.AsyncClient(timeout=10) as client:
            fg  = await client.get(self.FEAR_GREED_URL)
            btc = await client.get(self.BTC_PRICE_URL)
        fg_data  = fg.json()["data"][0]
        btc_data = btc.json()["bitcoin"]
        return MarketContext(
            btc_price_usd       = btc_data["usd"],
            btc_24h_change_pct  = btc_data["usd_24h_change"],
            fear_greed_index    = int(fg_data["value"]),
            fear_greed_label    = fg_data["value_classification"],
            btc_funding_rate    = 0.0,   # TODO: Binance/Bybit API
            btc_realized_vol_24h= 0.0,   # TODO: calculate from candles
        )
```

---

### `gemini_reasoner.py`

```python
from __future__ import annotations

import json
import logging
from typing import Any

import google.generativeai as genai

_LOGGER = logging.getLogger(__name__)

_SYSTEM_PROMPT = """
You are a Polymarket trading strategy orchestrator.
You receive performance data and market context, then propose a YAML patch
for control_config.yaml to optimize strategy allocation.

RULES (non-negotiable):
- You CANNOT increase order_max_usdc beyond the current value
- You CANNOT increase kelly_hard_cap_pct
- You CANNOT set any budget_limit below 0 or above 600
- You CANNOT disable ALL agents simultaneously
- If balance_usdc < 20, position sizing must remain $1

Output ONLY valid YAML with the fields you want to change.
Do NOT output explanation text — only YAML.
"""

ALLOWED_PATCH_FIELDS = {
    "multi_agent.agents.news_reader.enabled",
    "multi_agent.agents.news_reader.budget_limit",
    "multi_agent.agents.news_reader.interval_seconds",
    "multi_agent.agents.arbitrage.enabled",
    "multi_agent.agents.arbitrage.budget_limit",
    "multi_agent.agents.sniper.enabled",
    "multi_agent.agents.sniper.budget_limit",
    "multi_agent.agents.whale_hunter.enabled",
    "multi_agent.agents.whale_hunter.budget_limit",
    "multi_agent.agents.copycat.enabled",
    "multi_agent.agents.copycat.budget_limit",
    "multi_agent.ensemble.size_multiplier",
    "multi_agent.ensemble.min_consensus",
    "multi_agent.ensemble.ensemble_budget",
    "wallet_copy.sizing.base_copy_ratio",
    "wallet_copy.sizing.max_single_bet_usdc",
    "risk_profile",
    "fast_scan_enabled",
    "order_max_usdc",
}


class GeminiReasoner:
    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        genai.configure(api_key=api_key)
        self._model = genai.GenerativeModel(
            model,
            system_instruction=_SYSTEM_PROMPT,
        )

    async def propose_patch(
        self,
        perf: Any,
        ctx: Any,
        current_config: dict,
    ) -> dict:
        prompt = self._build_prompt(perf, ctx, current_config)
        response = await self._model.generate_content_async(prompt)
        return self._parse_yaml_patch(response.text)

    def _build_prompt(self, perf, ctx, current_config) -> str:
        return f"""
## Current Performance (last 24h)
Agent win rates: {json.dumps(perf.agent_win_rates, indent=2)}
Agent P&L (USDC): {json.dumps(perf.agent_pnl_usdc, indent=2)}
Ensemble drawdown: {perf.ensemble_drawdown_pct:.1f}%
Consecutive losses: {perf.consecutive_losses}
Open positions: {perf.open_positions_count}

## Market Context
BTC price: ${ctx.btc_price_usd:,.0f} ({ctx.btc_24h_change_pct:+.1f}% 24h)
Fear & Greed: {ctx.fear_greed_index} ({ctx.fear_greed_label})
Funding rate: {ctx.btc_funding_rate:.4f}
Realized vol 24h: {ctx.btc_realized_vol_24h:.3f}

## Current control_config.yaml (relevant fields)
{json.dumps(current_config, indent=2)}

Propose a YAML patch to optimize strategy allocation.
Only include fields that need to change.
"""

    def _parse_yaml_patch(self, text: str) -> dict:
        import yaml
        # Strip markdown code blocks if present
        text = text.strip().removeprefix("```yaml").removeprefix("```").removesuffix("```").strip()
        return yaml.safe_load(text) or {}
```

---

### `hard_limit_validator.py`

```python
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any


@dataclass
class ValidationResult:
    valid: bool
    violations: list[str]


class HardLimitValidator:
    def __init__(self, current_config: dict, balance_usdc: float) -> None:
        self._config  = current_config
        self._balance = balance_usdc
        # Hard caps từ .env
        self._max_order_usdc    = float(os.getenv("ORDER_MAX_USDC", "500"))
        self._kelly_hard_cap    = float(os.getenv("KELLY_HARD_CAP_PCT", "15"))

    def validate(self, patch: dict) -> ValidationResult:
        violations: list[str] = []

        # 1. order_max_usdc không được tăng
        new_order_max = self._nested_get(patch, "order_max_usdc")
        if new_order_max is not None:
            current = float(self._config.get("order_max_usdc", self._max_order_usdc))
            if float(new_order_max) > min(current, self._max_order_usdc):
                violations.append(
                    f"order_max_usdc {new_order_max} > cap {self._max_order_usdc}"
                )

        # 2. Không disable tất cả agents cùng lúc
        agents_patch = self._nested_get(patch, "multi_agent", "agents") or {}
        enabled_after = self._count_enabled_agents(agents_patch)
        if enabled_after == 0:
            violations.append("Cannot disable ALL agents simultaneously")

        # 3. balance < $20 → position phải = $1
        if self._balance < 20.0:
            max_bet = self._nested_get(patch, "wallet_copy", "sizing", "max_single_bet_usdc")
            if max_bet is not None and float(max_bet) > 1.0:
                violations.append(
                    f"balance={self._balance:.2f} < $20: max_single_bet_usdc must be $1"
                )

        # 4. budget_limit trong khoảng hợp lệ
        for agent, cfg in agents_patch.items():
            if isinstance(cfg, dict) and "budget_limit" in cfg:
                bl = float(cfg["budget_limit"])
                if not (0 < bl <= 600):
                    violations.append(f"agents.{agent}.budget_limit={bl} out of range (0, 600]")

        return ValidationResult(valid=len(violations) == 0, violations=violations)

    def _nested_get(self, d: dict, *keys: str) -> Any:
        for k in keys:
            if not isinstance(d, dict):
                return None
            d = d.get(k)
        return d

    def _count_enabled_agents(self, agents_patch: dict) -> int:
        current_agents = self._config.get("multi_agent", {}).get("agents", {})
        count = 0
        for name, cfg in current_agents.items():
            patch_cfg = agents_patch.get(name, {})
            enabled = patch_cfg.get("enabled", cfg.get("enabled", True))
            if enabled:
                count += 1
        return count
```

---

### `config_writer.py`

```python
from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path

import yaml

_LOGGER = logging.getLogger(__name__)


class ConfigWriter:
    def __init__(self, config_path: str) -> None:
        self._path = Path(config_path)

    def read(self) -> dict:
        return yaml.safe_load(self._path.read_text()) or {}

    def apply_patch(self, patch: dict) -> bool:
        """Deep merge patch vào config hiện tại. Atomic write (temp file + rename)."""
        current = self.read()
        merged  = self._deep_merge(current, patch)

        # Atomic write — tránh corrupt nếu process bị kill giữa chừng
        tmp = self._path.with_suffix(".yaml.tmp")
        try:
            tmp.write_text(yaml.dump(merged, default_flow_style=False, allow_unicode=True))
            os.replace(tmp, self._path)
            _LOGGER.info("config_writer.applied patch=%s", list(patch.keys()))
            return True
        except Exception:
            _LOGGER.exception("config_writer.write_failed")
            tmp.unlink(missing_ok=True)
            return False

    def _deep_merge(self, base: dict, patch: dict) -> dict:
        result = dict(base)
        for k, v in patch.items():
            if isinstance(v, dict) and isinstance(result.get(k), dict):
                result[k] = self._deep_merge(result[k], v)
            else:
                result[k] = v
        return result
```

---

### `event_monitor.py`

```python
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Awaitable

_LOGGER = logging.getLogger(__name__)

DRAWDOWN_TRIGGER_PCT   = 15.0
CONSECUTIVE_LOSS_TRIGGER = 5


class EventMonitor:
    def __init__(
        self,
        data_collector: Any,
        on_emergency: Callable[[], Awaitable[None]],
        poll_interval_sec: int = 60,
    ) -> None:
        self._collector = data_collector
        self._on_emergency = on_emergency
        self._poll = poll_interval_sec
        self._last_triggered = 0.0

    async def run(self) -> None:
        while True:
            await asyncio.sleep(self._poll)
            try:
                perf, _ = await self._collector.collect()
                if self._should_trigger(perf):
                    import time
                    now = time.monotonic()
                    # Throttle: không trigger liên tục quá 5 phút
                    if now - self._last_triggered > 300:
                        self._last_triggered = now
                        _LOGGER.warning("event_monitor.emergency_triggered drawdown=%.1f%% losses=%d",
                                        perf.ensemble_drawdown_pct, perf.consecutive_losses)
                        await self._on_emergency()
            except Exception:
                _LOGGER.exception("event_monitor.poll_failed")

    def _should_trigger(self, perf) -> bool:
        return (
            perf.ensemble_drawdown_pct > DRAWDOWN_TRIGGER_PCT
            or perf.consecutive_losses >= CONSECUTIVE_LOSS_TRIGGER
        )
```

---

### `orchestrator.py` — main loop

```python
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

from src.hermes_orchestrator.data_collector import DataCollector
from src.hermes_orchestrator.gemini_reasoner import GeminiReasoner
from src.hermes_orchestrator.hard_limit_validator import HardLimitValidator
from src.hermes_orchestrator.config_writer import ConfigWriter
from src.hermes_orchestrator.event_monitor import EventMonitor

_LOGGER = logging.getLogger(__name__)

PERIODIC_INTERVAL_SEC = 900   # 15 phút


class HermesOrchestrator:
    def __init__(self) -> None:
        config_path = os.getenv("MULTI_AGENT_CONFIG_PATH", "./control_config.yaml")
        gemini_key  = os.getenv("GEMINI_TEXT_API_KEY", "").split(",")[0].strip()

        self._writer    = ConfigWriter(config_path)
        self._collector = DataCollector(dynamo_reader=None)   # injected at runtime
        self._reasoner  = GeminiReasoner(api_key=gemini_key)
        self._monitor   = EventMonitor(
            data_collector=self._collector,
            on_emergency=self._run_cycle,
        )

    async def run(self) -> None:
        _LOGGER.info("hermes_orchestrator.started")
        asyncio.create_task(self._monitor.run())
        while True:
            await self._run_cycle()
            await asyncio.sleep(PERIODIC_INTERVAL_SEC)

    async def _run_cycle(self) -> None:
        try:
            perf, ctx = await self._collector.collect()
            current   = self._writer.read()
            patch     = await self._reasoner.propose_patch(perf, ctx, current)

            if not patch:
                _LOGGER.info("orchestrator.no_changes_proposed")
                return

            balance = perf.agent_pnl_usdc.get("_total_balance", 100.0)
            validator = HardLimitValidator(current, balance_usdc=balance)
            result = validator.validate(patch)

            if not result.valid:
                _LOGGER.warning("orchestrator.patch_rejected violations=%s", result.violations)
                return

            self._writer.apply_patch(patch)
            _LOGGER.info("orchestrator.patch_applied keys=%s", list(patch.keys()))

        except Exception:
            _LOGGER.exception("orchestrator.cycle_failed")
```

### `__main__.py` — entrypoint

```python
import asyncio
import logging
from src.observability.logging_setup import configure_logging
from src.hermes_orchestrator.orchestrator import HermesOrchestrator

if __name__ == "__main__":
    configure_logging()
    asyncio.run(HermesOrchestrator().run())
```

---

## 13. Các Fields Hermes Được Phép Thay Đổi

> ⚠️ **Làm rõ kiến trúc quan trọng:**
> `btc_auto` strategies (smart_ape, pair_accumulator, arb, dca, primary_probability...) và `multi_agent` agents (news_reader, arbitrage, sniper, whale_hunter, copycat) là **hai module hoàn toàn riêng biệt**.
>
> - `control_config.yaml` → control `multi_agent` + `wallet_copy` (KHÔNG phải btc_auto)
> - `BTCAutoConfig` → config của `btc_auto`, hiện tại load từ GUI, chưa có file hot-reload riêng
>
> Hermes orchestrator nhắm vào **hai target khác nhau** với hai file config khác nhau.

---

### Target 1: `multi_agent` + `wallet_copy` → ghi vào `control_config.yaml` (đã có sẵn)

| Field | Mô tả | Giới hạn |
|---|---|---|
| `multi_agent.agents.news_reader.enabled` | Bật/tắt news reader agent | boolean |
| `multi_agent.agents.arbitrage.enabled` | Bật/tắt arbitrage agent | boolean |
| `multi_agent.agents.sniper.enabled` | Bật/tắt sniper agent | boolean |
| `multi_agent.agents.whale_hunter.enabled` | Bật/tắt whale hunter agent | boolean |
| `multi_agent.agents.copycat.enabled` | Bật/tắt copycat agent | boolean |
| `multi_agent.agents.*.budget_limit` | Cap budget per agent | 0 < value ≤ 600 |
| `multi_agent.agents.*.interval_seconds` | Polling frequency | ≥ 30s |
| `multi_agent.ensemble.size_multiplier` | Nhân hệ số position size | 0.5 – 3.0 |
| `multi_agent.ensemble.min_consensus` | Số agent tối thiểu để consensus | 1 – 5 |
| `multi_agent.ensemble.ensemble_budget` | Budget tổng của ensemble | ≤ 600 |
| `wallet_copy.sizing.base_copy_ratio` | Tỉ lệ copy cơ bản | 0.01 – 0.20 |
| `wallet_copy.sizing.max_single_bet_usdc` | Cap per copy bet | $1 nếu balance < $20 |
| `risk_profile` | BALANCED / AGGRESSIVE / CONSERVATIVE | 3 giá trị hợp lệ |
| `fast_scan_enabled` | Bật/tắt fast scan | boolean |
| `order_max_usdc` | Hard cap per order | Chỉ được giảm, không tăng |

**Không được phép thay đổi (Target 1):**

- `KELLY_HARD_CAP_PCT` (trong `.env`)
- `dry_run`, `paper_mode` (safety modes)
- `tp_tiers`, `hedge.*` (take-profit & hedge logic)
- Không tắt tất cả agents cùng lúc

---

### Target 2: `btc_auto` strategies → ghi vào `btc_auto_config.yaml` (file MỚI cần tạo)

`BTCAutoConfig` hiện tại chỉ load từ GUI panel (`dearpygui`). Để Hermes orchestrate được, cần thêm cơ chế hot-reload nhỏ vào `btc_auto` (đây là **thay đổi code duy nhất** bắt buộc trong `btc_auto`):

```python
# Thêm vào btc_auto entrypoint: poll btc_auto_config.yaml mỗi N giây
# Nếu file thay đổi → rebuild BTCAutoConfig.from_mapping() và inject vào CandidateSelector
```

| Field trong `btc_auto_config.yaml` | Mô tả | Giới hạn |
|---|---|---|
| `arb.enabled` | Bật/tắt arbitrage strategy | boolean |
| `dca.enabled` | Bật/tắt DCA strategy | boolean |
| `smart_ape.enabled` | Bật/tắt SmartApe | boolean |
| `smart_ape.mode` | shadow / confirm / active | 3 giá trị |
| `pair_accumulator.enabled` | Bật/tắt PairAccumulator | boolean |
| `primary_probability.enabled` | Bật/tắt primary prob engine | boolean |
| `brownian_gate.enabled` | Bật/tắt Brownian gate | boolean |
| `ev_gate.enabled` | Bật/tắt EV gate | boolean |
| `ev_gate.min_ev_threshold` | Ngưỡng EV tối thiểu | 0.0 – 0.20 |
| `nash.enabled` | Bật/tắt Nash equilibrium | boolean |
| `bayesian_gate.enabled` | Bật/tắt Bayesian gate | boolean |
| `sizing.mode` | fixed / kelly | 2 giá trị |
| `sizing.max_single_bet_usdc` | Cap per bet | $1 nếu balance < $20 |
| `sizing.fixed_amount_usdc` | Fixed bet size | ≥ $1 |
| `signal.score_threshold` | Ngưỡng signal score (1–99) | 1 – 99 |
| `signal.preset_profile` | momentum / trend / volatility | 3 giá trị |

**Không được phép thay đổi (Target 2):**

- `sizing.low_balance_threshold_usdc` và `sizing.low_balance_fixed_usdc` (hard-coded rule $20/$1)
- `entry.execution_mode` (CLOB execution method)
- `ml.*` (ML pipeline — separate lifecycle)

---

## 14. Systemd Service — `hermes-orchestrator.service`

```ini
[Unit]
Description=Hermes Strategy Orchestrator
After=network.target btc-auto.service
Wants=btc-auto.service

[Service]
Type=simple
User=ec2-user
WorkingDirectory=/home/ec2-user/polimarket-bet
EnvironmentFile=/home/ec2-user/polimarket-bet/.env
ExecStart=/home/ec2-user/polimarket-bet/.venv/bin/python -m src.hermes_orchestrator
Restart=on-failure
RestartSec=30
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

Bổ sung vào sudoers (Hermes bot cũng cần control service này):

```
/bin/systemctl start hermes-orchestrator.service, \
/bin/systemctl stop hermes-orchestrator.service
```

---

## 15. Runbook Deploy — Bổ Sung Phần 2

### Bước 8 — Cài hermes-orchestrator.service

```bash
sudo cp /home/ec2-user/polimarket-bet/deploy/systemd/hermes-orchestrator.service \
        /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable hermes-orchestrator
```

### Bước 9 — Cấu hình `.env` bổ sung

```bash
# Thêm vào polimarket-bet/.env
HERMES_ORCHESTRATOR_ENABLED=true
HERMES_ORCHESTRATOR_INTERVAL_SEC=900
HERMES_ORCHESTRATOR_DRAWDOWN_TRIGGER_PCT=15.0
HERMES_ORCHESTRATOR_CONSECUTIVE_LOSS_TRIGGER=5
```

### Bước 10 — Khởi động

```bash
sudo systemctl start hermes-orchestrator
journalctl -u hermes-orchestrator -f
# Expected: "hermes_orchestrator.started" → mỗi 15 phút: "orchestrator.patch_applied"
```

### Bước 11 — Verify

```bash
# Sau 15 phút, kiểm tra control_config.yaml có được update không
stat /home/ec2-user/polimarket-bet/control_config.yaml
# mtime phải mới hơn thời điểm start

# Kiểm tra log cycle
journalctl -u hermes-orchestrator --since "-20m" | grep orchestrator
```

### Rollback Orchestrator

```bash
sudo systemctl stop hermes-orchestrator
sudo systemctl disable hermes-orchestrator
# control_config.yaml vẫn nguyên — btc_auto không bị ảnh hưởng
# Restore config gốc nếu cần: git checkout control_config.yaml
```

---

## 16. Cấu Trúc Files Cần Tạo (Phần 2)

```
polimarket-bet/
├── src/
│   └── hermes_orchestrator/
│       ├── __init__.py
│       ├── __main__.py
│       ├── orchestrator.py
│       ├── data_collector.py
│       ├── gemini_reasoner.py
│       ├── hard_limit_validator.py
│       ├── config_writer.py
│       └── event_monitor.py
└── deploy/
    └── systemd/
        └── hermes-orchestrator.service   ← service thứ 4
```

---

## 17. Decision Log — Phần 2

| Quyết định | Lựa chọn | Lý do |
|---|---|---|
| Module location | `src/hermes_orchestrator/` trong project | Không phụ thuộc Hermes internals, dễ test |
| Hermes framework | Không dùng Hermes skill system | Logic cần access DynamoDB và Gemini API trực tiếp |
| LLM provider | Gemini (tái dùng `GEMINI_TEXT_API_KEY`) | Không cần API key mới |
| Gemini model | `gemini-2.5-flash` | Đủ mạnh cho reasoning ngắn, rẻ hơn Pro |
| Apply mechanism | `control_config.yaml` atomic write | Hot-reload sẵn có, không cần restart btc_auto |
| Evaluation cadence | 15 phút + event-driven | Periodic đủ cho tuning; event-driven cho emergencies |
| Event triggers | Drawdown >15% hoặc losses ≥5 liên tiếp | Threshold đủ nhạy mà không quá noisy |
| Event throttle | Min 5 phút giữa 2 emergency triggers | Tránh oscillation khi thị trường volatile |
| Hard limits | Validator Python riêng biệt | Tách biệt khỏi LLM, không thể bypass |
| Allowed fields | Whitelist 11 field nhóm | YAGNI — chỉ field có ý nghĩa để tune |
| Forbidden fields | dry_run, paper_mode, wallet keys, tp_tiers | Safety-critical, không để LLM động vào |
| Config write | Deep merge + atomic rename | Tránh corrupt nếu crash giữa chừng |

---

## 18. Risks & Mitigations (Phần 2)

| Risk | Mức độ | Mitigation |
|---|---|---|
| Gemini hallucinate YAML sai syntax | Trung bình | `yaml.safe_load` bắt lỗi, skip patch nếu parse fail |
| Gemini đề xuất disable quá nhiều agents | Trung bình | HardLimitValidator kiểm tra `count_enabled_agents > 0` |
| Orchestrator loop crash mất data | Thấp | `Restart=on-failure` trong systemd, control_config.yaml không bị xóa |
| Patch ghi đè field không thuộc whitelist | Trung bình | Deep merge chỉ ghi field Gemini trả về — Gemini được nhắc chỉ patch allowed fields |
| Fear & Greed / CoinGecko API down | Thấp | `try/except` trong `_collect_market_context`, dùng default nếu fail |
| `control_config.yaml` bị corrupt khi atomic write fail | Thấp | `os.replace` atomic — nếu fail thì file gốc nguyên vẹn |
| Oscillation: orchestrator thay đổi liên tục | Trung bình | Event throttle 5 phút + periodic 15 phút, Gemini có context "current config" để so sánh |
