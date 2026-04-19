# WCOPY AWS Deploy + Telegram Monitoring Implementation To-Do

Nguon yeu cau: docs/2026-04-20-wcopy-aws-deploy-telegram-design.md
Ngay tao: 2026-04-20
Muc tieu: trien khai WCOPY runtime headless 24/7 tren AWS EC2 (t4g.nano, ARM) voi Docker + GitHub Actions CI/CD, va theo doi van hanh qua Telegram event logs + periodic summary.

## Definition of Done tong

- [ ] WCOPY chay headless tren EC2, khong phu thuoc GUI, uptime on dinh 24/7.
- [x] Runtime publish duoc event quan trong len Telegram: signal/trade/error.
- [x] Runtime gui periodic summary moi 1 gio (configurable).
- [x] Telegram layer co queue + retry + throttle de tranh block runtime va tranh spam.
- [x] `WalletCopyRuntime` khong bi vo luong log spam len Telegram (chi gui event can thiet).
- [ ] Co `Dockerfile.wcopy` build duoc image linux/arm64 va chay duoc tren t4g.nano.
- [x] Co script deploy tren EC2 de rollout image moi an toan + restart policy `unless-stopped`.
- [x] Co GitHub Actions workflow deploy tu dong khi push nhanh lien quan wallet copy.
- [ ] Co checklist verify sau deploy: container running, health logs OK, Telegram receive event.
- [x] Co rollback runbook khi deploy loi.

## Scope file du kien thay doi

### Files moi can tao

- [x] src/notifications/__init__.py
- [x] src/notifications/telegram.py
- [x] src/btc_auto/wallet_copy/headless.py
- [x] Dockerfile.wcopy
- [x] .github/workflows/deploy-wcopy.yml
- [x] scripts/deploy_wcopy.sh
- [x] docs/2026-04-20-wcopy-aws-deploy-telegram-implementation-todo.md (file nay)

### Files hien co can sua

- [x] src/btc_auto/wallet_copy/runtime.py
- [ ] control_config.yaml (neu can bo sung mac dinh interval/feature flags)
- [x] .env.example (them TELEGRAM env vars neu file dang duoc dung de onboard)

### Tai lieu can cap nhat

- [x] docs/2026-04-20-wcopy-aws-deploy-telegram-design.md (link implementation status)
- [x] docs/tp-position-operator-guide.md (bo sung section headless deploy + telegram monitor)

## Phase 0 - Alignment va implementation contract

- [x] Chot naming + package boundary:
- [x] - `src/notifications/telegram.py` la implementation duy nhat cho Telegram Bot API.
- [x] - Runtime integration qua dependency injection (`telegram_notifier` optional), khong hard-code network call trong core logic.
- [x] Chot event routing contract vao Telegram:
- [x] - GUI/internal logs giu nguyen behavior cu.
- [x] - Chi forward `signal`, `trade`, `error` + periodic summary.
- [x] Chot summary data contract:
- [x] - tracked_wallets, signals_1h, trades_1h, pnl_1h, open_positions, errors_1h, uptime.
- [x] Chot shutdown contract:
- [x] - SIGTERM/SIGINT phai stop runtime gracefull, flush queue Telegram, roi moi exit process.
- [x] Chot env contract bat buoc:
- [x] - `TELEGRAM_BOT_TOKEN`
- [x] - `TELEGRAM_CHAT_ID`
- [x] - `TELEGRAM_SUMMARY_INTERVAL_SEC` (default 3600)

Exit criteria Phase 0:

- [x] Co implementation contract ro rang de cac phase sau code/test theo cung mot behavior.

## Phase 1 - Telegram notifier module

### 1.1 Scaffold package notifications

- [x] Tao `src/notifications/__init__.py` expose `TelegramNotifier`.
- [x] Dam bao import path gon, khong tao dependency vong voi runtime modules.

### 1.2 Implement TelegramNotifier core

- [x] Implement `__init__(bot_token, chat_id)` voi validation input co nghia.
- [x] Implement `send(text, level="info")`:
- [x] - timeout request <= 5s.
- [x] - retry toi da 3 lan voi backoff tang dan.
- [x] - map `level` -> emoji prefix.
- [x] Implement `send_async(text, level="info")`:
- [x] - enqueue non-blocking.
- [x] - worker thread doc queue va goi send noi bo.
- [x] Them throttle guard de khong vuot Telegram API burst (muc tieu < 30 msg/min).
- [x] Them max queue size + drop policy an toan (khong memory leak khi network outage).

### 1.3 Message formatting helpers

- [x] Tao helper format event message cho:
- [x] - signal
- [x] - trade
- [x] - error
- [x] Tao helper format periodic summary message.
- [x] Dam bao truncate text neu message qua dai (Telegram limit).

### 1.4 Unit tests notifier

- [x] Test level-to-prefix mapping.
- [x] Test retry/backoff khi API fail tam thoi.
- [x] Test queue enqueue/dequeue trong `send_async`.
- [x] Test throttle khong gui vuot gioi han dat ra.
- [x] Test fallback khi token/chat id thieu (disable notifier an toan, khong crash runtime).

Exit criteria Phase 1:

- [x] Co notifier thread-safe, non-blocking, retry-duoc, va test pass cho happy-path + failure-path.

## Phase 2 - Runtime integration vao WalletCopyRuntime

### 2.1 Inject notifier dependency

- [x] Cap nhat `WalletCopyRuntime.__init__` nhan them `telegram_notifier: TelegramNotifier | None`.
- [x] Luu notifier vao runtime state, default `None` de backward-compatible.

### 2.2 Hook vao _publish_runtime_log

- [x] Bo sung filter forward Telegram tai `runtime.py`:
- [x] - forward khi event level thuoc `signal`, `trade`, `error`.
- [x] - bo qua `info/debug` thong thuong.
- [x] Dam bao neu notifier loi thi runtime tiep tuc (best effort, khong fail trade loop).

### 2.3 Add periodic summary publisher

- [x] Implement summary collector stats theo cua so 1h.
- [x] Implement background summary loop dua tren `TELEGRAM_SUMMARY_INTERVAL_SEC`.
- [x] Gui summary qua notifier level `info`.
- [x] Reset counters hoac recalc sliding window theo contract da chot.

### 2.4 Lifecycle and graceful shutdown

- [x] Dam bao summary thread start/stop dung lifecycle runtime.
- [x] Dam bao shutdown flush message queue Telegram voi timeout hop ly.

### 2.5 Tests runtime integration

- [x] Test `_publish_runtime_log` chi goi notifier voi level duoc phep.
- [x] Test runtime van chay binh thuong neu notifier nem exception.
- [x] Test periodic summary loop gui dung interval (mock time).
- [x] Test stop runtime thi summary loop dung.

Exit criteria Phase 2:

- [x] Runtime da tich hop Telegram day du ma khong anh huong path giao dich chinh.

## Phase 3 - Headless entrypoint

### 3.1 Tao module headless

- [x] Tao `src/btc_auto/wallet_copy/headless.py` voi async `main()`.
- [x] Flow khoi tao:
- [x] - load env
- [x] - load config (`control_config.yaml`)
- [x] - init repository/runtime dependencies
- [x] - init optional TelegramNotifier
- [x] - start runtime
- [x] - wait SIGTERM/SIGINT
- [x] - graceful shutdown

### 3.2 Env and config validation

- [x] Validate env bat buoc cho runtime va Telegram.
- [x] Neu thieu Telegram env thi log warning va chay runtime khong notifier (neu policy cho phep).
- [x] Dam bao summary interval parse an toan (fallback default 3600).

### 3.3 Entrypoint smoke test

- [ ] Chay local command headless (paper mode) de verify process startup/shutdown.
- [ ] Verify logs co startup banner + shutdown banner ro rang.

Exit criteria Phase 3:

- [ ] Co entrypoint headless co the chay doc lap tren server ma khong can GUI process.

## Phase 4 - Containerization cho ARM EC2

### 4.1 Dockerfile.wcopy

- [x] Tao `Dockerfile.wcopy` tu base image Python 3.12 slim.
- [x] Copy dependencies + source can thiet de build image nhe.
- [x] Set default CMD chay headless module.

### 4.2 Build ARM image

- [ ] Verify build local qua `docker buildx` cho `linux/arm64`.
- [ ] Verify container start duoc voi env file mock.

### 4.3 Runtime container checks

- [x] Verify restart policy se duoc set tai deploy step (`--restart unless-stopped`).
- [ ] Verify container logs hien startup va khong crash loop.

Exit criteria Phase 4:

- [ ] Image `wcopy:latest` chay on dinh tren ARM va pass smoke checks.

## Phase 5 - EC2 deploy script

### 5.1 Implement deploy_wcopy.sh

- [x] Tao `scripts/deploy_wcopy.sh` voi `set -e`.
- [x] Steps:
- [x] - docker load image artifact
- [x] - stop/remove container cu neu co
- [x] - run container moi voi `--env-file` + `--restart unless-stopped`
- [x] - image prune can thiet

### 5.2 Hardening deploy script

- [x] Add checks:
- [x] - fail neu `.env` khong ton tai
- [x] - fail neu container khong len `running` sau deploy timeout
- [x] In ro deployment metadata (image id, started_at).

### 5.3 Manual dry-run tren EC2

- [ ] Chay script thu cong 1 lan tren EC2 de xac nhan idempotent.
- [ ] Re-run script lan 2 de verify zero-downtime hop ly va khong leak container cu.

Exit criteria Phase 5:

- [ ] Deploy script co the goi lap lai an toan va always converges vao 1 container `wcopy` dang chay.

## Phase 6 - GitHub Actions CI/CD workflow

### 6.1 Workflow scaffold

- [x] Tao `.github/workflows/deploy-wcopy.yml`.
- [x] Trigger:
- [x] - push branch `main`
- [x] - path filter cho wallet copy/deploy files lien quan.

### 6.2 Build + artifact transfer

- [x] Build image `linux/arm64`.
- [x] Export image thanh tar.gz artifact.
- [x] SCP artifact len EC2 qua SSH key tu GitHub Secrets.

### 6.3 Remote deploy + verify

- [x] SSH vao EC2 va goi `scripts/deploy_wcopy.sh`.
- [x] Verify `docker ps` co container `wcopy` status up.
- [x] Fail workflow neu verify khong dat.

### 6.4 Secrets and docs

- [ ] Confirm GitHub Secrets da set:
- [ ] - `EC2_HOST`
- [ ] - `EC2_SSH_KEY`
- [x] Document ro cach rotate key va host change procedure.

Exit criteria Phase 6:

- [ ] Push code len main se trigger deploy tu dong thanh cong end-to-end.

## Phase 7 - One-time EC2 setup + runbook

- [ ] Launch EC2 `t4g.nano` Amazon Linux 2023 (ARM).
- [ ] Cai Docker + enable service on boot.
- [ ] Tao thu muc runtime (vi du `~/wcopy`) va upload `.env` voi permission `chmod 600`.
- [ ] Dat Security Group chi mo SSH cho IP duoc phep.
- [ ] Gan Elastic IP va verify SSH from GitHub runner.
- [ ] Chot chi tiet logging/monitor toi thieu (docker logs + Telegram summary).

Exit criteria Phase 7:

- [ ] EC2 environment san sang nhan deploy tu GitHub Actions ma khong can thao tac thu cong moi lan.

## Phase 8 - Verification va acceptance tests

### 8.1 Functional verification

- [ ] Tao synthetic signal event -> Telegram nhan dung format `SIGNAL`.
- [ ] Tao synthetic trade open event -> Telegram nhan `TRADE`.
- [ ] Tao synthetic runtime error -> Telegram nhan `ERROR`.
- [ ] Cho summary interval tick -> Telegram nhan summary day du metrics.

### 8.2 Reliability verification

- [ ] Restart container thu cong -> container len lai tu dong.
- [ ] Reboot EC2 -> container tu dong khoi dong lai.
- [ ] Tam thoi block internet -> runtime khong crash, notifier recover khi co mang lai.

### 8.3 Resource verification (t4g.nano)

- [ ] Theo doi memory/cpu trong 24h.
- [ ] Xac nhan khong OOM kill.
- [ ] Neu memory margin qua thap, document trigger condition de nang cap `t4g.micro`.

Exit criteria Phase 8:

- [ ] Deploy dat tieu chi on dinh va monitoring dung nhu design.

## Phase 9 - Rollout va rollback

### 9.1 Rollout strategy

- [ ] Day phien ban dau o che do giam sat chat (24h dau).
- [ ] Theo doi Telegram errors + summary quality.
- [ ] Sau 24h on dinh moi xem la production-ready.

### 9.2 Rollback strategy

- [x] Luu image tag truoc deploy de co the quay lai.
- [x] Them lenh rollback nhanh trong runbook:
- [x] - stop current
- [x] - run lai previous known-good image
- [x] - verify `docker ps` + Telegram heartbeat

Exit criteria Phase 9:

- [ ] Co quy trinh rollback duoc test toi thieu 1 lan.

## Checklist secrets va config

- [ ] EC2 `.env` co day du:
- [ ] - Polymarket keys
- [ ] - Dune key
- [ ] - Telegram bot token/chat id
- [ ] - Cac env hien co cua WCOPY runtime
- [ ] `.env` khong bi commit len git.
- [ ] Permission `.env` la 600.

## Checklist command verify nhanh sau moi deploy

- [ ] `docker ps --filter name=wcopy`
- [ ] `docker logs --tail 200 wcopy`
- [ ] Verify Telegram nhan it nhat 1 thong diep startup/signal test.
- [ ] Verify summary thong ke sau 1 chu ky interval.

## Ghi chu implementation

- [x] Uu tien giu runtime core don gian: notifier la optional integration, tuyet doi khong lam stop luong giao dich khi Telegram fail.
- [x] Khong mo rong scope sang remote command bot, dashboard web, ECS/K8s.
- [ ] Neu can toi uu tiep, xem xet tach summary aggregator thanh module rieng sau khi MVP deploy on dinh.
