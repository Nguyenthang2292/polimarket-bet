# Option A - Tab TP Position (Live Polymarket)

**Ngay:** 2026-04-07  
**Trang thai:** Design Confirmed (chua implement)  
**Muc tieu:** Them 1 tab moi ben canh `CTRL`, `SIG`, `PIPE`, `PAPER` de tu dong take-profit theo **tung position dang mo** tren Live Polymarket.

---

## 1) Understanding Summary

- Xay tab moi (tam goi `TP`) de quan ly Auto Take Profit theo **position-level**, khong dung account-level PnL.
- Scan tat ca position dang mo cua wallet tren Polymarket (bao gom ca lenh mo thu cong ngoai bot).
- Cong thuc trigger theo giao dien Polymarket: **`CURRENT / COST`**.
- Khi dat nguong `x%` thi close **100% size** bang lenh market-like de chot loi.
- Chay tren **Live Polymarket that**.
- Mac dinh: `target = 10%`, `slippage = 2%` (co the config tren GUI), `scan interval = 5s`.
- Neu close that bai phai auto retry.
- Cac cai dat cua tab TP phai duoc persist qua restart.

---

## 2) Assumptions

1. "Vuot qua x%" duoc hieu la:
   - `pnl_pct = (CURRENT / COST - 1) * 100`
   - Trigger khi `pnl_pct >= target_pct`.
2. "Close market" duoc trien khai bang lenh FOK (Fill-or-Kill) co gioi han slippage. Khong fallback sang FAK de tranh partial fill lam phuc tap cost tracking.
3. `cost_usdc` duoc tinh theo **Rolling Notional**:
   - `avg_entry_price = sum(buy_qty_i * fill_price_i) / sum(buy_qty_i)`
   - `cost_usdc = net_qty * avg_entry_price`
   - Chi tinh tren buy side; khong recalculate khi ban mot phan.
4. Position source khong duoc dua vao Dynamo `positions` table vi table nay co the thieu position mo thu cong; phai dua vao du lieu wallet/CLOB.
5. Chi hoat dong khi `paper_mode = False`. Neu dang Paper mode thi service TP position bi disable.
6. Neu `dry_run = True` thi tab van hoat dong UI, nhung close executor khong gui lenh that (safe mode).

---

## 3) Non-goals

- Khong sua logic martingale.
- Khong thay doi quy trinh signal generation.
- Khong dong bo lich su PnL day du theo ke toan thue; chi can du de trigger TP on-the-fly.
- Khong thay doi tab `CTRL`/`SIG` ngoai viec bo trung lap UI TP hien tai (neu chon migration day du).

---

## 4) Decision Log

1. **Chon Option A (tab rieng)**  
   - Alternatives:
     - Giu TP trong `CTRL`/`SIG`.
     - Lam service backend khong co tab rieng.
   - Ly do chon:
     - UX ro rang, tranh trung lap.
     - Dung requirement "them 1 tab moi ben canh CTRL, SIG...".

2. **Trigger theo position-level `CURRENT / COST`**  
   - Alternative: account balance TP (hien tai).
   - Ly do chon: khop chinh xac requirement va anh Polymarket.

3. **Close 100% bang market-like order co slippage cap**  
   - Alternative: limit exact price.
   - Ly do chon: dat yeu cau "market de take profit" nhung van co guard ve gia.

4. **Scan 5s + retry tu dong**  
   - Alternative: scan 30s.
   - Ly do chon: user da chot 5s.

5. **Persist config qua `control_config.yaml`**  
   - Alternative: env-only.
   - Ly do chon: user da chot "co persist".

---

## 5) Gap so voi hien trang

Hien tai codebase co:

- `TakeProfitMonitor` trong [src/execution/take_profit_monitor.py](C:\Users\Admin\Desktop\i-ching\polimarket-bet\src\execution\take_profit_monitor.py):
  - Theo doi account-level balance.
  - Trigger `cancel_all()` open orders.
  - Khong close theo tung position.
- UI TP dang nam trong:
  - [src/gui/panels/control.py](C:\Users\Admin\Desktop\i-ching\polimarket-bet\src\gui\panels\control.py)
  - [src/gui/panels/manual_signal.py](C:\Users\Admin\Desktop\i-ching\polimarket-bet\src\gui\panels\manual_signal.py)
- Chua co tab rieng cho TP position-level.

=> Can bo sung 1 stack moi cho TP theo position, va deprecate TP account-level trong UI.

---

## 6) Cong thuc TP Position (theo Polymarket UI)

### 6.1 Cost basis - Rolling Notional

Voi moi `token_id`, tu lich su fills:

```
total_buy_qty      = sum(fill.qty      for fill in fills if fill.side == BUY)
total_buy_notional = sum(fill.qty * fill.price for fill in fills if fill.side == BUY)

avg_entry_price = total_buy_notional / total_buy_qty   # gia mua binh quan
net_qty         = total_buy_qty - total_sell_qty
cost_usdc       = net_qty * avg_entry_price
```

Tinh chat:
- `avg_entry_price` **khong thay doi** khi ban mot phan (rolling, khong recalculate).
- Chi cap nhat khi co buy moi (avg_entry_price duoc weight lai theo lot moi).
- Don gian, deterministic, khong phu thuoc state tam.

### 6.2 PnL va Trigger

- `current_usdc`: lay tu orderbook best-bid * net_qty (phia ban).
- `pnl_abs_usdc = current_usdc - cost_usdc`
- `pnl_pct = (current_usdc / cost_usdc - 1) * 100`

Trigger:

- `if pnl_pct >= target_pct`: close 100%.

Guard:

- Neu `cost_usdc <= 0` hoac `total_buy_qty == 0` => skip.
- Neu position la "dust" (net_qty duoi epsilon) => skip de tranh spam order.
- Neu quote stale (tuoi > 10s) => skip, log ly do.

---

## 7) Kien truc de xuat (Option A)

```mermaid
flowchart LR
  A["TP Tab (GUI)"] --> B["TPPositionController"]
  B --> C["PositionTPService (5s loop)"]
  C --> D["WalletPositionProvider"]
  C --> E["MarketQuoteProvider"]
  C --> F["MarketCloseExecutor"]
  F --> G["Polymarket CLOB (live)"]
  C --> H["AppEventBus LOG/STATUS"]
  H --> A
  C --> I["tp_cancelling Event"]
  I --> J["LiveTradingRuntime.run_cycle() skip while closing"]
```

### 7.1 Thanh phan chinh

1. `TPPositionController`
   - Nhan input tu tab TP.
   - Validate config va push vao service.
   - Start/Stop engine.

2. `PositionTPService`
   - Background loop 5s.
   - Lay danh sach position dang mo cua wallet.
   - Tinh `CURRENT/COST` theo Rolling Notional.
   - Trigger close + retry.
   - Publish status vao GUI.
   - Quan ly `tp_cancelling: dict[token_id, bool]` de tranh race.

3. `WalletPositionProvider`
   - Lay tat ca position mo cua wallet (bao gom ca manual).
   - Khong phu thuoc vao Dynamo open positions.
   - Cache fill history, chi fetch incremental tu `last_seen_trade_id`.
   - Batch quote fetch cho tat ca tokens trong 1 request (tranh rate limit).

4. `MarketCloseExecutor`
   - Dat lenh close 100% size bang FOK.
   - Slippage cap tu `ref_price` orderbook.
   - Retry FOK toi da `max_retries` lan (FOK fail = no fill, safe to retry).

5. `TPPositionStateStore`
   - Persist config va metadata can thiet.

### 7.2 Race condition voi LiveTradingRuntime

`tp_cancelling[token_id]` la shared flag (protected by lock) giua `PositionTPService` va `LiveTradingRuntime`:

```
# PositionTPService - truoc khi close:
tp_cancelling[token_id] = True
submit FOK close order
on CLOSED / FAILED-after-max-retries:
    tp_cancelling[token_id] = False

# LiveTradingRuntime.run_cycle():
for token_id in pending_signals:
    if tp_cancelling.get(token_id):
        skip  # TP dang xu ly, khong dat them lenh
```

Neu `dry_run = True`: flag van duoc set nhung `MarketCloseExecutor` khong gui lenh that.

---

## 8) GUI Tab TP - thiet ke chi tiet

### 8.1 Vi tri tab

- Them panel moi vao sidebar:
  - `PANELS` trong [src/gui/app.py](C:\Users\Admin\Desktop\i-ching\polimarket-bet\src\gui\app.py)
  - label de xuat: `TP`

### 8.2 Cac control chinh

1. Toggle `Enable Auto TP`.
2. Input `Target %` (default 10.0).
3. Input `Slippage %` (default 2.0).
4. Input `Scan interval (s)` (default 5, min 1).
5. Retry settings:
   - `Retry max` (default 3).
   - `Retry backoff (s)` (default 1.0, linear/exponential tuy chot khi implement).
6. Buttons:
   - `Start` / `Stop` engine.
   - `Apply` (save config).

### 8.3 Bang positions

Columns de xuat:

- `Market`
- `Outcome`
- `Qty`
- `Avg Entry` (avg_entry_price tinh tu Rolling Notional)
- `Cost (USDC)`
- `Current (USDC)` (highlight vang neu quote stale)
- `Quote Age (s)` (do tuoi cua quote; hien thi do hoac cam neu > 10s)
- `PnL (USDC)`
- `PnL %`
- `Threshold`
- `Will Trigger` (YES/NO/STALE)
- `Last Action` (NONE/CLOSING/CLOSED/FAILED)
- `Last Error`
- `Updated At`

Ghi chu: `Will Trigger = STALE` khi quote qua cu (> 10s), thay vi hien thi YES/NO sai.

### 8.4 Log/Status

- Khu log rieng trong tab TP:
  - Trigger detect
  - Order submit (ghi ro token_id, qty, price_limit)
  - Fill/Fail
  - Retry (lan thu may, backoff bao nhieu giay)
  - Skip ly do: STALE_QUOTE / COST_ZERO / DUST / PAPER_MODE / DRY_RUN / TP_CANCELLING
  - DRY RUN: log ro "DRY RUN - lenh khong duoc gui"

---

## 9) Data source cho "all open wallet positions"

De dat dung requirement "bao gom position mo thu cong", provider khong duoc chi doc Dynamo.

### 9.1 Nguon du lieu de xuat

1. **Primary**: CLOB/user trades + order states (qua SDK/client) de reconstruct net position theo `token_id`.
2. **Quote**: orderbook/best bid-ask de tinh current value theo thoi gian thuc.
3. **Market metadata**: Gamma API de map token -> market question/outcome.

### 9.2 Rule xac dinh open position

- Gom theo `token_id`:
  - `net_qty = total_buy_qty - total_sell_qty`
- `open` neu `net_qty > epsilon` (e.g. 0.01 shares).
- `cost_usdc` tinh theo **Rolling Notional** (xem Section 6.1).

### 9.3 Cache va Rate Limiting

- `WalletPositionProvider` duy tri cache fill history noi bo.
- Moi lan scan: chi fetch fills moi tu `last_seen_trade_id` (incremental).
- Quote fetch: gom tat ca `token_id` cua open positions, goi **1 batch request** thay vi N request rieng le.
- Neu batch quote API khong ho tro: gioi han toi da 10 tokens/request, queue phan con lai sang scan ke tiep.
- Neu API timeout: giu quote cu tu cache, danh dau stale, khong trigger TP cho position do.

---

## 10) Market close 100% + slippage

### 10.1 Nguyen tac

- Close full size `qty_to_close = net_qty`.
- Huong lenh close la huong nguoc voi vi the hien tai.
- Dat lenh market-like voi gioi han slippage:
  - Lay `ref_price` tu orderbook.
  - Tinh gia chap nhan toi da/ toi thieu theo `slippage_pct`.

### 10.2 SDK/CLOB

- SDK da co `create_market_order(...)` (xac nhan bang introspection).
- `MarketOrderArgs.order_type` ho tro `FOK`/`FAK`/`GTC`/`GTD`.
- **Chi dung `FOK`**. FOK fail = khong co fill nao → an toan retry nguyen xi.
- Khong fallback sang `FAK`: partial fill tu FAK lam phuc tap `cost_usdc` tracking (phai recalculate rolling notional cho phan chua fill).

### 10.3 Retry

- Mac dinh:
  - `max_retries = 3`
  - backoff: `1s, 2s, 3s` (hoac exponential)
- Khi fail:
  - cap nhat `Last Action = FAILED`
  - ghi `Last Error`
  - tiep tuc vong scan sau.

---

## 11) Persist config (GUI)

Cap nhat [src/gui/models/config_store.py](C:\Users\Admin\Desktop\i-ching\polimarket-bet\src\gui\models\config_store.py) voi key moi:

- `tp_pos_enabled: bool` (default `false`)
- `tp_pos_target_pct: float` (default `10.0`)
- `tp_pos_slippage_pct: float` (default `2.0`)
- `tp_pos_scan_interval_sec: int` (default `5`)
- `tp_pos_retry_max: int` (default `3`)
- `tp_pos_retry_backoff_sec: float` (default `1.0`)

Cap nhat `ControlProxy` de load/save cac key nay va expose API cho tab TP moi.

---

## 12) File-level design map

## 12.1 Tao moi

1. [src/gui/panels/take_profit_positions.py](C:\Users\Admin\Desktop\i-ching\polimarket-bet\src\gui\panels\take_profit_positions.py)
   - UI tab TP.
2. [src/execution/position_take_profit_service.py](C:\Users\Admin\Desktop\i-ching\polimarket-bet\src\execution\position_take_profit_service.py)
   - Engine scan + trigger + retry.
3. [src/execution/wallet_position_provider.py](C:\Users\Admin\Desktop\i-ching\polimarket-bet\src\execution\wallet_position_provider.py)
   - Build position snapshot from wallet/CLOB.
4. [src/execution/market_close_executor.py](C:\Users\Admin\Desktop\i-ching\polimarket-bet\src\execution\market_close_executor.py)
   - Submit market-like close order.

## 12.2 Sua file hien tai

1. [src/gui/app.py](C:\Users\Admin\Desktop\i-ching\polimarket-bet\src\gui\app.py)
   - Them panel `tp`.
2. [src/gui/__main__.py](C:\Users\Admin\Desktop\i-ching\polimarket-bet\src\gui\__main__.py)
   - Wiring service/panel.
3. [src/gui/models/control_proxy.py](C:\Users\Admin\Desktop\i-ching\polimarket-bet\src\gui\models\control_proxy.py)
   - Them get/set config TP position.
4. [src/gui/models/config_store.py](C:\Users\Admin\Desktop\i-ching\polimarket-bet\src\gui\models\config_store.py)
   - Persist keys moi.
5. [src/execution/clob_client.py](C:\Users\Admin\Desktop\i-ching\polimarket-bet\src\execution\clob_client.py)
   - Bo sung helper submit market order (neu chua co).
6. [src/live_trading/runtime.py](C:\Users\Admin\Desktop\i-ching\polimarket-bet\src\live_trading\runtime.py)
   - Tai su dung `tp_cancelling` event de tranh race khi close dang chay.

## 12.3 Deprecation UI cu

- TP section trong `CTRL` va `SIG` se **REMOVE HOAN TOAN**.
- Ly do: giu lai (du read-only) gay nham lan giua 2 logic TP (account-level vs position-level).
- Neu can rollback: dung git revert, khong giu code dead.

---

## 13) Event bus contracts (de xuat)

1. `TP_POSITIONS_UPDATED`
   - payload: danh sach position + metrics.
2. `TP_POSITION_TRIGGERED`
   - payload: position_id/token_id, pnl_pct, target_pct.
3. `TP_POSITION_CLOSE_RESULT`
   - payload: success/fail, retries, error, order_id/fill.
4. `TP_ENGINE_STATUS`
   - payload: running/stopped, reason.
5. `LOG_LINE`
   - scope `take_profit_position`.

---

## 14) Reliability, Safety, Security

1. Chi cho phep active khi:
   - `paper_mode = False`
   - Credentials CLOB day du.
2. Neu `dry_run = True`:
   - Khong gui lenh that, log ro "DRY RUN".
   - `tp_cancelling` van duoc set/clear binh thuong (test duoc logic lock).
3. Anti-duplicate per position:
   - `tp_cancelling[token_id] = True` khi dang close.
   - `LiveTradingRuntime` skip token do trong `run_cycle()`.
   - Clear flag khi CLOSED hoac FAILED-after-max-retries.
4. Quote stale guard:
   - Bo qua trigger neu quote qua cu (> 10s).
   - Hien thi `STALE` tren cot `Will Trigger` trong bang positions.
   - Log skip voi ly do `STALE_QUOTE`.
5. Khong close neu position dang resolve/locked (neu detect duoc trang thai khong giao dich duoc).
6. Rolling Notional invariant: neu `total_buy_qty == 0` thi skip (tranh division by zero).

---

## 15) Testing strategy

1. Unit tests:
   - Rolling Notional: tinh `cost_usdc` dung voi lich su buy da xen ke sell.
   - Cong thuc `pnl_pct = (current / cost - 1) * 100`.
   - Trigger threshold (>= vs >).
   - Slippage clamp (gia limit = ref_price * (1 - slippage_pct)).
   - FOK retry: fail 1, fail 2, success 3 → CLOSED; fail 3 → FAILED.
   - `total_buy_qty == 0`: skip, khong panic.
   - Stale quote guard: quote tuoi > 10s → skip, `Will Trigger = STALE`.
2. Integration tests:
   - Mock CLOB success/fail.
   - Position provider co manual positions (khong co trong Dynamo).
   - Incremental fetch: lan 2 chi lay fills moi tu `last_seen_trade_id`.
   - Dry-run: `MarketCloseExecutor` khong goi SDK, log "DRY RUN".
3. Concurrency tests:
   - `tp_cancelling` duoc set truoc khi order, clear sau khi xong.
   - `LiveTradingRuntime` skip token dang bi flag.
   - Khong deadlock khi TP service start/stop nhanh.
4. GUI tests:
   - Persist/load config dung.
   - Start/stop engine.
   - Render bang positions dung tat ca field (bao gom Quote Age, Avg Entry).
   - `Will Trigger = STALE` khi quote cu.
5. Regression:
   - Khong anh huong `CTRL`, `SIG`, `PIPE`, `PAPER` flow hien co.
   - `TakeProfitMonitor` (account-level cu) khong bi anh huong.

---

## 16) Acceptance Criteria

1. Co tab moi `TP` tren sidebar.
2. Tab TP scan live wallet positions moi 5s.
3. Tinh PnL theo `CURRENT/COST` dung voi giao dien Polymarket.
4. Neu `pnl_pct >= target_pct`, he thong close 100% position bang market-like order.
5. Slippage default 2% va config duoc tren GUI.
6. Target default 10% va config duoc tren GUI.
7. Auto retry khi close fail.
8. Config TP duoc persist sau restart.
9. Position mo thu cong ngoai bot van duoc detect va xu ly.

---

## 17) Rollout Plan (khuyen nghi)

1. Phase 1: Them tab TP + config persist + mock service (khong order that).
2. Phase 2: Tich hop position provider + quote provider live.
3. Phase 3: Bat close executor (dry-run truoc, sau do live).
4. Phase 4: Remove TP UI cu trong `CTRL`/`SIG`, chot migration.
5. Phase 5: Soak test live voi target cao + size nho truoc khi dung chinh.

---

## 18) Mo rong sau (khong thuoc scope hien tai)

- TP theo nhieu muc (partial TP 50% + trailing).
- Cooldown per market sau khi close.
- Blacklist market khong auto close.
- Telegram/Slack alert khi TP trigger.
