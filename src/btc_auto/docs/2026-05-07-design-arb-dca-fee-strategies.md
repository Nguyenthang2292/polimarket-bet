# Design: Arb + DCA + Fee-Aware EV — `btc_auto` Module

**Date:** 2026-05-07  
**Status:** Approved for implementation  
**Source:** Movez/X guide — "how i built a self-learning BTC up/down trading agent 100$ → 5000$"  
**Scope:** Ba chiến lược mới tích hợp vào pipeline `btc_auto` hiện tại qua unified opportunity ranker

---

## 1. Understanding Summary

- **Cái được xây:** 3 chiến lược mới (Pair-cost Arbitrage, DCA Accumulation, Fee-aware EV) tích hợp vào `src/btc_auto`
- **Tại sao:** Pipeline hiện tại chỉ có momentum/ML strategy. Guide chỉ ra 3 edge quan trọng còn bỏ ngỏ: risk-free arb khi YES+NO < $1, averaging down khi giá lệch mạnh, và EV tính sai vì bỏ phí CLOB v2
- **Ai dùng:** Bot tự động chạy liên tục — không có human-in-the-loop
- **Ưu tiên:** Arb > DCA > Momentum (arb là risk-free highest priority)
- **Backward compatible:** Khi `arb.enabled = false` và `dca.enabled = false`, behavior giống hệt hiện tại

## 2. Non-Goals

- Market Maker (two-sided spread capture) — không trong scope
- Live fee polling background task — fee lấy inline per evaluation, không cache riêng
- Thay đổi ML training pipeline
- Thay đổi `btc_auto_trades` table schema (DCA dùng table riêng `btc_auto_dca_state`)

---

## 3. Decision Log

| Quyết định | Alternatives | Lý do chọn |
|---|---|---|
| Arb: concurrent orders via `asyncio.gather` | Sequential, atomic | Sequential có slip risk; atomic không khả thi trên CLOB v2 |
| Arb: chỉ fire khi YES+NO < 0.97 (configurable) | < 1.00 | Buffer hấp thụ fee + slippage |
| DCA state: DynamoDB + TTL = market close | In-memory, file | Survive restart; TTL tự clean up sau market close |
| Fee: lấy từ `/markets` metadata per-market | Hardcode 0.02, config field | Chính xác nhất; fallback 0.02 nếu metadata thiếu |
| Unified ranker trong `CandidateSelector` | Separate loops | Một điểm điều phối; tránh race condition đặt lệnh đồng thời |
| Priority Arb > DCA > Momentum | Equal ranking | Arb risk-free nên ưu tiên tối đa; DCA là position management |

---

## 4. Architecture

### Pipeline Mới

```
market_finder → [list[Market]]
    │
    ▼
CandidateSelector.select_best_opportunity(markets, account_balance)
    │
    ├── for each market:
    │     ├─ _fetch_market_fee(market)       ← CLOB v2 metadata, cache per cycle
    │     ├─ _check_arb(market, fee)         → ArbOpportunity | None
    │     ├─ _check_dca(market, fee)         → DCAOpportunity | None
    │     └─ _check_momentum(market, fee)    → MomentumOpportunity | None (existing flow)
    │
    └── _rank(opportunities) → best: ArbOpportunity | DCAOpportunity | MomentumOpportunity
                                         │
                                         ▼
                              BTCExecutor.place_order(opportunity)
                                         │
                    ┌────────────────────┼───────────────────────┐
                    ▼                    ▼                        ▼
              ArbOpportunity      DCAOpportunity          MomentumOpportunity
          asyncio.gather(YES,NO)  check DynamoDB state     existing flow
                                  place single leg
                                  write state + TTL
```

### Vị Trí Code

| Component | File | Method/Class |
|---|---|---|
| Config mới | `src/btc_auto/__init__.py` | `ArbConfig`, `DCAConfig` trong `BTCAutoConfig` |
| Fee-aware EV | `src/btc_auto/ev_engine.py` | `calculate_ev(fee_rate=...)` |
| Arb check | `src/btc_auto/candidate_selector.py` | `CandidateSelector._check_arb()` |
| DCA check | `src/btc_auto/candidate_selector.py` | `CandidateSelector._check_dca()` |
| Fee fetch | `src/btc_auto/candidate_selector.py` | `CandidateSelector._fetch_market_fee()` |
| Unified ranker | `src/btc_auto/candidate_selector.py` | `CandidateSelector._rank_all()` |
| Arb execution | `src/btc_auto/executor.py` | `BTCExecutor.place_arb_order()` |
| DCA execution | `src/btc_auto/executor.py` | `BTCExecutor.place_dca_order()` |
| DCA state | `src/btc_auto/executor.py` | `BTCExecutor._read_dca_state()`, `_write_dca_state()` |

---

## 5. Config Changes (`__init__.py`)

### Hai dataclass mới

```python
@dataclass(slots=True)
class ArbConfig:
    enabled: bool = True
    max_combined_price: float = 0.97      # chỉ fire khi YES+NO < giá trị này
    min_edge_usdc: float = 0.02           # profit tối thiểu sau fee (per pair)

@dataclass(slots=True)
class DCAConfig:
    enabled: bool = True
    entry_price_threshold: float = 0.35   # DCA khi một side < ngưỡng này
    max_entries: int = 3                  # tối đa bao nhiêu lần average down
    max_avg_cost: float = 0.99            # dừng DCA nếu avg cost vượt ngưỡng
```

### BTCAutoConfig thêm 2 field

```python
@dataclass(slots=True)
class BTCAutoConfig:
    ...
    arb: ArbConfig = field(default_factory=ArbConfig)
    dca: DCAConfig = field(default_factory=DCAConfig)
```

### from_mapping parsing

```python
arb_raw = _as_mapping(payload.get("arb"))
arb = ArbConfig(
    enabled=_coerce_bool(arb_raw.get("enabled", True), True),
    max_combined_price=max(0.0, min(1.0, _coerce_float(arb_raw.get("max_combined_price"), 0.97))),
    min_edge_usdc=max(0.0, _coerce_float(arb_raw.get("min_edge_usdc"), 0.02)),
)

dca_raw = _as_mapping(payload.get("dca"))
dca = DCAConfig(
    enabled=_coerce_bool(dca_raw.get("enabled", True), True),
    entry_price_threshold=max(0.0, min(1.0, _coerce_float(dca_raw.get("entry_price_threshold"), 0.35))),
    max_entries=max(1, _coerce_int(dca_raw.get("max_entries"), 3)),
    max_avg_cost=max(0.0, min(1.0, _coerce_float(dca_raw.get("max_avg_cost"), 0.99))),
)
```

---

## 6. Fee-Aware EV (`ev_engine.py`)

### Hiện tại

```python
def calculate_ev(market_price, your_probability, min_ev_threshold=0.0) -> EVResult:
    profit = 1.0 - price          # ← bỏ qua fee
    cost = price
    ev = (probability * profit) - ((1.0 - probability) * cost)
```

### Sau thay đổi

```python
def calculate_ev(
    market_price: float,
    your_probability: float,
    min_ev_threshold: float = 0.0,
    fee_rate: float = 0.0,        # ← mới: taker fee từ CLOB v2 metadata
) -> EVResult:
    price = _clamp_probability(_as_float(market_price, 0.0))
    probability = _clamp_probability(_as_float(your_probability, 0.0))
    fee = max(0.0, _as_float(fee_rate, 0.0))

    # Profit sau fee: thắng nhận (1-price) nhưng mất fee trên notional
    profit = (1.0 - price) - fee
    cost = price
    ev = (probability * profit) - ((1.0 - probability) * cost)
    roi = (ev / cost * 100.0) if cost > 0.0 else 0.0
    return EVResult(
        ev=round(ev, 6),
        roi=round(roi, 4),
        passes=ev > float(min_ev_threshold),
        your_probability=probability,
        market_price=price,
    )
```

**Backward compatible:** `fee_rate=0.0` (default) → behavior y hệt hiện tại.

### Fee Fallback Logic (trong `_fetch_market_fee`)

```
1. Lấy taker_base_fee từ market metadata object
2. Nếu không có → fallback = 0.02 (2% Polymarket standard)
3. Cache trong dict {market_id: fee_rate} cho cả cycle (không gọi lại trong cùng 1 scan)
```

---

## 7. Opportunity Types (mới trong `candidate_selector.py`)

```python
@dataclass(slots=True)
class ArbOpportunity:
    market: Market
    yes_price: float
    no_price: float
    combined_price: float
    fee_rate: float
    expected_profit_usdc: float   # (1 - combined_price - 2*fee) * bet_size

@dataclass(slots=True)
class DCAOpportunity:
    market: Market
    side: Literal["YES", "NO"]    # side đang rẻ
    current_price: float
    existing_entries: int         # bao nhiêu lần đã DCA
    current_avg_cost: float
    fee_rate: float
```

`TradeOpportunity` (Momentum) giữ nguyên.

---

## 8. Arb Check Logic

```python
async def _check_arb(self, market: Market, fee_rate: float) -> ArbOpportunity | None:
    yes = float(market.yes_price)
    no = float(market.no_price)
    combined = yes + no

    if combined >= self._config.arb.max_combined_price:
        return None

    # Profit sau 2 legs fee (YES leg + NO leg)
    profit_per_unit = 1.0 - combined - 2 * fee_rate
    if profit_per_unit < self._config.arb.min_edge_usdc:
        return None

    return ArbOpportunity(
        market=market,
        yes_price=yes,
        no_price=no,
        combined_price=combined,
        fee_rate=fee_rate,
        expected_profit_usdc=profit_per_unit,
    )
```

---

## 9. DCA Check Logic

```python
async def _check_dca(self, market: Market, fee_rate: float) -> DCAOpportunity | None:
    if not self._config.dca.enabled:
        return None

    yes = float(market.yes_price)
    no = float(market.no_price)

    # Xác định side nào rẻ hơn ngưỡng
    if yes < self._config.dca.entry_price_threshold:
        cheap_side, cheap_price = "YES", yes
    elif no < self._config.dca.entry_price_threshold:
        cheap_side, cheap_price = "NO", no
    else:
        return None

    # Đọc DCA state từ DynamoDB
    state = await self._read_dca_state(market.market_id, cheap_side)
    if state is None:
        state = {"entries": 0, "total_cost": 0.0, "total_size": 0.0}

    if state["entries"] >= self._config.dca.max_entries:
        return None

    # Tính avg cost hiện tại
    avg_cost = (
        state["total_cost"] / state["total_size"]
        if state["total_size"] > 0 else 0.0
    )
    if avg_cost > 0 and avg_cost >= self._config.dca.max_avg_cost:
        return None

    return DCAOpportunity(
        market=market,
        side=cheap_side,
        current_price=cheap_price,
        existing_entries=state["entries"],
        current_avg_cost=avg_cost,
        fee_rate=fee_rate,
    )
```

---

## 10. Unified Ranker

```python
def _rank_all(
    self,
    arb: list[ArbOpportunity],
    dca: list[DCAOpportunity],
    momentum: list[TradeOpportunity],
) -> ArbOpportunity | DCAOpportunity | TradeOpportunity | None:

    # Arb wins unconditionally if any exist
    if arb:
        return max(arb, key=lambda o: o.expected_profit_usdc)

    # DCA second
    if dca:
        # Ưu tiên entry ít nhất (fresh position) + price thấp nhất (edge lớn nhất)
        return min(dca, key=lambda o: (o.existing_entries, o.current_price))

    # Momentum last (existing ranking logic)
    if momentum:
        momentum.sort(key=CandidateSelector._ranking_key)
        return momentum[0]

    return None
```

---

## 11. Arb Execution (`executor.py`)

```python
async def place_arb_order(
    self,
    opportunity: ArbOpportunity,
    session: Any,
) -> tuple[Position | None, Position | None]:
    market = opportunity.market
    amount = self._compute_arb_leg_amount(session)

    # Concurrent execution — cả hai legs cùng lúc
    yes_task = self._place_single_leg(
        market=market, outcome="YES",
        price=opportunity.yes_price,
        amount=amount,
        token_id=market.yes_token,
    )
    no_task = self._place_single_leg(
        market=market, outcome="NO",
        price=opportunity.no_price,
        amount=amount,
        token_id=market.no_token,
    )
    yes_pos, no_pos = await asyncio.gather(yes_task, no_task, return_exceptions=True)

    # Xử lý nếu một leg fail
    if isinstance(yes_pos, Exception) or isinstance(no_pos, Exception):
        _LOGGER.warning("[BTCA][ARB] partial fill: yes=%s no=%s", yes_pos, no_pos)
    return (
        yes_pos if not isinstance(yes_pos, Exception) else None,
        no_pos if not isinstance(no_pos, Exception) else None,
    )

def _compute_arb_leg_amount(self, session: Any) -> float:
    capital = float(getattr(session, "capital_current", 0.0))
    # Mỗi leg dùng sizing config bình thường, capped at max_single_bet_usdc
    return min(
        max(1.0, float(self._config.sizing.fixed_amount_usdc)),
        float(self._config.sizing.max_single_bet_usdc),
        capital / 2,   # không dùng quá 50% capital cho 1 arb pair
    )
```

---

## 12. DCA State Schema (DynamoDB)

**Table:** `btc_auto_dca_state` (hoặc same table với prefix key)  
**PK:** `DCA#{market_id}#{side}`  
**SK:** `STATE`

```python
{
    "pk": "DCA#0xabc123#YES",
    "sk": "STATE",
    "market_id": "0xabc123",
    "side": "YES",
    "entries": 2,
    "total_cost": 0.68,      # tổng cost đã bỏ ra
    "total_size": 2.0,       # tổng shares đã mua
    "last_entry_at": "2026-05-07T10:00:00Z",
    "ttl": 1746700800,       # unix timestamp = market.closes_at → DynamoDB auto-delete
}
```

```python
async def _read_dca_state(self, market_id: str, side: str) -> dict | None:
    try:
        resp = self._dca_table.get_item(
            Key={"pk": f"DCA#{market_id}#{side}", "sk": "STATE"}
        )
        return resp.get("Item")
    except Exception:
        return None

async def _write_dca_state(
    self, market_id: str, side: str, entry_price: float,
    entry_size: float, closes_at: datetime,
) -> None:
    pk = f"DCA#{market_id}#{side}"
    existing = await self._read_dca_state(market_id, side) or {
        "entries": 0, "total_cost": 0.0, "total_size": 0.0
    }
    new_state = {
        "pk": pk, "sk": "STATE",
        "market_id": market_id, "side": side,
        "entries": existing["entries"] + 1,
        "total_cost": existing["total_cost"] + entry_price * entry_size,
        "total_size": existing["total_size"] + entry_size,
        "last_entry_at": _utc_now().isoformat(),
        "ttl": int(closes_at.timestamp()),
    }
    self._dca_table.put_item(Item={k: _to_decimal(v) for k, v in new_state.items()})
```

---

## 13. Testing Strategy

### Fee-aware EV (unit tests trong `tests/btc_auto/test_ev_engine.py`)

| Test | Mô tả |
|---|---|
| `test_calculate_ev_with_zero_fee_matches_baseline` | fee=0.0 → kết quả y hệt hiện tại |
| `test_calculate_ev_fee_reduces_profit` | fee=0.02 → ev thấp hơn no-fee |
| `test_calculate_ev_fee_can_flip_positive_to_negative` | trade marginal dương → âm sau fee |
| `test_calculate_ev_fee_backward_compatible` | gọi không truyền fee_rate → vẫn chạy |

### Arb config (unit tests trong `tests/btc_auto/test_config_edge_cases.py`)

| Test | Mô tả |
|---|---|
| `test_arb_config_default_values` | defaults đúng |
| `test_arb_config_clamps_combined_price` | max_combined_price clamp [0,1] |
| `test_dca_config_default_values` | defaults đúng |
| `test_dca_config_clamps_entry_threshold` | entry_price_threshold clamp [0,1] |

### Arb check logic (unit tests trong `tests/btc_auto/test_candidate_selector.py`)

| Test | Mô tả |
|---|---|
| `test_check_arb_fires_when_combined_below_threshold` | YES+NO=0.94 < 0.97 → ArbOpportunity |
| `test_check_arb_blocked_when_combined_at_threshold` | YES+NO=0.97 → None |
| `test_check_arb_blocked_when_profit_below_min_edge` | profit < min_edge_usdc → None |
| `test_check_arb_blocked_when_disabled` | arb.enabled=False → None |

### DCA check logic (unit tests)

| Test | Mô tả |
|---|---|
| `test_check_dca_fires_when_yes_price_below_threshold` | yes=0.30 < 0.35 → DCAOpportunity |
| `test_check_dca_blocked_when_max_entries_reached` | entries >= max_entries → None |
| `test_check_dca_blocked_when_avg_cost_exceeds_limit` | avg_cost >= 0.99 → None |
| `test_check_dca_blocked_when_disabled` | dca.enabled=False → None |

### Arb execution (integration tests trong `tests/btc_auto/test_executor.py`)

| Test | Mô tả |
|---|---|
| `test_place_arb_order_places_two_concurrent_legs` | asyncio.gather gọi cả YES và NO |
| `test_place_arb_order_caps_each_leg_at_max_bet` | mỗi leg ≤ max_single_bet_usdc |
| `test_place_arb_order_caps_each_leg_at_half_capital` | mỗi leg ≤ capital/2 |
| `test_place_arb_order_partial_fill_returns_available_positions` | 1 leg fail → vẫn trả partial |

### DCA state (integration tests)

| Test | Mô tả |
|---|---|
| `test_write_dca_state_increments_entries` | entries tăng dần |
| `test_write_dca_state_updates_avg_cost` | avg_cost tính đúng |
| `test_write_dca_state_sets_ttl_from_closes_at` | TTL = closes_at unix |
| `test_read_dca_state_returns_none_on_missing` | market không có state → None |

### Ranker (unit tests)

| Test | Mô tả |
|---|---|
| `test_ranker_prefers_arb_over_dca_and_momentum` | arb wins khi tất cả available |
| `test_ranker_prefers_dca_over_momentum` | không có arb → dca wins |
| `test_ranker_falls_back_to_momentum` | không có arb/dca → momentum |
| `test_ranker_returns_none_when_empty` | không có opportunity nào → None |

---

## 14. Config Example

```yaml
btc_auto:
  arb:
    enabled: true
    max_combined_price: 0.97     # chỉ arb khi YES+NO tổng < 0.97
    min_edge_usdc: 0.02          # lợi nhuận tối thiểu $0.02/pair sau fee

  dca:
    enabled: true
    entry_price_threshold: 0.35  # DCA khi 1 side < $0.35
    max_entries: 3               # tối đa 3 lần average down
    max_avg_cost: 0.99           # dừng nếu avg cost ≥ $0.99

  sizing:
    mode: kelly
    max_single_bet_usdc: 50.0
    low_balance_threshold_usdc: 20.0
    low_balance_fixed_usdc: 1.0
```

---

## 15. Implementation Order

1. `ev_engine.py` — thêm `fee_rate` param vào `calculate_ev()` *(no deps, easiest first)*
2. `__init__.py` — thêm `ArbConfig`, `DCAConfig`, parsing, as_dict
3. `candidate_selector.py` — thêm `ArbOpportunity`, `DCAOpportunity`, `_check_arb()`, `_check_dca()`, `_fetch_market_fee()`, `_rank_all()`
4. `executor.py` — thêm `place_arb_order()`, `place_dca_order()`, DCA state helpers
5. Tests — theo thứ tự unit → integration
