# Code Review: Primary Probability Engine

**Date:** 2026-05-08
**Reviewer:** Claude Opus 4.6
**Scope:** Implementation Plan vs. Code — Steps 1–5 (all files modified/created)
**Test result:** 96 tests passed (0 failed)

---

## A. Thiết kế (Plan) — Đánh giá tổng thể

Plan rất chỉn chu: lập mô hình Black-Scholes cho binary option crypto (BTC trên/dưới strike) + EWMA volatility + logit-space momentum/reversion adjustment. Đây là cách tiếp cận đúng đắn cho 5-minute prediction markets vì nó explicitly model thời gian còn lại và giá strike, thay vì chỉ dùng indicator scores.

### Điểm mạnh

1. **Pipeline rõ ràng** — Section 3 vẽ rõ luồng từ MarketFinder → CandidateSelector → PrimaryEngine → EV/Bayesian/Brownian → Executor.
2. **Probability source priority** — `posterior > primary > ml > bm > signal_score` — hợp lý và dễ debug.
3. **Abstention rules** (section 7) — 12 skip reasons có thứ tự ưu tiên rõ ràng, từ data validity → sigma anomaly → probability → market edge → EV → confirmation.
4. **Rollout plan** — Shadow → Primary with fallback → Confirmation — giảm rủi ro khi deploy.
5. **Non-goals** (section 17) — Biết giới hạn scope, không overengineer.

### Điểm cần lưu ý trong plan

1. **Strike provider** — Plan đề xuất `BTCStrikeProvider` với Vatic API, nhưng code chỉ implement `parse_question` fallback. Đây là lựa chọn đúng cho first patch (Option B).
2. **`decision_mode: shadow`** — Plan đề xuất shadow mode nhưng code chưa implement field này. Hiện tại primary engine luôn override direction khi `passes=True`.

---

## B. Code Review — File by file

### 1. `primary_probability.py` — Pure math module

**Khớp với plan:** Steps 1 + 5 (dataclasses, EWMA, Black-Scholes, logit adjustment, abstention rules)

**Tốt:**
- `_sigmoid()` (line 27) — numerically stable, xử lý cả `x >= 0` và `x < 0` để tránh overflow.
- `compute_ewma_sigma()` — sort observations by timestamp trước khi tính, an toàn với unsorted input.
- `evaluate()` — đúng thứ tự abstention theo plan section 7: `disabled → missing_strike → invalid_price → expired → insufficient_observations → sigma_anomaly → dead_zone → direction_neutral → edge_too_small → margin_too_small → ev_too_small → confirmation_divergence`.

**Issues:**

#### Issue 1 — Lặp code khi build abstention results (severity: LOW)
Mỗi abstention path copy-paste ~10 dòng gán fields vào result (lines 267–396). Có thể extract helper để giảm lặp:

```python
def _partial_result(self, skip_reason: str, **kwargs: float) -> PrimaryProbabilityResult:
    result = self._empty_result(skip_reason)
    for key, value in kwargs.items():
        setattr(result, key, value)
    return result
```

Trade-off: code hiện tại explicit và dễ debug từng case. Chỉ refactor nếu thêm abstention rule mới.

#### Issue 2 — `fee_rate=0.0` hardcoded trong primary EV gate (severity: MEDIUM)

```python
# primary_probability.py:339
ev_result = calculate_ev(
    market_price=market_price,
    your_probability=trade_probability,
    min_ev_threshold=float(self._config.min_ev_threshold),
    fee_rate=0.0,  # ← actual fee không được tính
)
```

Primary engine không biết fee rate của market cụ thể. Điều này làm primary EV gate lạc quan hơn thực tế. Hai options:
- **Option A:** Truyền `fee_rate` vào `PrimaryProbabilityInput` và `evaluate()`.
- **Option B:** Document rõ rằng primary EV là pre-fee estimate, và để EV gate thật ở CandidateSelector làm final check.

#### Issue 3 — `strike_price: float | None` khác plan spec (severity: INFO)
Plan section 5 định nghĩa `strike_price: float`, nhưng code dùng `float | None`. Code **đúng hơn plan** — cần handle missing strike gracefully.

---

### 2. `__init__.py` — Config

**Khớp với plan:** Step 2 hoàn chỉnh.

**Tốt:**
- `PrimaryProbabilityConfig` đầy đủ 23 fields theo plan section 4.
- Clamping rules đúng: `ewma_lambda ∈ [0, 0.999]`, `direction_threshold ∈ [0.50, 0.99]`, observations ≥ 2.
- Auto-fix `max_sigma_annual < min_sigma_annual` (line 586).
- `as_dict()` serialize đầy đủ — round-trip test pass.

**Khác biệt nhỏ:** `strike_source` default là `"parse_question"` thay vì `"vatic_then_parse"` trong plan. Đúng vì Vatic chưa implement.

---

### 3. `market_finder.py` — Strike resolution

**Khớp với plan:** Step 3 (Option B — parse-only, không có Vatic provider riêng).

**Tốt:**
- `Market` có `strike_price` + `strike_source` đúng plan section 8.1.
- `_resolve_strike_price()` (lines 381–410) — payload fields trước, regex context match (`"above $64,200"`), rồi number match. Logic regex chặt chẽ.
- Missing strike → `strike_price=None` → primary engine abstains gracefully.

**Issues:**

#### Issue 4 — Thiếu `strike_provider.py` (severity: LOW / deferred)
Plan section 8.2 đề xuất file riêng cho Vatic API. Code hiện tại inline strike parsing vào `market_finder.py`. Đây là trade-off hợp lý cho first patch, nhưng khi thêm Vatic cần extract ra module riêng.

---

### 4. `candidate_selector.py` — Wiring

**Khớp với plan:** Step 4 — Sections 9.1–9.6.

**Tốt:**
- Primary engine chạy trước NEUTRAL skip (lines 164–223) — đúng plan section 9.2. Một market NEUTRAL theo technical indicators vẫn có thể được chọn nếu Black-Scholes pass.
- `_resolve_probability()` (lines 600–609) — đúng priority: `posterior → primary → ml → bm`.
- `_primary_skip_allows_fallback()` — chỉ cho phép fallback khi `missing_strike`, `insufficient_observations`, `invalid_price`. Các abstentions khác (dead_zone, sigma_anomaly) block market hoàn toàn — hợp lý.
- Breakdown fields đầy đủ theo plan section 11.
- Log format đúng `[BTCA][PRIMARY]` prefix.

**Issues:**

#### Issue 5 — Confirmation logic bị duplicate (severity: MEDIUM)

Primary engine có internal confirmation check bên trong `evaluate()` (lines 359–395 của `primary_probability.py`), nhưng CandidateSelector cũng check Brownian divergence riêng (lines 370–389 của `candidate_selector.py`).

Vấn đề: CandidateSelector không truyền `confirmation_probability` vào `evaluate()` call:

```python
# candidate_selector.py:167 — confirmation_probability không được pass
primary_result = self._primary_engine.evaluate(
    PrimaryProbabilityInput(...)
    # không có confirmation_probability=...
)
```

Kết quả: internal confirmation check trong `evaluate()` **không bao giờ fire**. Confirmation chỉ xảy ra ở CandidateSelector level sau Brownian gate. Nên làm một trong hai:
- Wire `confirmation_probability` từ bm_probability vào `evaluate()`.
- Remove internal check khỏi `primary_probability.py` vì CandidateSelector đã handle.

#### Issue 6 — `_resolve_probability` thiếu `signal_score` fallback (severity: LOW)

Plan section 3.2 liệt kê priority cuối cùng là `signal.score / 100.0`. `_resolve_probability()` chỉ check 4 keys và return `None` nếu không có. Fallback signal_score chỉ xảy ra ở executor Kelly sizing, không ở selector EV/Bayesian gates.

Nếu primary abstains và không có ML/BM, EV gate sẽ skip (vì `probability=None`) — behavior này có thể intentional nhưng khác plan. Nên document hoặc align.

---

### 5. `executor.py` — Kelly priority + persistence

**Khớp với plan:** Step 5 hoàn chỉnh.

**Tốt:**
- Kelly probability lookup (line 485) — đúng priority: `posterior → primary → ml → bm → signal_score`.
- `_persist_trade()` thêm primary fields: `probability_source`, `primary_probability`, `posterior_probability`, `primary_base_probability`, `primary_sigma_annual`, `primary_skip_reason` — đúng plan section 10.

---

## C. Test Coverage

| Area | Plan Section | Test File | Cases |
|------|-------------|-----------|-------|
| Pure math | 13.1 | `test_primary_probability.py` | BS directionality, EWMA, candle parsing, engine pass, engine abstain |
| Config | 13.2 | `test_config_edge_cases.py` | defaults, clamping, round-trip |
| Market/strike | 13.3 | `test_market_finder.py` | payload strike, question strike |
| Candidate selector | 13.4 | `test_candidate_selector_primary_probability.py` | neutral override, missing strike fallback |
| Executor | 13.5 | `test_executor.py` | Kelly priority (primary before ml) |

### Test gaps vs plan section 13

Các cases plan liệt kê nhưng chưa có test:

```
# test_primary_probability.py — thiếu:
- normal_cdf(0) == 0.5
- dead_zone abstention
- sigma_anomaly abstention
- near-expiry guard (momentum/reversion bị bỏ qua)
- edge_too_small abstention
- margin_too_small abstention
- ev_too_small abstention

# test_candidate_selector_primary_probability.py — thiếu:
- primary PASS + EV fail → no opportunity
- arb/DCA still outrank primary momentum
- posterior_probability uses primary as Bayesian prior
```

---

## D. Tổng kết

| Aspect | Score | Notes |
|--------|-------|-------|
| Plan ↔ Code alignment | **8/10** | Vatic deferred (OK), shadow mode not implemented |
| Math correctness | **9/10** | BS, EWMA, logit đúng. `fee_rate=0.0` trong primary EV là gap chính |
| Config safety | **10/10** | Full clamping, round-trip, backward compat |
| Integration wiring | **8/10** | Confirmation logic duplicate; `_resolve_probability` thiếu signal_score fallback |
| Test coverage | **7/10** | Happy paths covered, nhiều abstention edge cases từ section 13 chưa có |
| Code quality | **8/10** | Pure module clean. Abstention result construction lặp nhưng explicit |

### Top 3 actions nên làm

1. **Thêm missing abstention tests** (`dead_zone`, `sigma_anomaly`, `near_expiry_guard`, `edge_too_small`) — safety nets ngăn bad trades, giá trị cao nhất.
2. **Xử lý `fee_rate` trong primary engine** — truyền qua `PrimaryProbabilityInput` hoặc document rõ đây là pre-fee estimate.
3. **Cleanup confirmation logic** — hoặc wire `confirmation_probability` vào `evaluate()` call, hoặc remove internal check khỏi `primary_probability.py`.
