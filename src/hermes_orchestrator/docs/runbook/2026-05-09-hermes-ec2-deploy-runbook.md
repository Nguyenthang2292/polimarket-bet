# Hermes + Polimarket Bot EC2 Deploy Runbook

**Ngay:** 2026-05-09
**Pham vi:** Deploy repo `polimarket-bet` len mot EC2 da co san, chay `btc_auto`, `live_trading`, `polimarket-agent`, Hermes Telegram control surface, log monitor, va Hermes strategy orchestrator bang `systemd`.

Runbook nay gia dinh EC2 da tao xong, co SSH access, va repo source da san sang tren may local hoac Git remote.

---

## 0. Ket Qua Can Dat

Sau khi xong, EC2 co cac service:

```text
hermes.service
hermes-log-monitor.service
btc-auto.service
live-trading.service
polimarket-agent.service
hermes-orchestrator.service
```

Operator dieu khien bot qua Telegram Hermes bot:

```text
/polymarket-bot-manager status
/polymarket-bot-manager start btc_auto
/polymarket-bot-manager stop btc_auto
/polymarket-bot-manager restart live_trading
/polymarket-bot-manager logs live_trading --lines 50
/polymarket-bot-manager errors btc_auto
```

---

## 1. Thong Tin Can Chuan Bi

### 1.1 EC2

Can co:

```bash
EC2_INSTANCE_ID=i-02b4718158f58e25d
EC2_REGION=eu-west-1
EC2_HOST=34.244.51.84
EC2_PUBLIC_DNS=ec2-34-244-51-84.eu-west-1.compute.amazonaws.com
EC2_USER=ec2-user
EC2_SSH_KEY=C:\Users\Admin\.ssh\codex-headless-eic
APP_DIR=/opt/polimarket-bet
```

Mo security group toi thieu:

```text
Inbound:
- SSH 22: chi allow IP cua operator

Outbound:
- HTTPS 443: allow de goi Polymarket, Gemini, Telegram, AWS, CoinGecko
```

Khuyen nghi:

```text
Disk: >= 20 GB
RAM: >= 2 GB neu chay ca live_trading + btc_auto + Hermes
OS: Ubuntu 22.04+ hoac Amazon Linux 2023
Python: 3.12.x vi pyproject yeu cau >=3.12,<3.13
```

Ghi chu cho agent deploy:

- Source live_trading cu dung `/home/ec2-user/headless`; deploy Hermes/systemd moi dung `/opt/polimarket-bet` de tach runtime user va systemd unit ro rang.
- EC2 hien tai la Amazon Linux 2023 ARM64 (`aarch64`); GUI-only dependency `dearpygui` khong co Linux ARM wheel nen phai duoc mark skip tren `platform_machine == 'aarch64'`.
- EC2 hien tai chi co 8GB disk; `02_setup_runtime.sh` mac dinh dung `EC2_MINIMAL_DEPS=1` thay vi `uv sync` full de tranh tai `torch`, `xgboost`, `transformers`, PDF stack khong can cho service deploy.
- Minimal deps van phai co `playwright` vi live-trading import Grok/Gemini web session modules, `google-generativeai` vi multi-agent client con dung namespace cu `google.generativeai`, va Hermes agent can `python-telegram-bot` de Telegram gateway connect.
- Sau khi EBS >= 20GB, agent co the chay `EC2_MINIMAL_DEPS=0 INSTALL_PLAYWRIGHT_BROWSERS=1 02_setup_runtime.sh` de cai full ML/browser deps.
- Theo `2026-05-09-hermes-live-control-design.md`, `live_trading` khong poll Telegram nua. Hermes la poller duy nhat va goi `/live ...` qua Unix socket `/run/polimarket/live-trading-control.sock`.
- Neu IP thay doi, lay IP moi bang AWS credentials trong local `.env` va `EC2_INSTANCE_ID=i-02b4718158f58e25d`, `EC2_REGION=eu-west-1`.
- Local `.env` hien co `AWS_ACCESS_KEY_ID` va `AWS_SECRET_ACCESS_KEY`; khong in gia tri secret ra log.
- Runtime `.env` tren EC2 duoc copy/sanitize tu local `.env`, owner `polimarket`, mode `600`.

### 1.2 API Keys Va Secrets

Can chuan bi cac nhom secret sau.

Polymarket CLOB:

```bash
POLYMARKET_HOST=https://clob.polymarket.com
POLYMARKET_CHAIN_ID=137
POLYMARKET_PRIVATE_KEY=<wallet-private-key>
POLYMARKET_FUNDER_ADDRESS=<polymarket-funder-address>
POLYMARKET_SIGNATURE_TYPE=2
POLYMARKET_API_KEY=<clob-api-key>
POLYMARKET_API_SECRET=<clob-api-secret>
POLYMARKET_API_PASSPHRASE=<clob-api-passphrase>
```

Polygon RPC:

```bash
POLYGON_RPC_URL=<polygon-rpc-url-1>,<polygon-rpc-url-2>
```

Gemini:

```bash
GEMINI_TEXT_API_KEY=<gemini-api-key>
GEMINI_API_KEYS=<gemini-api-key-1>,<gemini-api-key-2>
```

Telegram runtime bot, neu `live_trading` hoac `wallet_copy` dang gui thong bao:

```bash
TELEGRAM_BOT_TOKEN=<runtime-telegram-bot-token>
TELEGRAM_CHAT_ID=<operator-chat-id>
```

Telegram Hermes bot rieng:

```bash
HERMES_TELEGRAM_BOT_TOKEN=<new-hermes-bot-token-from-botfather>
TELEGRAM_ALLOWED_USERS=<operator-telegram-user-id>
```

AWS/DynamoDB:

```bash
AWS_REGION=ap-southeast-1
DYNAMODB_TABLE_PREFIX=polymarket-bot
AWS_ACCESS_KEY_ID=<aws-access-key>
AWS_SECRET_ACCESS_KEY=<aws-secret-key>
```

Optional provider keys:

```bash
GROK_API_KEY=<xai-grok-api-key>
SERPAPI_API_KEY=<serpapi-key>
DUNE_API_KEY=<dune-key>
```

Khong commit bat ky secret nao vao git. Tren EC2, file `/opt/polimarket-bet/.env` phai owner `polimarket` va mode `600`.

---

## 2. SSH Vao EC2

Tu may local:

```bash
chmod 600 "$EC2_SSH_KEY"
ssh -i "$EC2_SSH_KEY" "$EC2_USER@$EC2_HOST"
```

Tat ca cac lenh tu day chay tren EC2, tru khi ghi ro la chay local.

---

## 2.1 Scripted Fast Path Cho Cac Lan Deploy Sau

Thu muc script:

```text
/opt/polimarket-bet/src/hermes_orchestrator/docs/scripts
```

Agent deploy nen uu tien dung cac script nay truoc khi lam thu cong. Cac phan manual ben duoi giu vai tro giai thich, debug, hoac fallback khi script fail.

Mapping script:

| Script | Tu dong hoa | Manual section lien quan |
| --- | --- | --- |
| `01_bootstrap_host.sh` | Cai OS packages, `uv`, tao users `hermes` va `polimarket`, fix quyen thu muc co ban | 3, 4 |
| `02_setup_runtime.sh` | Tao `.venv`, chay `uv sync`, tao/fix `.env`, verify dependency `py_clob_client_v2` va API clients | 5, 6, 7 |
| `03_install_hermes.sh` | Clone/update Hermes agent, tao Hermes venv neu chua co, tao `config.yaml`, tao template `/home/hermes/.hermes/.env` neu chua co | 9, 10 |
| `04_install_services.sh` | Cai helper `/usr/local/sbin/hermes-confirm-stop`, sudoers, tmpfiles, systemd units, enable services | 11, 12 |
| `05_start_services.sh` | Start services theo thu tu an toan, tuy chon start `btc-auto`, persist `btc_auto.enabled=true`, `--btc-only` de tat live/multi-agent/orchestrator | 14 |
| `06_verify_deploy.sh` | Verify imports, `botctl status`, `livectl status`, `btc_auto.enabled`, sudoers, disk, systemd install/active states | 13, 16 |
| `07_clear_telegram_commands.sh` | Xoa Bot API command menu da persist o default/chat scopes cho token trong `.env`, tranh menu cu nhu `/scan_now` con hien | 15, 19 |

Fast path sau khi source code da co tai `/opt/polimarket-bet`:

```bash
cd /opt/polimarket-bet

sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/01_bootstrap_host.sh

sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/02_setup_runtime.sh

# Bat buoc: dien secrets that vao /opt/polimarket-bet/.env truoc khi start trading.
sudo -u polimarket nano /opt/polimarket-bet/.env

# Neu chua co /home/hermes/.hermes/.env, co the truyen Telegram secrets qua env.
# Neu khong truyen, script fallback sang TELEGRAM_BOT_TOKEN va TELEGRAM_CHAT_ID trong /opt/polimarket-bet/.env.
sudo APP_DIR=/opt/polimarket-bet \
  HERMES_TELEGRAM_BOT_TOKEN="<telegram-bot-token>" \
  TELEGRAM_ALLOWED_USERS="<operator-telegram-user-id>" \
  bash src/hermes_orchestrator/docs/scripts/03_install_hermes.sh

sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/04_install_services.sh

sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/06_verify_deploy.sh

# Mac dinh start Hermes, log monitor, polimarket-agent, live-trading.
sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/05_start_services.sh

# Neu muon start btc-auto va persist control_config.yaml btc_auto.enabled=true:
sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/05_start_services.sh --enable-btc-auto

# Neu chi muon giu btc-auto trading module, khong co auto-orchestrator:
sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/05_start_services.sh --btc-only

# Neu muon Hermes orchestrator tu dieu phoi btc-auto, khong bat polimarket-agent:
sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/05_start_services.sh --btc-orchestrated

# Neu muon start ca btc-auto va orchestrator nhung khong sua control_config.yaml:
sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/05_start_services.sh --all

# Neu Telegram menu con command cu cua live-trading:
sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/07_clear_telegram_commands.sh
```

Bien moi truong script ho tro:

| Bien | Default | Dung khi |
| --- | --- | --- |
| `APP_DIR` | repo root neu chay trong repo | Repo deploy khong nam tai `/opt/polimarket-bet` |
| `PYTHON_BIN` | `python3.12` | AMI dung duong dan Python khac |
| `PYTHON_VERSION` | `3.12` | Cho phep `uv` cai managed Python khi OS khong co `python3.12` |
| `POLIMARKET_USER` | `polimarket` | Muon doi runtime user |
| `HERMES_USER` | `hermes` | Muon doi Hermes user |
| `HERMES_REPO_URL` | `https://github.com/nousresearch/hermes-agent` | Dung fork Hermes |
| `HERMES_REF` | empty | Pin Hermes branch/tag/commit |
| `HERMES_TELEGRAM_BOT_TOKEN` | placeholder | Tao Hermes `.env` lan dau |
| `TELEGRAM_ALLOWED_USERS` | placeholder | Tao Hermes `.env` lan dau |
| `EC2_MINIMAL_DEPS` | `1` | Cai dependency set gon cho EC2, tranh keo GUI/ML/PDF packages nang gay het disk |
| `INSTALL_PLAYWRIGHT_BROWSERS` | `0` | Khi `1`, cai Chromium runtime cho Playwright/Grok browser automation |
| `ENABLE_BTC_AUTO_CONFIG` | `0` | Khi `1`, `05_start_services.sh` persist `btc_auto.enabled=true` truoc khi start/restart `btc-auto.service`; tuong duong flag `--enable-btc-auto` |

Nhung buoc van can lam thu cong:

- Copy/clone source code len EC2 lan dau neu `/opt/polimarket-bet` chua co.
- Dien secrets that trong `/opt/polimarket-bet/.env` va `/home/hermes/.hermes/.env`.
- Neu khong dung Hermes bot rieng, `03_install_hermes.sh` se fallback `TELEGRAM_BOT_TOKEN` -> Hermes `TELEGRAM_BOT_TOKEN` va `TELEGRAM_CHAT_ID` -> `TELEGRAM_ALLOWED_USERS`.
- Khi Hermes dung chung runtime bot token, systemd units phai disable cac Telegram long-poller khac: `polimarket-agent.service` set `TELEGRAM_COMMAND_ROUTER_ENABLED=false` va `TELEGRAM_COMMAND_LISTENER_ENABLED=false`, `live-trading.service` set `TELEGRAM_COMMAND_LISTENER_ENABLED=false`. Neu khong se gap Telegram HTTP 409 `getUpdates` conflict.
- `wallet_copy` runtime hien khong doc `TELEGRAM_COMMAND_LISTENER_ENABLED`; neu dung chung bot token voi Hermes, `polimarket-agent.service` phai override `TELEGRAM_BOT_TOKEN=` de tat notifier/listener trong process do. Neu can notification rieng, cap Hermes bot token rieng thay vi dung fallback.
- Tren systemd, `EnvironmentFile` co the override `Environment=`; vi vay `polimarket-agent.service` dung `/usr/bin/env ... TELEGRAM_BOT_TOKEN= ...` ngay trong `ExecStart` de chac chan runtime bot token bi clear cho process nay.
- `polimarket-agent.service` dat `MULTI_AGENT_STATUS_SNAPSHOT_PATH=/opt/polimarket-bet/runtime/multi_agent_status.json`; khong dung default `/runtime/...` vi service user `polimarket` khong co quyen tao thu muc o root filesystem.
- `live-trading.service` dung `RuntimeDirectory=polimarket`, `RuntimeDirectoryMode=2770`, va `SupplementaryGroups=hermes` de live control socket co quyen `polimarket:hermes` va Hermes connect duoc.
- `live_trading` chay Unix control server trong thread rieng. Neu `/live status` timeout, deploy lai `src/live_trading/headless_mod/runtime.py`/`control.py` va restart `live-trading.service`; `status` phai la fast path, con balance dung `/live balance`.
- `hermes-orchestrator.service` production unit hien chay `HERMES_ORCHESTRATOR_TARGET=live_trading`, restart target `live-trading.service`, va dieu khien runtime qua `/run/polimarket/live-trading-control.sock`.
- Trong `btc_auto` mode, orchestrator co the patch whitelist an toan cho core config `btc_auto.signal.*`, `btc_auto.entry.*`, `btc_auto.sizing.*`, `btc_auto.ml.*` va cac strategy con `vision_filter`, `ev_gate`, `longshot`, `arb`, `dca`, `brownian_gate`, `primary_probability`, `nash`, `bayesian_gate`, `market_signal_layer`, `realtime_feed`, `pair_accumulator`, `smart_ape`, `adaptive_optimizer`, `historical_kelly`, `resilience`. Khong duoc sua `dry_run`, `paper_mode`, secrets, service names, hoac tat `btc_auto.enabled`. Size/position caps khong duoc tang vuot current/env cap va khi balance < $20 thi cac cap dat lenh/position phai <= $1.
- Review `src/hermes_orchestrator/control_config.yaml` truoc khi bat strategy/orchestrator.
- Quyet dinh co start `btc-auto` hay `hermes-orchestrator` hay khong. Script mac dinh khong start 2 service nay de tranh dat lenh ngoai y muon. Dung `--enable-btc-auto` khi muon bat ca service va `btc_auto.enabled=true`.
- Test Telegram command that sau khi service chay.
- Rollback theo tinh huong van can operator quyet dinh.

---

## 2.2 Resize EBS Truoc Khi Cai Full Browser/ML Deps

EC2 ARM64 hien tai nen co root EBS >= 20GB truoc khi cai `torch`, `xgboost`, Playwright browser va cac dependency browser.

Tu may local, dung AWS credentials trong `.env` de resize root volume:

```bash
python - <<'PY'
import os
import boto3
from dotenv import load_dotenv

load_dotenv(".env")
instance_id = "i-02b4718158f58e25d"
region = "eu-west-1"
target_size_gb = 20

ec2 = boto3.client("ec2", region_name=region)
instance = ec2.describe_instances(InstanceIds=[instance_id])["Reservations"][0]["Instances"][0]
root_device = instance["RootDeviceName"]
volume_id = next(
    bdm["Ebs"]["VolumeId"]
    for bdm in instance["BlockDeviceMappings"]
    if bdm["DeviceName"] == root_device
)
volume = ec2.describe_volumes(VolumeIds=[volume_id])["Volumes"][0]
if int(volume["Size"]) < target_size_gb:
    ec2.modify_volume(VolumeId=volume_id, Size=target_size_gb)
print(f"volume_id={volume_id} current_size={volume['Size']} target_size={target_size_gb}")
PY
```

Sau do SSH vao EC2 va grow partition/filesystem:

```bash
sudo dnf install -y cloud-utils-growpart xfsprogs
lsblk
sudo growpart /dev/nvme0n1 1
sudo xfs_growfs -d /
df -h /
```

Neu root filesystem la `ext4` thay vi `xfs`, dung:

```bash
sudo resize2fs /dev/nvme0n1p1
```

Sau khi `df -h /` hien >= 20GB, cai full deps/browser:

```bash
cd /opt/polimarket-bet
sudo APP_DIR=/opt/polimarket-bet \
  EC2_MINIMAL_DEPS=0 \
  INSTALL_PLAYWRIGHT_BROWSERS=1 \
  bash src/hermes_orchestrator/docs/scripts/02_setup_runtime.sh
```

---

## 3. Cai System Packages

Ubuntu:

```bash
sudo apt-get update
sudo apt-get install -y git curl build-essential pkg-config python3.12 python3.12-venv python3.12-dev
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv --version
```

Amazon Linux 2023:

```bash
sudo dnf update -y
sudo dnf install -y git gcc gcc-c++ make pkgconfig ca-certificates
command -v curl >/dev/null 2>&1 || sudo dnf install -y curl-minimal
sudo dnf install -y python3.12 python3.12-devel || echo "uv se cai managed Python 3.12 neu OS repo khong co"
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv --version
```

Verify Python:

```bash
python3.12 --version
```

---

## 4. Tao Users Va Thu Muc Runtime

```bash
sudo useradd --system --create-home --home-dir /home/hermes --shell /bin/bash hermes || true
sudo useradd --system --create-home --home-dir /home/polimarket --shell /bin/bash polimarket || true

sudo mkdir -p /opt
sudo usermod -aG systemd-journal hermes || true
```

Muc tieu permission:

```text
/home/hermes             owner hermes
/home/hermes/.hermes     owner hermes, chua token Telegram rieng cho Hermes
/opt/polimarket-bet      owner polimarket
/opt/polimarket-bet/.env owner polimarket, mode 600
```

---

## 5. Deploy Source Code Vao `/opt/polimarket-bet`

Neu EC2 clone truc tiep tu Git:

```bash
sudo git clone <your-repo-url> /opt/polimarket-bet
sudo chown -R polimarket:polimarket /opt/polimarket-bet
```

Neu repo da co san:

```bash
cd /opt/polimarket-bet
sudo -u polimarket git fetch --all
sudo -u polimarket git pull --ff-only
```

Permission cho Hermes chi doc skill, khong doc `.env`:

```bash
sudo chmod 755 /opt /opt/polimarket-bet /opt/polimarket-bet/src
sudo chmod -R a+rX /opt/polimarket-bet/src/hermes_skill
```

---

## 6. Tao Python Venv Cho Polimarket Runtime

```bash
cd /opt/polimarket-bet
sudo -u polimarket uv venv --python python3.12 .venv
sudo -u polimarket uv sync
```

Verify dependency quan trong:

```bash
sudo -u polimarket /opt/polimarket-bet/.venv/bin/python - <<'PY'
from py_clob_client_v2.client import ClobClient
from google import genai
import httpx
print("runtime dependencies ok")
PY
```

Neu `uv sync` khong cai du dependency, cai bo sung:

```bash
sudo -u polimarket /opt/polimarket-bet/.venv/bin/python -m pip install py-clob-client-v2 google-genai httpx boto3 python-dotenv
```

---

## 7. Tao `/opt/polimarket-bet/.env`

```bash
sudo install -o polimarket -g polimarket -m 600 /dev/null /opt/polimarket-bet/.env
sudo nano /opt/polimarket-bet/.env
```

Template toi thieu:

```bash
ENV=prod
LOG_LEVEL=INFO

POLYMARKET_HOST=https://clob.polymarket.com
POLYMARKET_CHAIN_ID=137
POLYMARKET_PRIVATE_KEY=<wallet-private-key>
POLYMARKET_FUNDER_ADDRESS=<funder-address>
POLYMARKET_SIGNATURE_TYPE=2
POLYMARKET_API_KEY=<api-key>
POLYMARKET_API_SECRET=<api-secret>
POLYMARKET_API_PASSPHRASE=<api-passphrase>
POLYGON_RPC_URL=<polygon-rpc-url>

AWS_REGION=ap-southeast-1
DYNAMODB_TABLE_PREFIX=polymarket-bot
AWS_ACCESS_KEY_ID=<aws-access-key>
AWS_SECRET_ACCESS_KEY=<aws-secret-key>

GEMINI_TEXT_API_KEY=<gemini-api-key>
GEMINI_API_KEYS=<gemini-api-key>
GROK_API_KEY=<grok-api-key-optional>
SERPAPI_API_KEY=<serpapi-key-optional>
DUNE_API_KEY=<dune-key-optional>

TELEGRAM_BOT_TOKEN=<runtime-telegram-bot-token>
TELEGRAM_CHAT_ID=<operator-chat-id>

MULTI_AGENT_CONFIG_PATH=/opt/polimarket-bet/control_config.yaml
WCOPY_CONTROL_CONFIG_PATH=/opt/polimarket-bet/control_config.yaml
RUN_MODE=all

ORDER_MAX_USDC=500
KELLY_HARD_CAP_PCT=15.0

HERMES_ORCHESTRATOR_ENABLED=true
HERMES_ORCHESTRATOR_GEMINI_MODEL=auto
HERMES_ORCHESTRATOR_INTERVAL_SEC=900
HERMES_ORCHESTRATOR_EVENT_POLL_SEC=60
HERMES_ORCHESTRATOR_EVENT_THROTTLE_SEC=300
HERMES_ORCHESTRATOR_DRAWDOWN_TRIGGER_PCT=15.0
HERMES_ORCHESTRATOR_CONSECUTIVE_LOSS_TRIGGER=5
HERMES_ORCHESTRATOR_APPLY_MODE=write_then_restart
HERMES_ORCHESTRATOR_RESTART_SERVICES=live-trading.service
HERMES_ORCHESTRATOR_MAX_SINGLE_BET_USDC_CAP=30

BTC_AUTO_CAPITAL_USDC=1
```

Verify permission:

```bash
sudo chown polimarket:polimarket /opt/polimarket-bet/.env
sudo chmod 600 /opt/polimarket-bet/.env
sudo -u hermes test ! -r /opt/polimarket-bet/.env && echo "hermes cannot read runtime .env"
```

---

## 8. Verify `control_config.yaml`

```bash
cd /opt/polimarket-bet
sudo -u polimarket test -f control_config.yaml
sudo -u polimarket /opt/polimarket-bet/.venv/bin/python - <<'PY'
import yaml
raw = yaml.safe_load(open("control_config.yaml", encoding="utf-8")) or {}
assert isinstance(raw, dict)
print("control_config.yaml ok")
PY
```

Can co toi thieu cac section:

```yaml
multi_agent:
  agents: {}
  ensemble: {}
wallet_copy:
  sizing: {}
btc_auto:
  enabled: true
```

Neu chua muon `btc_auto` tu vao lenh ngay, set:

```yaml
btc_auto:
  enabled: false
```

---

## 9. Cai Hermes Agent

```bash
sudo -iu hermes
cd /home/hermes
git clone https://github.com/nousresearch/hermes-agent hermes-agent
cd hermes-agent
# Nen pin commit/tag da test truoc khi chay production.
# git checkout <pinned-sha-or-tag>
uv venv --python python3.12 .venv
uv sync
exit
```

Verify:

```bash
sudo -iu hermes /home/hermes/hermes-agent/.venv/bin/hermes --help
```

---

## 10. Cau Hinh Hermes Telegram

Tao file config:

```bash
sudo -u hermes mkdir -p /home/hermes/.hermes
sudo -u hermes tee /home/hermes/.hermes/config.yaml >/dev/null <<'YAML'
plugins:
  enabled:
    - polimarket-live

skills:
  external_dirs:
    - /opt/polimarket-bet/src/hermes_skill

telegram:
  reactions: true
YAML
```

Tao file env rieng cho Hermes:

```bash
sudo install -o hermes -g hermes -m 600 /dev/null /home/hermes/.hermes/.env
sudo nano /home/hermes/.hermes/.env
```

Noi dung:

```bash
TELEGRAM_BOT_TOKEN=<hermes-telegram-bot-token-rieng>
TELEGRAM_ALLOWED_USERS=<operator-telegram-user-id>
HERMES_SUMMARY_INTERVAL_MIN=15
LOG_LEVEL=INFO
POLIMARKET_APP_DIR=/opt/polimarket-bet
POLIMARKET_APP_PYTHON=/opt/polimarket-bet/.venv/bin/python
CONTROL_CONFIG_PATH=/opt/polimarket-bet/control_config.yaml
LIVE_TRADING_CONTROL_SOCKET_PATH=/run/polimarket/live-trading-control.sock
```

Install native `/live` plugin and verify Hermes discovery:

```bash
sudo install -d -o hermes -g hermes -m 755 /home/hermes/.hermes/plugins/polimarket-live
sudo install -o hermes -g hermes -m 644 \
  /opt/polimarket-bet/src/hermes_plugin/polimarket_live/plugin.yaml \
  /home/hermes/.hermes/plugins/polimarket-live/plugin.yaml
sudo install -o hermes -g hermes -m 644 \
  /opt/polimarket-bet/src/hermes_plugin/polimarket_live/__init__.py \
  /home/hermes/.hermes/plugins/polimarket-live/__init__.py

sudo -u hermes test -r /opt/polimarket-bet/src/hermes_skill/polymarket_bot_manager/SKILL.md
sudo -u hermes test -x /opt/polimarket-bet/src/hermes_skill/polimarket_bot_manager/scripts || true
```

---

```bash
sudo -iu hermes env HERMES_HOME=/home/hermes/.hermes python - <<'PY'
from agent.skill_commands import resolve_skill_command_key
from hermes_cli.plugins import get_plugin_commands

assert resolve_skill_command_key("polymarket-bot-manager") is not None
assert "live" in get_plugin_commands()
print("Hermes skill and native /live discovery ok")
PY
```

---

## 11. Cai Helper Dung Hermes Va Sudoers

Install helper:

```bash
sudo install -o root -g root -m 0755 \
  /opt/polimarket-bet/deploy/bin/hermes-confirm-stop \
  /usr/local/sbin/hermes-confirm-stop

printf 'd /run/hermes-botctl 0770 hermes hermes -\n' | \
  sudo tee /etc/tmpfiles.d/hermes-botctl.conf
sudo systemd-tmpfiles --create /etc/tmpfiles.d/hermes-botctl.conf
```

Tao sudoers:

```bash
sudo visudo -f /etc/sudoers.d/hermes-botctl
```

Paste:

```sudoers
hermes ALL=(root) NOPASSWD: \
    /bin/systemctl start btc-auto.service, \
    /bin/systemctl stop btc-auto.service, \
    /bin/systemctl restart btc-auto.service, \
    /bin/systemctl start live-trading.service, \
    /bin/systemctl stop live-trading.service, \
    /bin/systemctl restart live-trading.service, \
    /bin/systemctl start polimarket-agent.service, \
    /bin/systemctl stop polimarket-agent.service, \
    /bin/systemctl restart polimarket-agent.service, \
    /bin/systemctl start hermes-orchestrator.service, \
    /bin/systemctl stop hermes-orchestrator.service, \
    /bin/systemctl restart hermes-orchestrator.service, \
    /usr/local/sbin/hermes-confirm-stop *

polimarket ALL=(root) NOPASSWD: \
    /bin/systemctl restart polimarket-agent.service, \
    /bin/systemctl restart live-trading.service
```

Verify:

```bash
sudo chmod 440 /etc/sudoers.d/hermes-botctl
sudo visudo -c
```

Khong them direct sudo cho:

```text
/bin/systemctl stop hermes.service
/bin/systemctl restart hermes.service
```

Dung Hermes phai qua token confirm 2 buoc.

---

## 12. Cai Systemd Services

```bash
sudo cp /opt/polimarket-bet/deploy/systemd/hermes.service /etc/systemd/system/
sudo cp /opt/polimarket-bet/deploy/systemd/hermes-log-monitor.service /etc/systemd/system/
sudo cp /opt/polimarket-bet/deploy/systemd/btc-auto.service /etc/systemd/system/
sudo cp /opt/polimarket-bet/deploy/systemd/live-trading.service /etc/systemd/system/
sudo cp /opt/polimarket-bet/deploy/systemd/polimarket-agent.service /etc/systemd/system/
sudo cp /opt/polimarket-bet/deploy/systemd/hermes-orchestrator.service /etc/systemd/system/

sudo systemctl daemon-reload
sudo systemctl enable hermes hermes-log-monitor btc-auto live-trading polimarket-agent hermes-orchestrator
```

Verify unit syntax:

```bash
systemd-analyze verify \
  /etc/systemd/system/hermes.service \
  /etc/systemd/system/hermes-log-monitor.service \
  /etc/systemd/system/btc-auto.service \
  /etc/systemd/system/live-trading.service \
  /etc/systemd/system/polimarket-agent.service \
  /etc/systemd/system/hermes-orchestrator.service
```

---

## 13. Preflight Checks Truoc Khi Start

Dependency:

```bash
sudo -u polimarket /opt/polimarket-bet/.venv/bin/python - <<'PY'
from py_clob_client_v2.client import ClobClient
from google import genai
from src.hermes_orchestrator.data_collector import build_dynamo_reader_from_env
print("imports ok")
PY
```

Hermes skill command:

```bash
cd /opt/polimarket-bet/src/hermes_skill/polymarket_bot_manager
sudo -u hermes python3 scripts/botctl.py status
```

Collector contract:

```bash
cd /opt/polimarket-bet
sudo -u polimarket /opt/polimarket-bet/.venv/bin/python - <<'PY'
from dotenv import load_dotenv
load_dotenv("/opt/polimarket-bet/.env")
from src.hermes_orchestrator.data_collector import build_dynamo_reader_from_env
reader = build_dynamo_reader_from_env()
assert hasattr(reader, "get_multi_agent_performance")
assert hasattr(reader, "get_account_balance_allowance")
print("collector contract ok")
PY
```

Neu `multi_agent_performance` table chua co data, `hermes-orchestrator` se fail-closed va khong ghi patch gia. Chay `polimarket-agent` truoc de sinh data hoac tao ingestion/metrics table dung contract.

---

## 14. Start Services Theo Thu Tu

Start Hermes truoc de co control surface:

```bash
sudo systemctl start hermes
sleep 5
sudo systemctl status hermes --no-pager
```

Start log monitor:

```bash
sudo systemctl start hermes-log-monitor
sudo systemctl status hermes-log-monitor --no-pager
```

Start runtime multi-agent + wallet-copy:

```bash
sudo systemctl start polimarket-agent
sudo systemctl status polimarket-agent --no-pager
```

Start live trading:

```bash
sudo systemctl start live-trading
sudo systemctl status live-trading --no-pager
```

Start btc auto va persist `btc_auto.enabled=true`:

```bash
sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/05_start_services.sh --enable-btc-auto
```

Manual fallback neu da review `control_config.yaml` va `btc_auto.enabled=true`:

```bash
sudo systemctl start btc-auto
sudo systemctl status btc-auto --no-pager
```

Start Hermes orchestrator cho `btc_auto` mode, khong bat `polimarket-agent`:

```bash
sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/05_start_services.sh --btc-orchestrated
sudo systemctl status hermes-orchestrator --no-pager
```

---

## 15. Telegram Verification

Gui vao Hermes bot:

```text
/polymarket-bot-manager status
```

Expected:

```text
btc_auto: active
live_trading: active
multi_agents: active
hermes: active
hermes_orchestrator: active
```

Test log:

```text
/polymarket-bot-manager logs live_trading --lines 50
/polymarket-bot-manager errors btc_auto
```

Test live-control qua Hermes-only Telegram poller:

```text
/live status
/live balance
/live scan_now
```

SSH equivalent neu can debug socket:

```bash
cd /opt/polimarket-bet
sudo -u hermes /opt/polimarket-bet/.venv/bin/python \
  src/hermes_skill/polymarket_bot_manager/scripts/livectl.py status
```

`/live status` phai tra ve nhanh. Neu timeout, kiem tra `live_control_server.started`, socket `/run/polimarket/live-trading-control.sock`, va dam bao live-control server dang chay thread rieng trong `src/live_trading/headless_mod/runtime.py`.

Test start/stop mot service it rui ro:

```text
/polymarket-bot-manager restart hermes_orchestrator
```

Test self-stop Hermes:

```text
/polymarket-bot-manager stop hermes
```

Hermes phai tra token confirm. Chi confirm neu thuc su muon tat control surface.

---

## 16. Log Va Health Check

```bash
systemctl status hermes hermes-log-monitor btc-auto live-trading polimarket-agent hermes-orchestrator --no-pager

journalctl -u hermes -n 100 --no-pager
journalctl -u hermes-log-monitor -n 100 --no-pager
journalctl -u btc-auto -n 100 --no-pager
journalctl -u live-trading -n 100 --no-pager
journalctl -u polimarket-agent -n 100 --no-pager
journalctl -u hermes-orchestrator -n 100 --no-pager
```

Theo doi live:

```bash
journalctl -u hermes -f
journalctl -u hermes-orchestrator -f
```

---

## 17. Update Code Sau Nay

Fast path nen dung lai scripts de tranh sai quyen file, quen `daemon-reload`, hoac thieu dependency:

```bash
cd /opt/polimarket-bet
sudo systemctl stop btc-auto live-trading polimarket-agent hermes-orchestrator

sudo -u polimarket git fetch --all
sudo -u polimarket git pull --ff-only

sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/02_setup_runtime.sh

sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/04_install_services.sh

sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/06_verify_deploy.sh

sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/05_start_services.sh --all
```

Manual fallback:

```bash
cd /opt/polimarket-bet
sudo systemctl stop btc-auto live-trading polimarket-agent hermes-orchestrator

sudo -u polimarket git fetch --all
sudo -u polimarket git pull --ff-only
sudo -u polimarket uv sync

sudo cp deploy/systemd/*.service /etc/systemd/system/
sudo systemctl daemon-reload

sudo systemctl start polimarket-agent
sudo systemctl start live-trading
sudo systemctl start btc-auto
sudo systemctl start hermes-orchestrator
```

Hermes chi can restart neu thay doi skill/systemd/config Hermes:

```bash
sudo systemctl restart hermes hermes-log-monitor
```

---

## 18. Rollback

Tat orchestrator truoc de dung auto patch:

```bash
sudo systemctl stop hermes-orchestrator
sudo systemctl disable hermes-orchestrator
```

Tat trading services:

```bash
sudo systemctl stop btc-auto live-trading polimarket-agent
```

Rollback code:

```bash
cd /opt/polimarket-bet
sudo -u polimarket git log --oneline -5
sudo -u polimarket git checkout <known-good-sha>
sudo -u polimarket uv sync
sudo systemctl restart polimarket-agent live-trading btc-auto
```

Tat Hermes neu can:

```bash
sudo systemctl stop hermes hermes-log-monitor
```

---

## 19. Troubleshooting Nhanh

`ModuleNotFoundError: py_clob_client_v2`:

```bash
cd /opt/polimarket-bet
sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/02_setup_runtime.sh

# Manual fallback neu van fail:
sudo -u polimarket /opt/polimarket-bet/.venv/bin/python -m pip install py-clob-client-v2
sudo systemctl restart btc-auto live-trading polimarket-agent
```

Hermes khong thay skill:

```bash
sudo -u hermes test -r /opt/polimarket-bet/src/hermes_skill/polymarket_bot_manager/SKILL.md
sudo cat /home/hermes/.hermes/config.yaml
sudo systemctl restart hermes
```

Hermes command bi sudo fail:

```bash
sudo visudo -c
sudo -u hermes sudo -n /bin/systemctl status btc-auto.service --no-pager
```

`hermes-orchestrator` bi reject patch:

```bash
journalctl -u hermes-orchestrator -n 200 --no-pager | grep -E "patch_rejected|cycle_failed|collector"
```

Balance khong lay duoc:

```bash
cd /opt/polimarket-bet
sudo -u polimarket /opt/polimarket-bet/.venv/bin/python - <<'PY'
from dotenv import load_dotenv
load_dotenv("/opt/polimarket-bet/.env")
from src.hermes_orchestrator.data_collector import build_dynamo_reader_from_env
reader = build_dynamo_reader_from_env()
print(reader.get_account_balance_allowance())
PY
```

Live order loi `not enough balance / allowance`:

```bash
journalctl -u live-trading -n 200 --no-pager | grep -i "not enough balance"
cd /opt/polimarket-bet
sudo -u hermes /opt/polimarket-bet/.venv/bin/python \
  src/hermes_skill/polymarket_bot_manager/scripts/livectl.py balance
```

Day la loi van hanh, khong phai deploy failure: nap them USDC/allowance hoac giam stake/cap trong `control_config.yaml`. Khong tu dong chuyen `dry_run` hoac thay doi sizing neu operator chua phe duyet.

`/live status` timeout:

```bash
sudo journalctl -u live-trading -n 120 --no-pager | grep -E "live_control_server|Traceback|timeout"
sudo ls -ld /run/polimarket
sudo ls -l /run/polimarket/live-trading-control.sock
cd /opt/polimarket-bet
sudo -u hermes /opt/polimarket-bet/.venv/bin/python \
  src/hermes_skill/polymarket_bot_manager/scripts/livectl.py status
```

Neu socket ton tai nhung timeout, deploy lai code live-control moi va restart `live-trading.service`; control server phai chay trong thread rieng va `status` khong duoc fetch balance.

Telegram menu con command cu `/scan_now`, `/provider_reset`, `/prefilter`:

```bash
cd /opt/polimarket-bet
sudo APP_DIR=/opt/polimarket-bet \
  bash src/hermes_orchestrator/docs/scripts/07_clear_telegram_commands.sh
```

Bot API command menu la state persist rieng tren Telegram. Stop service khong tu xoa menu; phai goi `deleteMyCommands` cho default scope va chat scope.

Service restart loop:

```bash
systemctl status <service-name> --no-pager
journalctl -u <service-name> -n 200 --no-pager
```

---

## 20. Checklist Hoan Tat

```text
[ ] SSH vao EC2 thanh cong.
[ ] Python 3.12 + uv installed.
[ ] Users hermes va polimarket da tao.
[ ] Repo nam tai /opt/polimarket-bet.
[ ] /opt/polimarket-bet/.env owner polimarket, mode 600.
[ ] /home/hermes/.hermes/.env owner hermes, mode 600.
[ ] Polimarket runtime venv import duoc py_clob_client_v2.
[ ] Hermes agent installed va `hermes --help` chay duoc.
[ ] sudoers pass `visudo -c`.
[ ] systemd units copied va daemon-reload.
[ ] hermes.service active.
[ ] hermes-log-monitor.service active.
[ ] polimarket-agent.service active.
[ ] live-trading.service active.
[ ] btc-auto.service active neu da bat btc_auto.enabled.
[ ] hermes-orchestrator.service active sau khi co metrics data.
[ ] Telegram `/polymarket-bot-manager status` tra ve danh sach service.
```
