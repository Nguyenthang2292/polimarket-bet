# WCOPY Telegram Summary — Balance + Top Wallets + 15min Interval — Design

Ngày tạo: 2026-04-20  
Nguồn yêu cầu: brainstorming session 2026-04-20  
Trạng thái: **DESIGNED — chờ implementation**

---

## 1. Understanding Summary

| # | Điểm |
|---|------|
| 1 | **Đang build**: Bổ sung 2 thông tin vào Telegram periodic summary hiện có |
| 2 | **Tại sao**: Monitoring tốt hơn — biết balance on-chain thực tế và wallet nào score cao nhất |
| 3 | **Scope**: Chỉ thay đổi `_publish_periodic_summary()` và `TelegramNotifier.format_periodic_summary()` |
| 4 | **Balance**: On-chain USDC fetch via `BalanceFetcher`, retry 1 lần nếu fail, fallback `N/A` |
| 5 | **Top 3 wallets**: `is_tracked=TRUE`, sort by `score` desc, hiển thị score + win% + roi30d + total_trades + last_active_at |
| 6 | **Interval**: Đổi từ 60 phút → **15 phút** (`TELEGRAM_SUMMARY_INTERVAL_SEC=900`) |
| 7 | **Non-goal**: Không thêm Telegram command, không push notification riêng |

---

## 2. Assumptions

| ID | Assumption |
|----|-----------|
| A1 | `_publish_periodic_summary()` đổi thành `async` — `_telegram_summary_loop` gọi bằng `await` |
| A2 | Retry 1 lần đã built-in trong `BalanceFetcher(max_retries_per_rpc=1)` — không cần logic mới |
| A3 | `last_active_at` format: relative time `"2h ago"`, `"14m ago"`, `"just now"` |
| A4 | Nếu không có wallet is_tracked=TRUE → bỏ section Top wallets hoàn toàn |
| A5 | `_our_funder_address` được lưu thêm vào `WalletCopyRuntime.__init__` (tương tự cách DecisionEngine làm) |
| A6 | Balance và top wallets được fetch mỗi summary tick, không cache |

---

## 3. Decision Log

| # | Quyết định | Alternatives | Lý do |
|---|-----------|-------------|-------|
| D-01 | **Option A**: `_publish_periodic_summary` → async, fetch inline | Option B: fetch ngoài loop, pass params | Method đã có I/O (gọi repo), async là tự nhiên; tự chứa data cần thiết |
| D-02 | **On-chain balance** (BalanceFetcher) | `capital_current` từ SessionManager | Real-time, chính xác; `capital_current` đã được xác nhận drift theo thời gian |
| D-03 | **Retry 1 lần** rồi fallback N/A | Bỏ field / không retry | Tăng chance thành công, BalanceFetcher đã có built-in retry |
| D-04 | **Full format** cho wallets | Compact / Medium | User chọn C — cần đủ context để đánh giá wallet |
| D-05 | **Relative time** cho `last_active_at` | ISO timestamp / hours number | Dễ đọc nhanh trong Telegram |
| D-06 | **15 phút** thay vì 60 phút | Giữ 60 phút | Monitoring sát hơn; balance và wallet score thay đổi thường xuyên; t4g.nano đủ sức 4 summary/giờ |

---

## 4. Target Message Format

```
ℹ️ [INFO] WCOPY Summary - 2026-04-20 03:38 UTC

Tracked wallets: 50
Signals (1h): 0
Trades (1h): 0 | PnL: $+0.00
Open positions: 0
Errors (1h): 0
Uptime: 2h02m

💰 Balance: $10.23 USDC

🏆 Top tracked wallets:
1. 0xABCD...ef12  score=94.2  win=72%  roi30d=+18.5%
   Trades: 143 | Last: 2h ago
2. 0xEF01...5678  score=91.7  win=68%  roi30d=+14.2%
   Trades: 98 | Last: 5h ago
3. 0x2345...9ABC  score=88.3  win=65%  roi30d=+11.0%
   Trades: 76 | Last: 1d ago
```

Khi balance fetch thất bại:
```
💰 Balance: N/A
```

Khi không có tracked wallets:
```
(section Top tracked wallets bị bỏ hoàn toàn)
```

---

## 5. Architecture & Data Flow

```
_telegram_summary_loop (async)
  │
  └─ await _publish_periodic_summary()       ← ĐỔI THÀNH async
       │
       ├─ [NEW] our_balance = await _fetch_our_balance()
       │    └─ self._balance_fetcher.get_usdc_balance(self._our_funder_address)
       │         retry 1x built-in → None nếu fail
       │
       ├─ [NEW] top_wallets = _get_top_tracked_wallets(n=3)
       │    └─ self._repo.list_all_wallet_profiles()
       │         → filter is_tracked="TRUE"
       │         → sort by .score descending
       │         → take first 3
       │
       └─ TelegramNotifier.format_periodic_summary(
              tracked_wallets=...,    # existing
              signals_1h=...,         # existing
              trades_1h=...,          # existing
              pnl_1h=...,             # existing
              open_positions=...,     # existing
              errors_1h=...,          # existing
              uptime=...,             # existing
              generated_at=...,       # existing
              our_balance_usdc=our_balance,   # NEW: float | None
              top_wallets=top_wallets,         # NEW: list[WalletProfile]
          )
```

---

## 6. Module Design

### 6.1 MODIFY: `src/btc_auto/wallet_copy/runtime.py`

#### `WalletCopyRuntime.__init__()` — thêm `_our_funder_address`

```python
# Sau dòng tạo self._balance_fetcher:
self._our_funder_address: str = str(
    getattr(settings, "polymarket_funder_address", "") or ""
).strip()
```

#### `_telegram_summary_loop()` — thêm `await`

```python
async def _telegram_summary_loop(self) -> None:
    while not self._stopping:
        await asyncio.sleep(self._telegram_summary_interval_sec)
        if self._stopping:
            break
        try:
            await self._publish_periodic_summary()    # ← THÊM await
        except Exception:
            LOGGER.warning("wallet_copy_periodic_summary_failed", exc_info=True)
```

#### `_publish_periodic_summary()` — đổi thành async, thêm fetch

```python
async def _publish_periodic_summary(self) -> None:      # ← async
    notifier = self._telegram_notifier
    if notifier is None:
        return
    now = datetime.now(timezone.utc)
    self._trim_summary_windows(now)

    # NEW: fetch on-chain balance
    our_balance = await self._fetch_our_balance()

    # NEW: get top wallets
    top_wallets = self._get_top_tracked_wallets(n=3)

    message = TelegramNotifier.format_periodic_summary(
        tracked_wallets=self._count_tracked_wallets(),
        signals_1h=len(self._telegram_signal_events),
        trades_1h=len(self._telegram_trade_events),
        pnl_1h=sum(value for _, value in self._telegram_trade_pnl_events),
        open_positions=1 if self._has_active_position() else 0,
        errors_1h=len(self._telegram_error_events),
        uptime=self._format_uptime(now),
        generated_at=now,
        our_balance_usdc=our_balance,       # NEW
        top_wallets=top_wallets,             # NEW
    )
    notifier.send_async(message, level="info")
```

#### `_fetch_our_balance()` — NEW helper

```python
async def _fetch_our_balance(self) -> float | None:
    if not self._our_funder_address:
        return None
    try:
        return await self._balance_fetcher.get_usdc_balance(self._our_funder_address)
    except Exception:
        LOGGER.warning("wallet_copy_summary_balance_fetch_failed", exc_info=True)
        return None
```

#### `_get_top_tracked_wallets()` — NEW helper

```python
def _get_top_tracked_wallets(self, *, n: int = 3) -> list:
    try:
        profiles = self._repo.list_all_wallet_profiles()
    except Exception:
        return []
    tracked = [p for p in profiles if str(getattr(p, "is_tracked", "")).upper() == "TRUE"]
    tracked.sort(key=lambda p: float(getattr(p, "score", 0.0) or 0.0), reverse=True)
    return tracked[:n]
```

#### `_format_relative_time()` — NEW static helper

```python
@staticmethod
def _format_relative_time(dt: datetime, now: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    elapsed_sec = max((now - dt).total_seconds(), 0)
    if elapsed_sec < 60:
        return "just now"
    if elapsed_sec < 3600:
        return f"{int(elapsed_sec // 60)}m ago"
    if elapsed_sec < 86400:
        return f"{int(elapsed_sec // 3600)}h ago"
    return f"{int(elapsed_sec // 86400)}d ago"
```

---

### 6.2 MODIFY: `src/notifications/telegram.py` (hoặc file chứa `TelegramNotifier`)

#### `format_periodic_summary()` — thêm 2 params mới

```python
@staticmethod
def format_periodic_summary(
    *,
    tracked_wallets: int,
    signals_1h: int,
    trades_1h: int,
    pnl_1h: float,
    open_positions: int,
    errors_1h: int,
    uptime: str,
    generated_at: datetime,
    our_balance_usdc: float | None = None,      # NEW — default None để backward compat
    top_wallets: list | None = None,             # NEW — default None
) -> str:
    ...
    # Balance section
    if our_balance_usdc is not None:
        balance_str = f"${our_balance_usdc:,.2f} USDC"
    else:
        balance_str = "N/A"
    
    # Top wallets section
    wallet_lines = []
    for i, profile in enumerate(top_wallets or [], start=1):
        addr = str(profile.address)
        short_addr = f"{addr[:6]}...{addr[-4:]}" if len(addr) > 10 else addr
        score = float(getattr(profile, "score", 0.0) or 0.0)
        win_rate = float(getattr(profile, "win_rate", 0.0) or 0.0)
        roi_30d = float(getattr(profile, "roi_30d", 0.0) or 0.0)
        total_trades = int(getattr(profile, "total_trades", 0) or 0)
        last_active = getattr(profile, "last_active_at", None)
        last_str = _format_relative_time(last_active, generated_at) if last_active else "unknown"
        
        wallet_lines.append(
            f"{i}. {short_addr}  score={score:.1f}  win={win_rate:.0f}%  roi30d={roi_30d:+.1f}%\n"
            f"   Trades: {total_trades} | Last: {last_str}"
        )
    
    # Build message
    lines = [
        f"ℹ️ [INFO] WCOPY Summary - {generated_at.strftime('%Y-%m-%d %H:%M')} UTC",
        "",
        f"Tracked wallets: {tracked_wallets}",
        f"Signals (1h): {signals_1h}",
        f"Trades (1h): {trades_1h} | PnL: ${pnl_1h:+.2f}",
        f"Open positions: {open_positions}",
        f"Errors (1h): {errors_1h}",
        f"Uptime: {uptime}",
        "",
        f"💰 Balance: {balance_str}",
    ]
    if wallet_lines:
        lines.append("")
        lines.append("🏆 Top tracked wallets:")
        lines.extend(wallet_lines)
    
    return "\n".join(lines)
```

**Lưu ý**: Params mới có `default=None` → backward compatible với tests hiện tại.

---

## 7. Error Handling Policy

| Scenario | Behavior |
|---------|---------|
| `BalanceFetcher` timeout/error sau 1 retry | `_fetch_our_balance()` return `None` → hiển thị `Balance: N/A` |
| `list_all_wallet_profiles()` raise | `_get_top_tracked_wallets()` return `[]` → bỏ section Top wallets |
| `format_periodic_summary()` raise | caught bởi `_telegram_summary_loop` → log WARNING, không crash runtime |
| `our_funder_address` empty | `_fetch_our_balance()` return `None` → `Balance: N/A` |

---

## 8. Re-deploy lên EC2

### Bước 0 — Cập nhật interval trên EC2 (không cần rebuild image)

Thay đổi `TELEGRAM_SUMMARY_INTERVAL_SEC` chỉ cần update file `.env` trên EC2 rồi restart container — **không cần build image mới**:

```bash
ssh -i tmp/wcopy-prod-deploy-*.pem ec2-user@52.74.171.52

# Cập nhật env file trên EC2
sed -i 's/TELEGRAM_SUMMARY_INTERVAL_SEC=.*/TELEGRAM_SUMMARY_INTERVAL_SEC=900/' ~/wcopy/.env

# Verify
grep TELEGRAM_SUMMARY_INTERVAL_SEC ~/wcopy/.env

# Restart container để nhận env mới
docker stop wcopy && docker rm wcopy
docker run -d --name wcopy --restart unless-stopped \
  --env-file ~/wcopy/.env \
  wcopy:latest

# Xác nhận env trong container
docker exec wcopy env | grep TELEGRAM_SUMMARY_INTERVAL_SEC
```

**Kết quả**: Container đọc `TELEGRAM_SUMMARY_INTERVAL_SEC=900` → summary mỗi 15 phút.

---

### Bước 1 — Chạy tests local

```bash
# Unit tests wallet_copy (bao gồm test summary mới)
pytest tests/btc_auto/wallet_copy/ -v

# Quick smoke để xác nhận import không bị broken
python -c "from src.btc_auto.wallet_copy import WalletCopyRuntime; print('OK')"
```

### Bước 2 — Commit & Push (tự động trigger CI/CD)

```bash
git add src/btc_auto/wallet_copy/runtime.py src/notifications/telegram.py
git commit -m "feat(wcopy): add on-chain balance and top wallets to Telegram summary"
git push origin main
```

Push lên `main` tự động trigger workflow `.github/workflows/deploy-wcopy.yml` vì các file thay đổi match path filter:
```yaml
paths:
  - "src/btc_auto/wallet_copy/**"
  - "src/notifications/**"
```

### Bước 3 — Theo dõi GitHub Actions

```
https://github.com/Nguyenthang2292/polimarket-bet/actions
```

Workflow sẽ:
1. Build ARM64 Docker image (`Dockerfile.wcopy`)
2. SCP image + `deploy_wcopy.sh` lên EC2 `52.74.171.52`
3. Stop container cũ → load image mới → `docker run --restart unless-stopped`
4. Verify container reach Running state trong 30s

### Bước 4 — Xác nhận trên EC2

```bash
# SSH vào EC2
ssh -i tmp/wcopy-prod-deploy-*.pem ec2-user@52.74.171.52

# Kiểm tra container running
docker ps | grep wcopy

# Xem startup logs
docker logs wcopy --tail 20 | grep -E 'headless_starting|startup_sync|ERROR'
```

### Bước 5 — Kiểm tra health message trực tiếp (tùy chọn)

Để verify nhanh mà không đợi 1 giờ, tạm thời set interval ngắn trong `.env` trên EC2:

```bash
# SSH vào EC2
ssh -i tmp/wcopy-prod-deploy-*.pem ec2-user@52.74.171.52

# Set interval 2 phút để test
docker stop wcopy && docker rm wcopy
docker run -d --name wcopy --restart unless-stopped \
  --env-file ~/wcopy/.env \
  -e TELEGRAM_SUMMARY_INTERVAL_SEC=120 \
  wcopy:latest

# Theo dõi logs
docker logs wcopy -f | grep -E 'telegram|periodic_summary|ERROR'
```

Sau khi verify message Telegram xuất hiện đúng format → restart với interval 3600:

```bash
docker stop wcopy && docker rm wcopy
docker run -d --name wcopy --restart unless-stopped \
  --env-file ~/wcopy/.env \
  wcopy:latest
```

---

## 9. Implementation TODO Checklist

### Phase A — `runtime.py`
- [ ] Thêm `self._our_funder_address` vào `__init__()`
- [ ] Đổi `_publish_periodic_summary` → `async def`
- [ ] Thêm `await` vào call site trong `_telegram_summary_loop`
- [ ] Thêm `await self._fetch_our_balance()` call
- [ ] Thêm `self._get_top_tracked_wallets(n=3)` call
- [ ] Implement `_fetch_our_balance()` helper
- [ ] Implement `_get_top_tracked_wallets()` helper
- [ ] Implement `_format_relative_time()` static helper

### Phase B — `src/notifications/telegram.py`
- [ ] Thêm params `our_balance_usdc: float | None = None` và `top_wallets: list | None = None`
- [ ] Implement balance section trong message template
- [ ] Implement top wallets section trong message template
- [ ] Verify backward compat (params có default → tests cũ không cần update)

### Phase C — Tests
- [ ] Test `_get_top_tracked_wallets()`: filter + sort + top-N
- [ ] Test `_format_relative_time()`: just now / minutes / hours / days
- [ ] Test `format_periodic_summary()` với balance=None, top_wallets=None (backward compat)
- [ ] Test `format_periodic_summary()` với balance có giá trị + top_wallets đầy đủ
- [ ] Test `_publish_periodic_summary()` với mock BalanceFetcher trả None

### Phase D — Deploy & Verify
- [ ] Chạy full test suite: `pytest tests/btc_auto/wallet_copy/ -v`
- [ ] Commit + push → verify CI/CD pass
- [ ] Xác nhận container running trên EC2
- [ ] Nhận health message với format mới trên Telegram
