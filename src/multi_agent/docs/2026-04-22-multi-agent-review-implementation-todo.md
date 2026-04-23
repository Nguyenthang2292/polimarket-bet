# Multi-Agent Review - Implementation To-Do

Nguon yeu cau: src/multi_agent/docs/2026-04-22-multi-agent-review-implementation-guide.md
Ngay tao: 2026-04-22
Pham vi: fix bug critical, weighted voting, hardening, maintainability, va test suite cho `src/multi_agent/`
Quyet dinh da chot: D1 = per-market lock, D2 = weighted voting

---

## Definition of Done tong

- [x] Khong con race condition double consensus tren cung `market_id`.
- [x] Khong con capital leak khi post-save emit bi exception.
- [x] `BaseAgent._update_status` khong bi mat task reference (khong task GC som).
- [x] `EventBus.publish_all` chay handler song song, co timeout, va co isolation loi.
- [x] `CapitalTracker` khong tao phantom deployed entries khi check agent moi.
- [x] `SignalStore` rolling_decay co prune stale signals theo decay threshold.
- [x] `EnsembleVoter` ho tro weighted voting (`min_weighted_vote`, `min_avg_confidence`) theo config.
- [x] Co test cho concurrency, weighted voting, signal store, capital tracker, backoff, event bus timeout.
- [x] Tat ca test lien quan pass trong `tests/multi_agent/`.

---

## Scope file du kien thay doi

### Files hien co can sua

- [x] src/multi_agent/ensemble_voter.py
- [x] src/multi_agent/base_agent.py
- [x] src/multi_agent/event_bus.py
- [x] src/multi_agent/capital_tracker.py
- [x] src/multi_agent/signal_store.py
- [x] src/multi_agent/models.py
- [x] src/multi_agent/orchestrator.py

### Files moi can tao

- [x] src/multi_agent/_utils.py
- [x] tests/multi_agent/test_ensemble_voter_concurrency.py
- [x] tests/multi_agent/test_weighted_voting.py
- [x] tests/multi_agent/test_signal_store.py
- [x] tests/multi_agent/test_capital_tracker.py
- [x] tests/multi_agent/test_base_agent_backoff.py
- [x] tests/multi_agent/test_event_bus_timeout.py

---

## Phase 0 - Alignment va implementation contract

- [x] Khoa scope: chi xu ly cac muc da ghi trong implementation guide 2026-04-22.
- [x] Xac nhan design decision:
  - [x] D1-A: per-market lock trong `EnsembleVoter.on_signal_event`.
  - [x] D2-B: weighted voting giu count guard + them weighted thresholds.
- [x] Xac nhan policy save/emit:
  - [x] Neu `save_consensus` thanh cong nhung emit fail -> khong rollback capital (log exception, uu tien idempotency).
- [x] Xac nhan naming config moi:
  - [x] `ensemble.min_weighted_vote`
  - [x] `ensemble.min_avg_confidence`

Exit criteria Phase 0:

- [x] Co implementation order ro rang va khong conflict policy runtime hien tai.

---

## Phase 1 - Priority 1 (blocking bugs)

### 1A. Race condition trong consensus path (D1-A)

- [x] Trong `src/multi_agent/ensemble_voter.py`, them lock map theo `market_id`:
  - [x] Field `_market_locks` dung `weakref.WeakValueDictionary[str, asyncio.Lock]`.
  - [x] Helper `_get_market_lock(market_id)` tao/lay lock.
- [x] Refactor `on_signal_event()`:
  - [x] `save_signal` van giu best-effort (log neu fail).
  - [x] Boc doan check + evaluate + execute trong `async with market_lock`.
  - [x] Dam bao tren cung market: check-active va execute la atomic.
- [x] Verify khong lam block market khac (lock theo market, khong lock global).

### 1B. Capital leak khi emit fail sau save

- [x] Trong `src/multi_agent/ensemble_voter.py`, bo sung `try/except` quanh `emit_decision` + `emit_alert` sau `save_consensus`.
- [x] Neu emit fail:
  - [x] log exception `post_consensus_emit failed`.
  - [x] khong rollback capital da reserve (vi decision da persist).
- [x] Dam bao `active_consensus` cleanup theo lifecycle hien tai, tranh dead state.

### 1C. Task GC issue trong BaseAgent

- [x] Trong `src/multi_agent/base_agent.py`, them field `_background_tasks: set[asyncio.Task[Any]]`.
- [x] Trong `_update_status()`, khi callback tra awaitable:
  - [x] tao task va add vao set.
  - [x] add done callback de remove task khoi set.

Exit criteria Phase 1:

- [x] Concurrency test cho cung market khong co double execute.
- [x] Path emit fail khong lam leak state bat thuong.
- [x] Khong con pattern `loop.create_task(...)` bi drop reference.

---

## Phase 2 - Logic correctness fixes

### 2A. CapitalTracker defaultdict side effect

- [x] Trong `src/multi_agent/capital_tracker.py`, doi read `_deployed[key]` sang `_deployed.get(key, 0.0)` o `can_deploy`.
- [x] Trong `reserve()`:
  - [x] dung `.get()` de tinh `available` va cap nhat deployed.
  - [x] giu nguyen exception `CapitalLimitExceeded` contract.
- [x] Dam bao `can_deploy("unknown", x)` khong tao key moi trong `_deployed`.

### 2B. SignalStore rolling_decay prune stale

- [x] Trong `src/multi_agent/signal_store.py`, sua `get_valid_signals()` cho mode `rolling_decay`:
  - [x] tinh `decay_weight` theo `now`.
  - [x] loai item co weight < 0.01.
  - [x] rewrite bucket sau prune.
- [x] Giu semantics: rolling_decay van cho phep song song voi TTL mode, nhung stale signal phai bi don dep.

### 2C. Exponential backoff co jitter

- [x] Trong `src/multi_agent/base_agent.py`, cap nhat `_compute_backoff()`:
  - [x] base = min(interval * (2 ** consecutive_errors), 300.0)
  - [x] jitter random trong [0, min(base * 0.2, 30.0)]
  - [x] return base + jitter
- [x] Neu `consecutive_errors == 0` -> giu `interval` goc.

Exit criteria Phase 2:

- [x] `CapitalTracker` khong tao phantom entries.
- [x] rolling_decay mode khong tra stale signals.
- [x] backoff co jitter, giam herd retry.

---

## Phase 3 - Weighted voting consensus (D2-B)

### 3A. Mo rong config model

- [x] Trong `src/multi_agent/models.py`, them fields vao `EnsembleConfig`:
  - [x] `min_weighted_vote: float = 0.0`
  - [x] `min_avg_confidence: float = 0.0`
- [x] Trong parser `MultiAgentConfig.from_mapping()`:
  - [x] parse 2 field moi.
  - [x] clamp >= 0.0.

### 3B. Cap nhat consensus evaluation

- [x] Trong `src/multi_agent/ensemble_voter.py`, sua `_evaluate_consensus(market_id)`:
  - [x] giu overlap guard va count-threshold guard hien tai.
  - [x] tinh `total_weight = sum(confidence)` cho tung direction.
  - [x] tinh `avg_confidence = total_weight / len(group)`.
  - [x] neu `min_weighted_vote > 0` thi enforce `total_weight >= min_weighted_vote`.
  - [x] neu `min_avg_confidence > 0` thi enforce `avg_confidence >= min_avg_confidence`.
  - [x] tinh `weighted_size = sum(size * confidence) / total_weight`.
  - [x] `ensemble_size = weighted_size * size_multiplier`.
- [x] Add debug logs khi bi block boi weighted gate.

### 3C. Config sample + backward compatibility

- [x] Cap nhat sample config docs/noi dung lien quan de the hien `min_weighted_vote` va `min_avg_confidence`.
- [x] Dam bao setting mac dinh 0.0 thi behavior gan tuong thich voi count-based truoc day.

Exit criteria Phase 3:

- [x] Weighted voting hoat dong dung va co threshold control theo config.
- [x] Khong pha overlap guard va count guard san co.

---

## Phase 4 - Operational hardening

### 4A. EventBus parallel + timeout

- [x] Trong `src/multi_agent/event_bus.py`:
  - [x] them `HANDLER_TIMEOUT_SEC = 5.0`.
  - [x] `publish_all()` chay handlers qua `asyncio.gather`.
  - [x] moi handler awaitable duoc wrap `asyncio.wait_for(..., timeout=...)`.
  - [x] timeout -> warning log.
  - [x] exception -> exception log, khong throw ra ngoai.

### 4B. Gateway circuit breaker

- [x] Trong `src/multi_agent/ensemble_voter.py`, them state circuit breaker:
  - [x] `_gateway_consecutive_failures`
  - [x] `_gateway_circuit_opened_at`
  - [x] threshold open = 5
  - [x] reset window = 120s
- [x] Add helper `_is_gateway_available()`.
- [x] Skip execute call neu circuit open, co log reason.

### 4C. BaseAgent signal rate-limit moi cycle

- [x] Trong `src/multi_agent/base_agent.py`:
  - [x] them counter `_signals_this_cycle`.
  - [x] them `MAX_SIGNALS_PER_CYCLE = 10`.
  - [x] drop signal + warning khi vuot quota.
  - [x] reset counter sau moi cycle sleep.

Exit criteria Phase 4:

- [x] Handler cham/treo khong block pipeline chung.
- [x] Gateway fail lien tuc khong spam execute va log vo han.
- [x] Agent loi khong flood EventBus.

---

## Phase 5 - Maintainability refactor

### 5A. Tach `AgentOrchestrator.__init__`

- [x] Trong `src/multi_agent/orchestrator.py`, tach khoi tao thanh methods nho:
  - [x] `_setup_providers()`
  - [x] `_setup_agents()`
  - [x] `_setup_voter()`
  - [x] `_setup_overlap()`
  - [x] `_setup_hooks()`
- [x] Dam bao behavior khong doi, chi giam complexity/size cua `__init__`.

### 5B. Tao helper call_maybe_async

- [x] Tao `src/multi_agent/_utils.py` voi `call_maybe_async(func, *args, **kwargs)`.
- [x] Thay cac pattern lap `inspect.isawaitable(...)` tai:
  - [x] `src/multi_agent/base_agent.py`
  - [x] `src/multi_agent/ensemble_voter.py`
  - [x] `src/multi_agent/alert_throttler.py`

### 5C. Tach parser config trong models

- [x] Trong `src/multi_agent/models.py`, tach `from_mapping()` thanh sub-builders:
  - [x] `_parse_gemini_config`
  - [x] `_parse_ensemble_config`
  - [x] `_parse_overlap_config`
  - [x] `_parse_agent_configs`
  - [x] `_parse_dynamodb_config`
- [x] Giu output schema khong doi.

Exit criteria Phase 5:

- [x] Code de doc/de test hon, khong doi hanh vi runtime.

---

## Phase 6 - Test suite implementation

### 6A. Concurrency va consensus safety

- [x] Tao `tests/multi_agent/test_ensemble_voter_concurrency.py`:
  - [x] no double consensus cung market khi concurrent signals.
  - [x] 2 market khac nhau van chay song song.
  - [x] emit failure path duoc handle an toan.

### 6B. Weighted voting

- [x] Tao `tests/multi_agent/test_weighted_voting.py`:
  - [x] block khi total weight < threshold.
  - [x] pass khi total weight du.
  - [x] ensemble size tinh theo weighted average.
  - [x] block khi avg confidence < threshold.

### 6C. SignalStore

- [x] Tao/cap nhat `tests/multi_agent/test_signal_store.py`:
  - [x] prune TTL expired.
  - [x] rolling_decay prune stale theo threshold.
  - [x] upsert cung agent overwrite dung.

### 6D. CapitalTracker

- [x] Tao/cap nhat `tests/multi_agent/test_capital_tracker.py`:
  - [x] unknown agent check khong tao deployed key.
  - [x] reserve/release behavior dung.
  - [x] over-budget raise dung payload.
  - [x] release khong am.

### 6E. BaseAgent backoff

- [x] Tao `tests/multi_agent/test_base_agent_backoff.py`:
  - [x] backoff tang theo errors.
  - [x] co jitter (sample values khac nhau).
  - [x] cap gioi han 300 + jitter cap.

### 6F. EventBus timeout

- [x] Tao `tests/multi_agent/test_event_bus_timeout.py`:
  - [x] handler cham khong block handler nhanh.
  - [x] 1 handler raise khong anh huong handler khac.
  - [x] timeout khong throw ra caller.

Exit criteria Phase 6:

- [x] Toan bo test moi pass o local.

---

## Phase 7 - Verification va rollout checklist

### 7A. Test commands

- [x] Chay nhanh theo module:
  - [x] `pytest -q tests/multi_agent/test_ensemble_voter_concurrency.py`
  - [x] `pytest -q tests/multi_agent/test_weighted_voting.py`
  - [x] `pytest -q tests/multi_agent/test_signal_store.py`
  - [x] `pytest -q tests/multi_agent/test_capital_tracker.py`
  - [x] `pytest -q tests/multi_agent/test_base_agent_backoff.py`
  - [x] `pytest -q tests/multi_agent/test_event_bus_timeout.py`
- [x] Chay full scope:
  - [x] `pytest -q tests/multi_agent`

### 7B. Runtime sanity checks

- [x] Verify consensus khong bi duplicate cho cung market khi burst signal.
- [x] Verify weighted thresholds co tac dung khi config > 0.
- [x] Verify event pipeline van deliver du event khi co handler timeout/error.
- [x] Verify gateway circuit breaker mo/dong dung theo threshold.

### 7C. Config sanity checks

- [x] Verify parser doc duoc `min_weighted_vote` va `min_avg_confidence`.
- [x] Verify config cu (khong co 2 field moi) van parse duoc voi default 0.0.

Exit criteria Phase 7:

- [x] Test pass + runtime sanity pass + backward compatibility pass.

---

## Suggested execution order (theo implementation guide)

1. [x] Phase 1 (blocking bugs: race, capital leak, task GC)
2. [x] Phase 2 (capital tracker + signal store + jitter)
3. [x] Phase 3 (weighted voting)
4. [x] Phase 4 (event bus timeout + breaker + rate limit)
5. [x] Phase 5 (maintainability refactor)
6. [x] Phase 6-7 (test va verification)

---

## Risks can theo doi

- [x] Weighted voting threshold dat qua cao lam giam trade throughput dot ngot. (Da them weighted gates + test, can tiep tuc tune config theo runtime)
- [x] Per-market lock dung sai scope co the vo tinh serial hoa nhieu markets. (Da verify test khac market chay song song)
- [x] EventBus timeout qua ngan co the cat nham handler hop le. (Da co timeout test va gia tri timeout configurable-level constant)
- [x] Circuit breaker reset policy khong phu hop co the bo lo co hoi execute. (Da test open/reset theo cooldown)
- [x] Refactor parser/models co the gay config drift neu bo sot field. (Da verify backward compatibility parser)

## Non-goals

- [x] Khong thay doi logic strategy cua tung agent provider. (Verified: khong sua file provider)
- [x] Khong thay doi schema persistence chinh (ngoai truong config weighted moi). (Verified: khong doi signal/consensus schema persistence)
- [x] Khong them execution backend moi ngoai hardening breaker. (Verified: van dung execution_gateway hien co)

