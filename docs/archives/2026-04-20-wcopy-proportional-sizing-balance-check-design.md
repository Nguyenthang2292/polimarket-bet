# WCOPY Proportional Sizing + Real-Time Balance Check — Design

Ngày tạo: 2026-04-20  
Nguồn yêu cầu: brainstorming session 2026-04-20  
Trạng thái: **IMPLEMENTED — code + tests completed (local + EC2 acceptance verified)**
Implementation tracker: `docs/2026-04-20-wcopy-proportional-sizing-balance-check-implementation-todo.md`

---

## 1. Bối cảnh & Vấn đề hiện tại

### 1.1 Vấn đề sizing

`compute_copy_stake()` hiện tại:

```
raw_stake = source_stake × copy_ratio   (copy_ratio = 5–15% tuỳ wallet_score)
```

Kết quả: không phản ánh tỉ lệ vốn. Nếu ví nguồn bet $100 / bankroll $1000 = 10% vốn, còn ví mình chỉ có $10, ra lệnh phải là $1 — nhưng hiện tại công thức cho ra $100 × 0.10 = $10 (100% vốn mình, quá mức).

### 1.2 Vấn đề balance

`capital_current` trong `BTCSessionManager`:
- Khởi tạo từ `config.bankroll_usdc` (e.g., $300)
- Chỉ update qua `on_trade_result(pnl)` sau khi đóng lệnh
- **Không bao giờ fetch từ Polymarket thực tế**

Hậu quả: nếu ví thực chỉ còn $5 nhưng config là $300, runtime tính stake $15, gửi lệnh → Polymarket API từ chối ngầm, không có reason log trong hệ thống.

---

## 2. Mục tiêu thiết kế

| Mục tiêu | Cụ thể |
|----------|--------|
| Proportional sizing | `our_stake = (source_stake / source_bankroll) × our_bankroll` |
| Source balance | Fetch on-chain Polygon USDC ERC20 `balanceOf(source_wallet)` |
| Our balance | Fetch on-chain Polygon USDC ERC20 `balanceOf(our_funder_address)` |
| Safety check | Nếu `our_real_balance < computed_stake` → skip + log rõ lý do |
| Non-goal | Không cache, không min_balance guard, không max_stake_pct |
| Non-goal | Không thay đổi Telegram layer, session manager, exit logic |

---

## 3. Architecture Overview

```
WalletCopyRuntime
  └─ CopyTradeDecisionEngine
       ├─ BalanceFetcher (NEW)        ← fetch on-chain USDC balances
       └─ compute_copy_stake()        ← formula thay đổi: proportional
```

**Flow mới khi có signal:**

```
signal detected
  → decide_and_execute(event)
       ├─ fetch source_bankroll  = BalanceFetcher.get_usdc_balance(event.wallet_address)
       ├─ fetch our_bankroll     = BalanceFetcher.get_usdc_balance(funder_address)
       ├─ [FAIL] either None     → skip trade, log warning
       ├─ compute_copy_stake(source_stake, source_bankroll, our_bankroll, ...)
       ├─ [CHECK] our_bankroll < stake → skip trade, log warning
       └─ place_order(stake)
```

---

## 4. Module Design

### 4.1 NEW: `src/btc_auto/wallet_copy/balance_fetcher.py`

#### Trách nhiệm
Fetch USDC balance on-chain trên Polygon cho bất kỳ địa chỉ nào via JSON-RPC `eth_call`. Không yêu cầu authentication. Dùng `httpx` (đã có trong `requirements-wcopy.txt`).

#### Constants

| Constant | Giá trị | Ghi chú |
|----------|---------|---------|
| `USDC_CONTRACT` | `0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174` | USDC (PoS) trên Polygon |
| `USDC_DECIMALS` | `6` | USDC dùng 6 chữ số thập phân |
| `BALANCE_OF_SELECTOR` | `0x70a08231` | Keccak256 4-byte selector của `balanceOf(address)` |
| `DEFAULT_RPC_URL` | `https://polygon-rpc.com` | Public Polygon RPC, không cần API key |
| `DEFAULT_TIMEOUT_SEC` | `5.0` | Timeout mỗi RPC call |

#### Interface

```python
class BalanceFetcher:
    def __init__(
        self,
        *,
        polygon_rpc_url: str = "https://polygon-rpc.com",
        timeout_sec: float = 5.0,
    ) -> None: ...

    async def get_usdc_balance(self, wallet_address: str) -> float | None:
        """
        Fetch USDC balance (Polygon) cho wallet_address.
        Returns: float USDC (ví dụ 123.456789), hoặc None nếu fetch thất bại.
        Không raise — mọi exception đều được log + trả về None (best-effort).
        """
```

#### Encoding `balanceOf(address)`

```
calldata = BALANCE_OF_SELECTOR + address padded to 32 bytes (left-zero-padded)

Ví dụ:
address  = 0xAbCd1234...  (20 bytes)
calldata = 0x70a08231
           + 000000000000000000000000AbCd1234...  (12 zero bytes + 20 bytes address)
```

Trong Python:
```python
clean = wallet_address.lower().replace("0x", "")
padded = clean.zfill(64)   # 32 bytes = 64 hex chars, left-padded
data = f"0x70a08231{padded}"
```

#### JSON-RPC call

```python
payload = {
    "jsonrpc": "2.0",
    "method": "eth_call",
    "params": [{"to": USDC_CONTRACT, "data": data}, "latest"],
    "id": 1,
}
# POST to polygon_rpc_url via httpx
```

#### Decode result

RPC trả về `hex string` 32 bytes (64 hex chars):
```python
raw_int = int(hex_result, 16)           # parse hex → uint256
usdc_float = raw_int / 10**6            # USDC có 6 decimals
```

Edge cases:
- `"0x"` hoặc `""` → `int("0x", 16)` sẽ raise → catch → trả `0.0`
- `"0x0"` → `0.0` (ví trống, hợp lệ)
- RPC response có `"error"` key → raise `RuntimeError` → caught → trả `None`

#### Error handling policy

```
network timeout      → log WARNING "balance_fetcher_timeout"    → return None
HTTP non-200         → log WARNING "balance_fetcher_http_error"  → return None
RPC error response   → log WARNING "balance_fetcher_rpc_error"   → return None
decode error         → log WARNING "balance_fetcher_decode_error" → return None
invalid address      → log WARNING "balance_fetcher_invalid_addr" → return None
```

Mọi lỗi đều **không crash** và **không raise** ra ngoài. Caller luôn nhận `float | None`.

---

### 4.2 MODIFY: `src/btc_auto/wallet_copy/decision.py`

#### `compute_copy_stake()` — công thức mới

```python
def compute_copy_stake(
    *,
    source_stake: float,
    source_bankroll: float,   # NEW: on-chain balance của ví nguồn
    our_bankroll: float,      # CHANGED: real on-chain balance (không phải config)
    wallet_score: float,      # giữ để log, không còn ảnh hưởng formula
    config: WalletCopyConfig,
) -> float:
```

**Formula:**

```
position_pct = min(source_stake / source_bankroll, 1.0)
               ↑ capped ở 100% phòng source_stake > source_bankroll (data anomaly)

raw_stake    = position_pct × our_bankroll

capped       = min(raw_stake, config.sizing.max_single_bet_usdc, our_bankroll)
final        = max(config.sizing.min_bet_usdc, capped)
```

**Ví dụ minh hoạ:**

| source_stake | source_bankroll | our_bankroll | position_pct | raw_stake | final (max_bet=$30, min=$1) |
|-------------|-----------------|--------------|-------------|-----------|---------------------------|
| $100 | $1,000 | $10 | 10% | $1.00 | $1.00 |
| $500 | $1,000 | $10 | 50% | $5.00 | $5.00 |
| $100 | $1,000 | $300 | 10% | $30.00 | $30.00 (capped max_bet) |
| $1 | $1,000 | $5 | 0.1% | $0.005 | $1.00 (raised min_bet) |
| $100 | $50 | $10 | 100% (capped) | $10.00 | $10.00 |

**Ghi chú quan trọng:** `wallet_score` **không còn ảnh hưởng sizing**. Score vẫn dùng để:
- Filter tracked wallets (`min_score_to_track`)
- Log event (`wallet_copy_stake_computed`)
- Telegram signal message

**Log output mới:**
```
wallet_copy_stake_computed {
    source_stake_usdc:    100.00,
    source_bankroll_usdc: 1000.00,
    position_pct_pct:     10.00,   ← (source_stake / source_bankroll) × 100
    our_bankroll_usdc:    10.00,
    raw_stake_usdc:       1.00,
    final_stake_usdc:     1.00,
    wallet_score:         85.3,    ← logged nhưng không ảnh hưởng
}
```

#### `CopyTradeDecisionEngine` — thay đổi constructor

```python
class CopyTradeDecisionEngine:
    def __init__(
        self,
        *,
        executor: BTCExecutor,
        config: WalletCopyConfig,
        balance_fetcher: BalanceFetcher,          # NEW: required
        our_funder_address: str,                   # NEW: địa chỉ ví mình trên Polygon
    ) -> None:
```

#### `decide_and_execute()` — flow mới

```python
async def decide_and_execute(
    self,
    *,
    event: NewPositionEvent,
    session: Any,
    # bankroll: float ← REMOVED, giờ fetch on-chain
) -> Position | None:

    # Step 1: fetch source wallet balance
    source_bankroll = await self._balance_fetcher.get_usdc_balance(event.wallet_address)
    if source_bankroll is None:
        LOGGER.warning("wallet_copy_source_balance_fetch_failed", extra={...})
        return None

    # Step 2: fetch our wallet balance
    our_bankroll = await self._balance_fetcher.get_usdc_balance(self._our_funder_address)
    if our_bankroll is None:
        LOGGER.warning("wallet_copy_our_balance_fetch_failed", extra={...})
        return None

    # Step 3: proportional stake
    stake = compute_copy_stake(
        source_stake=event.size_usdc,
        source_bankroll=source_bankroll,
        our_bankroll=our_bankroll,
        wallet_score=event.wallet_score,
        config=self._config,
    )

    # Step 4: safety check
    if our_bankroll < stake:
        LOGGER.warning(
            "wallet_copy_insufficient_balance_skip",
            extra={
                "our_balance_usdc": round(our_bankroll, 2),
                "required_stake_usdc": round(stake, 2),
                "shortfall_usdc": round(stake - our_bankroll, 2),
            },
        )
        return None

    # Step 5: place order (unchanged)
    ...
```

---

### 4.3 MODIFY: `src/btc_auto/wallet_copy/runtime.py`

**Trong `__init__()`:**
```python
from .balance_fetcher import BalanceFetcher

balance_fetcher = BalanceFetcher(
    polygon_rpc_url=config.polygon_rpc_url,
)

self._decision = decision_engine or CopyTradeDecisionEngine(
    executor=self._executor,
    config=config,
    balance_fetcher=balance_fetcher,            # NEW
    our_funder_address=settings.polymarket_funder_address,  # NEW
)
```

**Trong `_process_entry_once()`:**
```python
# BEFORE:
bankroll = float(self._session_manager.get_state().capital_current)
position = await self._decision.decide_and_execute(
    event=event, session=state, bankroll=bankroll
)

# AFTER:
position = await self._decision.decide_and_execute(
    event=event, session=state
    # bankroll removed — fetched on-chain inside decide_and_execute
)
```

---

### 4.4 MODIFY: `src/btc_auto/wallet_copy/models.py`

Thêm field vào `WalletCopyConfig`:

```python
@dataclass(slots=True)
class WalletCopyConfig:
    ...
    polygon_rpc_url: str = "https://polygon-rpc.com"   # NEW
```

Và trong `from_mapping()`:
```python
config = cls(
    ...
    polygon_rpc_url=str(payload.get("polygon_rpc_url", "https://polygon-rpc.com")).strip()
                   or "https://polygon-rpc.com",
)
```

---

### 4.5 MODIFY: `control_config.yaml`

```yaml
wallet_copy:
  ...
  polygon_rpc_url: "https://polygon-rpc.com"   # Polygon JSON-RPC for on-chain USDC balance
```

---

## 5. Polygon RPC API Specification

### Endpoint

```
POST https://polygon-rpc.com
Content-Type: application/json
```

Không cần API key. Public RPC do Polygon Labs vận hành.

### Request

```json
{
  "jsonrpc": "2.0",
  "method": "eth_call",
  "params": [
    {
      "to": "0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174",
      "data": "0x70a08231000000000000000000000000{wallet_address_40_hex_chars}"
    },
    "latest"
  ],
  "id": 1
}
```

**Ví dụ đầy đủ (địa chỉ: `0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045`):**
```json
{
  "jsonrpc": "2.0",
  "method": "eth_call",
  "params": [
    {
      "to": "0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174",
      "data": "0x70a08231000000000000000000000000d8dA6BF26964aF9D7eEd9e03E53415D37aA96045"
    },
    "latest"
  ],
  "id": 1
}
```

### Response (success)

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "result": "0x0000000000000000000000000000000000000000000000000000000005f5e100"
}
```

`0x5f5e100` = `100000000` wei → `100000000 / 10^6` = **$100.00 USDC**

### Response (error)

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "error": {
    "code": -32000,
    "message": "execution reverted"
  }
}
```

---

## 6. Real API Test Procedure

### 6.1 Test thủ công bằng curl

Dùng lệnh này để verify RPC endpoint hoạt động và balance fetch đúng **trước khi chạy integration test**.

#### Test source wallet balance (any known Polygon USDC holder)

Dùng địa chỉ `0x0d500B1d8E8eF31E21C99d1Db9A6444d3ADf1270` (Wrapped Matic contract — luôn có USDC bên cạnh):

Hoặc đơn giản hơn, dùng bất kỳ Polymarket whale từ Dune top traders list. Ví dụ bên dưới dùng địa chỉ bất kỳ có số dư lớn để xác nhận:

```bash
# Thay YOUR_WALLET bằng ví nguồn thực tế từ Dune top traders
curl -s -X POST https://polygon-rpc.com \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc":"2.0",
    "method":"eth_call",
    "params":[{
      "to":"0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174",
      "data":"0x70a08231000000000000000000000000YOUR_WALLET_40_CHAR_HEX"
    },"latest"],
    "id":1
  }' | python3 -c "
import sys, json
r = json.load(sys.stdin)
if 'result' in r:
    print(f'USDC balance: \${int(r[\"result\"],16)/1e6:,.2f}')
else:
    print('ERROR:', r.get('error'))
"
```

**Kết quả mong đợi:**
```
USDC balance: $X,XXX.XX
```

#### Test our wallet balance (funder_address)

```bash
# Lấy POLYMARKET_FUNDER_ADDRESS từ .env
FUNDER=$(grep POLYMARKET_FUNDER_ADDRESS ~/wcopy/.env | cut -d= -f2 | tr -d '\r')
FUNDER_NO_0X=$(echo $FUNDER | sed 's/0x//')

curl -s -X POST https://polygon-rpc.com \
  -H "Content-Type: application/json" \
  -d "{
    \"jsonrpc\":\"2.0\",
    \"method\":\"eth_call\",
    \"params\":[{
      \"to\":\"0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174\",
      \"data\":\"0x70a08231000000000000000000000000${FUNDER_NO_0X}\"
    },\"latest\"],
    \"id\":1
  }" | python3 -c "
import sys, json
r = json.load(sys.stdin)
if 'result' in r:
    print(f'Our USDC balance: \${int(r[\"result\"],16)/1e6:,.2f}')
else:
    print('ERROR:', r.get('error'))
"
```

**Kết quả mong đợi:** hiển thị số dư USDC thực tế trong ví Polymarket của bạn.

#### Test zero-balance address

```bash
# 0x000...001 = địa chỉ không ai sở hữu, balance = 0
curl -s -X POST https://polygon-rpc.com \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc":"2.0",
    "method":"eth_call",
    "params":[{
      "to":"0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174",
      "data":"0x70a082310000000000000000000000000000000000000000000000000000000000000001"
    },"latest"],
    "id":1
  }' | python3 -c "
import sys, json
r = json.load(sys.stdin)
result = int(r.get('result','0x0'),16)/1e6
print(f'Zero-addr balance: \${result:.6f}')  # Mong đợi: $0.000000
"
```

### 6.2 Test thủ công bằng Python (smoke test module)

Tạo script tạm thời để verify `BalanceFetcher` hoạt động trước khi integration test:

```python
# scripts/smoke_balance_fetcher.py
import asyncio
import os
from src.btc_auto.wallet_copy.balance_fetcher import BalanceFetcher

KNOWN_WHALE   = "0x..."   # điền wallet từ Dune top traders
FUNDER_ADDR   = os.environ["POLYMARKET_FUNDER_ADDRESS"]
ZERO_ADDR     = "0x0000000000000000000000000000000000000001"

async def main():
    fetcher = BalanceFetcher()

    print("=== Source wallet (known whale) ===")
    bal = await fetcher.get_usdc_balance(KNOWN_WHALE)
    print(f"  balance = ${bal:,.2f}" if bal is not None else "  FAILED (None)")

    print("=== Our wallet (funder_address) ===")
    bal = await fetcher.get_usdc_balance(FUNDER_ADDR)
    print(f"  balance = ${bal:,.2f}" if bal is not None else "  FAILED (None)")

    print("=== Zero-balance address ===")
    bal = await fetcher.get_usdc_balance(ZERO_ADDR)
    print(f"  balance = ${bal}" if bal is not None else "  FAILED (None)")
    assert bal == 0.0, "expected 0.0 for zero-address"

    print("\nAll smoke checks passed ✓")

asyncio.run(main())
```

Chạy: `python scripts/smoke_balance_fetcher.py`

---

## 7. Test Plan

### 7.1 Unit Tests — `BalanceFetcher`

File: `tests/btc_auto/wallet_copy/test_balance_fetcher.py`

#### Happy path

| ID | Test | Input | Expected |
|----|------|-------|----------|
| BF-01 | `test_encode_balance_of_correct_calldata` | `address = "0xAbCd...ef"` | calldata = `0x70a08231` + 12 zero bytes + address |
| BF-02 | `test_encode_balance_of_lowercase_normalised` | địa chỉ uppercase | calldata chứa lowercase, không 0x prefix trong phần address |
| BF-03 | `test_decode_100_usdc` | hex = `0x5f5e100` (=100000000) | `100.0` |
| BF-04 | `test_decode_1_usdc` | hex = `0xf4240` (=1000000) | `1.0` |
| BF-05 | `test_decode_zero` | hex = `0x0` | `0.0` |
| BF-06 | `test_decode_fractional` | hex = `0x1` (=1 wei) | `0.000001` |
| BF-07 | `test_decode_large_balance` | hex = `0x3B9ACA00` × 1000 | `1_000_000.0` |
| BF-08 | `test_get_usdc_balance_success` | mock httpx trả 200 + hex | `float` đúng |
| BF-09 | `test_get_usdc_balance_zero_is_float_not_none` | mock trả `0x0` | `0.0` (không phải `None`) |

#### Failure path (mock httpx)

| ID | Test | Scenario | Expected |
|----|------|---------|----------|
| BF-10 | `test_get_usdc_balance_timeout` | `httpx.TimeoutException` | `None` |
| BF-11 | `test_get_usdc_balance_connection_error` | `httpx.ConnectError` | `None` |
| BF-12 | `test_get_usdc_balance_http_500` | response.status_code = 500 | `None` |
| BF-13 | `test_get_usdc_balance_rpc_error_response` | body có `"error"` key | `None` |
| BF-14 | `test_get_usdc_balance_malformed_json` | response body `"not json"` | `None` |
| BF-15 | `test_get_usdc_balance_missing_result_key` | body `{"id":1}` (không có result) | `None` |

#### Edge cases

| ID | Test | Scenario | Expected |
|----|------|---------|----------|
| BF-16 | `test_decode_empty_hex_string` | result = `"0x"` | `0.0` (parse `int("0x0",16)` = 0) hoặc catch → `None` |
| BF-17 | `test_decode_non_hex_result` | result = `"foobar"` | `None` |
| BF-18 | `test_address_with_0x_prefix` | `"0xAbCd..."` | giống không có `0x`, encode đúng |
| BF-19 | `test_address_without_0x_prefix` | `"AbCd..."` | encode đúng |
| BF-20 | `test_address_too_short` | `"0xABCD"` (4 bytes) | zfill vẫn cho 64 chars → encode đúng (left-padded) |
| BF-21 | `test_empty_address_string` | `""` | `None` |
| BF-22 | `test_rpc_returns_null` | result = `null` | `None` |

---

### 7.2 Unit Tests — `compute_copy_stake()` (proportional formula)

File: `tests/btc_auto/wallet_copy/test_decision.py` (bổ sung vào file hiện có)

#### Happy path

| ID | Test | source_stake / source_bankroll / our_bankroll | Expected stake |
|----|------|-----------------------------------------------|----------------|
| CS-01 | `test_proportional_10pct` | $100 / $1000 / $10 | $1.00 |
| CS-02 | `test_proportional_50pct` | $500 / $1000 / $10 | $5.00 |
| CS-03 | `test_proportional_1pct` | $10 / $1000 / $100 | $1.00 (≥ min_bet) |
| CS-04 | `test_proportional_our_bankroll_small` | $100 / $1000 / $5 | $0.50 → raised to $1.00 (min_bet) |
| CS-05 | `test_proportional_capped_by_max_single_bet` | $100 / $1000 / $1000 | min($100, max_bet=$30) = $30.00 |
| CS-06 | `test_proportional_capped_by_our_bankroll` | $100 / $200 / $8 | raw=$4, capped=min($4,$30,$8)=$4 |

#### Edge cases

| ID | Test | Scenario | Expected |
|----|------|---------|----------|
| CS-07 | `test_source_bankroll_zero_no_division_error` | source_bankroll = 0 | `min_bet_usdc` (no ZeroDivisionError) |
| CS-08 | `test_source_bankroll_negative_handled` | source_bankroll = -100 | `min_bet_usdc` |
| CS-09 | `test_source_stake_exceeds_source_bankroll` | source_stake = $1500, source_bankroll = $1000 | position_pct capped ở 1.0 = 100% |
| CS-10 | `test_our_bankroll_zero` | our_bankroll = 0 | `min_bet_usdc` (raw_stake = 0 → max(min_bet, 0)) |
| CS-11 | `test_our_bankroll_very_large` | our_bankroll = $1,000,000 | capped bởi max_single_bet_usdc |
| CS-12 | `test_min_bet_enforced_when_raw_below` | raw_stake = $0.001 | `min_bet_usdc` |
| CS-13 | `test_score_does_not_affect_stake` | wallet_score=70 vs wallet_score=100, same bankrolls | stake như nhau (score không ảnh hưởng formula) |
| CS-14 | `test_source_bankroll_one_cent` | source_bankroll = 0.01 | position_pct capped ở 1.0 |

---

### 7.3 Unit Tests — `CopyTradeDecisionEngine.decide_and_execute()`

File: `tests/btc_auto/wallet_copy/test_decision.py`

| ID | Test | Scenario | Expected |
|----|------|---------|----------|
| DE-01 | `test_decide_source_balance_fetch_returns_none_skips` | balance_fetcher.get_usdc_balance(source) = None | return None, log warning |
| DE-02 | `test_decide_our_balance_fetch_returns_none_skips` | balance_fetcher.get_usdc_balance(ours) = None | return None, log warning |
| DE-03 | `test_decide_both_balances_ok_proceeds` | balances hợp lệ, executor thành công | trả Position |
| DE-04 | `test_decide_insufficient_balance_skips` | our_bankroll=$0.50, stake=$1.00 (min_bet) | return None, log "wallet_copy_insufficient_balance_skip" |
| DE-05 | `test_decide_exactly_sufficient_balance_proceeds` | our_bankroll = stake chính xác | proceed (không skip) |
| DE-06 | `test_decide_balance_fetcher_throws_exception_skips` | fetcher raises RuntimeError | return None (không crash runtime) |
| DE-07 | `test_decide_zero_source_balance_skips_via_min_bet` | source_bankroll = 0.0 | stake = min_bet, still proceeds nếu balance đủ |
| DE-08 | `test_decide_logs_proportional_sizing_info` | normal case | log có `source_bankroll_usdc`, `position_pct_pct`, `our_bankroll_usdc` |

---

### 7.4 Unit Tests — Runtime integration

File: `tests/btc_auto/wallet_copy/test_runtime.py` (bổ sung)

| ID | Test | Scenario | Expected |
|----|------|---------|----------|
| RT-01 | `test_runtime_injects_balance_fetcher_into_decision_engine` | khởi tạo WalletCopyRuntime không truyền decision_engine | decision engine được tạo với BalanceFetcher |
| RT-02 | `test_process_entry_does_not_pass_bankroll_param` | `_process_entry_once()` chạy | không còn `bankroll=` được truyền vào `decide_and_execute` |
| RT-03 | `test_runtime_continues_on_balance_fetch_failure` | balance fetch thất bại → skip | runtime không crash, tiếp tục loop |

---

### 7.5 Integration Tests (Real Polygon RPC) — `pytest.mark.integration`

File: `tests/btc_auto/wallet_copy/test_balance_fetcher_integration.py`

**Điều kiện chạy:** cần network, bỏ qua trong CI bình thường. Chạy bằng:
```bash
pytest -m integration tests/btc_auto/wallet_copy/test_balance_fetcher_integration.py -v
```

**Fixture setup:**
```python
KNOWN_WHALE_WITH_BALANCE = "0x..."   # điền từ Dune top traders (ví có >$100 USDC)
ZERO_BALANCE_ADDR = "0x0000000000000000000000000000000000000001"
OUR_FUNDER_ADDR = os.environ.get("POLYMARKET_FUNDER_ADDRESS", "")
```

| ID | Test | Input | Expected |
|----|------|-------|----------|
| IT-01 | `test_real_source_wallet_balance_is_positive` | KNOWN_WHALE_WITH_BALANCE | `float > 0` |
| IT-02 | `test_real_source_wallet_balance_is_float` | KNOWN_WHALE_WITH_BALANCE | `isinstance(result, float)` |
| IT-03 | `test_real_zero_balance_address_returns_0` | ZERO_BALANCE_ADDR | `0.0` (không phải None) |
| IT-04 | `test_real_our_funder_address_returns_float` | OUR_FUNDER_ADDR từ env | `isinstance(result, float)` (có thể 0 nếu ví trống) |
| IT-05 | `test_real_polygon_rpc_responds_within_timeout` | any address | response < 5s |
| IT-06 | `test_bad_rpc_url_returns_none` | rpc_url = `"https://not-a-real-rpc.invalid"` | `None` (timeout caught) |
| IT-07 | `test_two_different_wallets_different_balances` | whale vs zero_addr | `whale_balance != zero_balance` |

**Cách xác định KNOWN_WHALE_WITH_BALANCE:**
1. Chạy Dune query top traders (đã có trong runtime)
2. Lấy bất kỳ `wallet_address` từ kết quả
3. Verify thủ công bằng curl (xem mục 6.1) rằng balance > $100
4. Hardcode vào fixture

---

## 8. Implementation TODO Checklist

### Phase A — BalanceFetcher module

- [ ] Tạo `src/btc_auto/wallet_copy/balance_fetcher.py` với class `BalanceFetcher`
- [ ] Implement `_encode_balance_of(address)`
- [ ] Implement `_eth_call(to, data)` via `httpx.AsyncClient`
- [ ] Implement `_decode_uint256_to_usdc(hex_result)`
- [ ] Implement `get_usdc_balance(wallet_address)` với full error handling
- [ ] Tạo `tests/btc_auto/wallet_copy/test_balance_fetcher.py` (BF-01 → BF-22)

### Phase B — Proportional formula

- [ ] Cập nhật `compute_copy_stake()` trong `decision.py`:
  - [ ] Đổi params: thêm `source_bankroll`, giữ `our_bankroll`, giữ `wallet_score` (log only)
  - [ ] Implement formula mới (proportional)
  - [ ] Cập nhật log fields
- [ ] Cập nhật tests CS-01 → CS-14 trong `test_decision.py`
- [ ] Xoá / deprecate test cũ dùng `copy_ratio` nếu không còn phù hợp

### Phase C — Decision engine integration

- [ ] Thêm `balance_fetcher: BalanceFetcher` và `our_funder_address: str` vào `CopyTradeDecisionEngine.__init__()`
- [ ] Cập nhật `decide_and_execute()`: remove `bankroll` param, thêm 2 fetch calls + safety check
- [ ] Thêm tests DE-01 → DE-08

### Phase D — Runtime & Config

- [ ] Thêm `polygon_rpc_url: str` vào `WalletCopyConfig` và `from_mapping()`
- [ ] Cập nhật `WalletCopyRuntime.__init__()`: tạo BalanceFetcher, inject vào decision engine
- [ ] Cập nhật call site `_process_entry_once()`: xoá `bankroll=` param
- [ ] Thêm `polygon_rpc_url` vào `control_config.yaml` với comment
- [ ] Thêm tests RT-01 → RT-03

### Phase E — Integration tests & real API verification

- [ ] Tạo `tests/btc_auto/wallet_copy/test_balance_fetcher_integration.py` với `@pytest.mark.integration`
- [ ] Xác định `KNOWN_WHALE_WITH_BALANCE` từ Dune query
- [ ] Verify bằng curl (mục 6.1) trước khi hardcode
- [ ] Tạo `scripts/smoke_balance_fetcher.py` (mục 6.2)
- [ ] Chạy smoke script trên EC2 với `.env` thật
- [ ] Chạy integration tests local: `pytest -m integration`

### Phase F — Acceptance

- [ ] Chạy toàn bộ unit tests: `pytest tests/btc_auto/wallet_copy/ -v`
- [ ] Verify log `wallet_copy_stake_computed` có đủ fields mới
- [ ] Verify Telegram signal message vẫn hiển thị đúng
- [ ] Deploy lên EC2 và verify bằng synthetic signal event
- [ ] Confirm log `wallet_copy_insufficient_balance_skip` xuất hiện khi thử với ví $0

---

## 9. Decision Log

| # | Quyết định | Alternatives đã xem xét | Lý do chọn |
|---|-----------|------------------------|------------|
| D-01 | On-chain Polygon RPC cho **cả 2** ví (nguồn + ví mình) | CLOB API cho ví mình; Gamma API | Nhất quán, 1 method cho mọi địa chỉ. RPC public, không cần auth. CLOB API chỉ cho ví mình → phải có 2 code path khác nhau |
| D-02 | **Pure proportional** — score không ảnh hưởng sizing | Giữ score multiplier trên công thức proportional | "Copy đúng %" = invariant cần bảo toàn. Score đã được dùng ở filter (min_score_to_track). Nhân thêm score phá vỡ ý nghĩa tỉ lệ |
| D-03 | **BalanceFetcher là class riêng** (injectable) | Inline httpx call trong decision.py | Testability: dễ mock. SRP: decision engine không cần biết chi tiết RPC. Extensibility: thêm cache sau mà không đụng decision.py |
| D-04 | **Skip trade khi balance fetch fail** (không fallback config) | Fallback về `capital_current` từ session manager | Fail-safe > fail-open. Bỏ 1 lệnh còn hơn vào lệnh với balance sai và bị Polymarket reject ngầm |
| D-05 | **Không cache** balance | Cache 5 phút per wallet | User chọn A (no cache). Simplicity: codebase nhỏ, tần suất signal thấp, latency thêm ~300ms chấp nhận được |
| D-06 | Safety check **sau khi compute_copy_stake** | Check trước | Check sau mới có ý nghĩa: min_bet_usdc có thể override capped stake → tạo trường hợp `our_bankroll < min_bet_usdc` không thể trade |
| D-07 | `position_pct` capped tại 100% | Không cap | Phòng data anomaly: nếu Dune data có source_stake > source_bankroll (e.g., leverage hoặc lỗi data), không để position_pct vượt 100% |

---

## 10. Risks và Mitigations

| Risk | Khả năng | Impact | Mitigation |
|------|---------|--------|-----------|
| Polygon RPC down / timeout | Thấp (public infra) | Bỏ lỡ trade | Return None → skip trade, log warning. Runtime tiếp tục |
| Source wallet balance = 0 (mới tạo ví) | Thấp | Stake tính ra = min_bet → vẫn trade | Chuẩn. Position_pct = 0, raw_stake = 0, final = min_bet |
| Source wallet có USDC nhưng đang stake trong AMM (off-chain balance) | Trung bình | Source bankroll underestimated | Documented limitation. On-chain USDC = conservative estimate. Acceptable. |
| RPC rate limit (polygon-rpc.com public) | Trung bình | Timeout → skip trade | polygon-rpc.com free tier: ~1000 req/min. Signal frequency << limit. Acceptable. Có thể cấu hình private RPC qua `polygon_rpc_url` |
| our_bankroll = real USDC nhưng Polymarket cần approve allowance | Thấp | Order placed nhưng settle fail | Nằm ngoài scope của feature này. Polymarket executor tự xử lý |
