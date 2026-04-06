# Design Document: Provider Mesh cho SerpAPI + Gemini (Fail-Open, SLO cao)

**Ngay:** 2026-04-06  
**Trang thai:** Draft da xac nhan huong, san sang implement  
**Pham vi:** `src/manual_signal/`, `src/enrichment/`, `src/iching/`, `src/config.py`, `src/gui/__main__.py`

---

## 1. Muc tieu

Xay dung kien truc `Provider Mesh` trong app de giam timeout ngau nhien cua ca `SerpAPI` va `Gemini`, trong khi van dam bao:

- SLO: `P95 Analyze <= 20s`
- Ty le timeout/error: `<= 1%`
- Policy van hanh: `fail-open co kiem soat`
- Giam confidence theo nguon bi mat
- Tat ca luong deu uu tien cao (khong tach main/phu theo chuc nang)

---

## 2. Non-goals

- Khong dung service gateway ben ngoai o phase nay (khong them microservice moi).
- Khong thay doi business logic dat lenh/martingale.
- Khong ep fail-closed khi mat 1 provider (tru khi mat toan bo du lieu).

---

## 3. Van de hien tai (root cause)

1. `SerpSignalSource` dang single-shot:
- `Serp` timeout 20s, `Gemini synth` timeout 15s
- khong retry/failover/hedge

2. `SerpApiClient` hien chi ho tro 1 key.

3. Chua co timeout budget end-to-end; moi stage tu timeout rieng => tong thoi gian va xac suat fail kho kiem soat.

4. Chua co cache ngan han cho query/prompt lap lai gan nhau.

---

## 4. Yeu cau kien truc

### 4.1 Functional

- Co `multi-key pool` cho Serp va Gemini.
- Retry + backoff co dieu kien cho timeout/5xx.
- Co `hedged request` de cat duoi latency ngau nhien.
- Co circuit breaker theo key.
- Co short cache + stale-if-error.
- Co degrade metadata va confidence penalty theo nguon bi mat.

### 4.2 Non-functional

- P95 <= 20s voi luong Analyze.
- Error <= 1%.
- He thong tiep tuc ra ket qua khi mat 1 provider (neu con it nhat 1 nguon du lieu hop le).
- Observability day du de tuning sau rollout.

---

## 5. Kien truc de xuat (Approach 2)

### 5.1 So do tong quan

```mermaid
flowchart TD
    A["Manual Analyze / Enrichment / I-Ching"] --> B["Provider Mesh Facade"]
    B --> C["Budget Manager (global deadline 20s)"]
    B --> D["Router + Key Pool (Serp/Gemini)"]
    B --> E["Cache Layer (TTL + stale-if-error)"]
    D --> F["Circuit Breaker per key"]
    D --> G["Retry + Hedging"]
    G --> H["SerpAPI Keys"]
    G --> I["Gemini Keys"]
    B --> J["Degrade Evaluator"]
    J --> K["Confidence Penalty Engine"]
    B --> L["Metrics/Tracing/Logs"]
```

### 5.2 Thanh phan

1. `ProviderMeshFacade`
- API thong nhat cho cac call:
  - `fetch_serp_news(query, context)`
  - `gemini_synthesize(prompt, context)`
  - `gemini_search(prompt, context)` (cho flow khac)

2. `BudgetManager`
- Tao `global_deadline_ms = 20000`.
- Cat budget theo stage, moi stage duoc cap remaining budget thay vi timeout co dinh.

3. `ProviderRouter`
- Chon key dua tren health score.
- Power-of-two choices + score min.
- Ho tro hedged request.

4. `CircuitBreaker` (per key)
- `CLOSED -> OPEN -> HALF_OPEN`.
- Tu dong loai key xau tam thoi, roi thu lai.

5. `ShortCache`
- In-memory TTL + stale-if-error.
- Keyed theo query/prompt hash da normalize.

6. `DegradeEvaluator`
- Xac dinh nguon nao loi.
- Gan `degraded=true`, `missing_sources=[...]`, `penalty_applied`.

---

## 6. Timeout budget, retry, hedge

## 6.1 Budget de dat P95 <= 20s

- `Global`: 20.0s hard deadline
- `Stage Serp`: toi da 7.0s
- `Stage Gemini synth`: toi da 9.0s
- `Parse + aggregate + publish`: 2.0s
- `Headroom`: 2.0s (scheduler jitter/network)

## 6.2 Policy Serp

- Attempt 1 timeout: 3.0s
- Hedge fire: +350ms (key khac)
- Attempt 2 (neu can): 2.0s
- Max retry budget: 2 attempts logical

## 6.3 Policy Gemini synth

- Attempt 1 timeout: 4.0s
- Hedge fire: +500ms (key khac)
- Attempt 2 (neu can): 3.0s
- Max retry budget: 2 attempts logical

## 6.4 Retry condition

Retry khi:
- timeout
- HTTP 5xx
- `DEADLINE_EXCEEDED`

Khong retry khi:
- 401/403 auth
- request invalid (4xx functional)

## 6.5 Hedged task cancellation contract

Hedge dung pattern `asyncio.wait(tasks, return_when=FIRST_COMPLETED)`.
Khi winner tra ket qua, cac loser tasks **bat buoc phai duoc cancel tuong minh**:

```python
done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
for task in pending:
    task.cancel()
await asyncio.gather(*pending, return_exceptions=True)  # doi cancel hoan thanh
```

**Ly do bat buoc:**
- Task chua cancel van giu HTTP connection mo trong connection pool cua httpx/aiohttp.
- Neu hedge fire nhieu lan, connection pool can kiet => latch latency tang, SLO vo.
- `return_exceptions=True` de tranh CancelledError lan ra caller.

**Luu y voi `_is_retryable_llm_error()`** (hien co trong `src/iching/filter.py`):
- Ham nay detect timeout/deadline exception — tai su dung cho mesh, khong viet lai.
- `asyncio.CancelledError` khong phai retryable — cancel la chu dong tu phia mesh,
  khong phai loi provider.

---

## 7. Health score + circuit breaker

## 7.1 Health score per key

Tinh theo cua so 30s:

- timeout_rate (trong so 0.5)
- p95_latency_norm (0.3)
- http5xx_rate (0.2)

Score thap hon la tot hon.

## 7.2 Breaker rule

Open breaker neu:
- >= 5 timeout lien tiep, hoac
- fail_rate > 35% voi min 8 requests/30s

Recovery:
- OPEN cooldown: 20s
- HALF_OPEN probe: 2 requests
- Thanh cong -> CLOSED, that bai -> OPEN lai

---

## 8. Cache strategy (short TTL)

## 8.1 Serp cache

- Key: normalized query
- TTL: 60s
- Stale-if-error: toi da 120s

## 8.2 Gemini synth cache

- Key: `match_slug + prompt_template_version`
- TTL: 45s
- Stale-if-error: 90s

> **Ly do khong dua `top_snippets` vao key:**
> `top_snippets` lay tu Serp thay doi theo tung request (thu tu, wording) nen tao cache miss lien tuc
> du cung mot tran dau. Synthesis output chu yeu phu thuoc vao `match_slug` (tran nao)
> va `prompt_template_version` (prompt co thay doi khong) — hai yeu to nay on dinh trong toan
> bo TTL 45s. Neu can invalidate theo Serp data moi, tang bom cache Serp (TTL 60s) thay vi
> embed snippets vao Gemini key.

## 8.3 Quy tac

- Cache hit -> bo qua provider call, giam latency.
- Neu provider fail ma co stale cache hop le -> dung stale + danh dau degraded.

---

## 9. Fail-open co kiem soat + confidence penalty

## 9.1 Nguyen tac

- Neu mot source loi, van aggregate voi source con song.
- Khong tra `TimeoutError` toan flow neu con du du lieu.
- Ghi ro trang thai degraded trong payload/UI.

## 9.2 Penalty theo source bi mat

Penalty mac dinh:

- Mat `grok`: `-0.18`
- Mat `gemini_search`: `-0.08`
- Mat `serp_gemini`: `-0.08`
- Nhieu nguon mat: cong don, cap max `-0.35`

Cong thuc:

`final_confidence = clamp(raw_confidence - penalty_sum, 0.05, 0.99)`

Them metadata:

- `degraded: bool`
- `missing_sources: list[str]`
- `penalty_applied: float`
- `fallback_used: bool`

---

## 10. Tich hop vao codebase

### 10.1 New modules

- `src/enrichment/provider_mesh/models.py`
- `src/enrichment/provider_mesh/budget.py`
- `src/enrichment/provider_mesh/circuit_breaker.py`
- `src/enrichment/provider_mesh/key_pool.py`
- `src/enrichment/provider_mesh/router.py`
- `src/enrichment/provider_mesh/cache.py`
- `src/enrichment/provider_mesh/facade.py`
- `src/enrichment/provider_mesh/degrade.py`

### 10.2 Graceful shutdown

Khi GUI dong (cua so dong hoac app exit), `ProviderMeshFacade` phai duoc shutdown
truoc khi event loop ket thuc. Neu bo qua, cac inflight tasks se raise
`Task was destroyed but it is pending!` va HTTP sessions bi leak.

**Contract:**

`ProviderMeshFacade` expose method `async shutdown()`:
- Cancel tat ca asyncio.Task dang chay trong BudgetManager.
- Doi chung ket thuc voi `asyncio.gather(*tasks, return_exceptions=True)`.
- Goi `await http_session.aclose()` cho moi provider client.

**Hook vao GUI close** trong `src/gui/__main__.py`:

```python
# Hien tai: GUI dung _loop (asyncio event loop rieng trong daemon thread)
# Them vao closeEvent hoac on_close callback:
def _on_app_closing():
    if mesh_facade is not None:
        asyncio.run_coroutine_threadsafe(
            mesh_facade.shutdown(), _loop
        ).result(timeout=3.0)  # cho toi da 3s truoc khi force exit
```

Timeout 3.0s la hard limit — neu inflight task khong cancel kip, chap nhan force
close de tranh GUI treo khi nguoi dung dong app.

### 10.3 Files can sua

- `src/config.py`
  - them bien:
    - `serpapi_api_keys` (comma-separated)
    - `provider_mesh_enabled`
    - hedge/retry/breaker/cache settings

- `src/gui/__main__.py`
  - khoi tao shared `ProviderMeshFacade`
  - inject vao `ManualSignalRunner`, `EnrichmentService`, `IChingFilter`

- `src/manual_signal/sources.py`
  - `SerpSignalSource` dung mesh facade thay vi call truc tiep single-shot
  - bo sung degraded payload cho UI

- `src/enrichment/data_gatherer.py`
  - route `serp`/`gemini_search` qua mesh

- `src/iching/filter.py` + `src/iching/rag/chain.py`
  - dung same mesh-aware gemini client de tranh starvation/tai key

---

## 11. Observability bat buoc

Metrics:

- `provider_request_total{provider,key,outcome}`
- `provider_timeout_total{provider,key}`
- `provider_latency_ms_bucket{provider,key,operation}`
- `provider_circuit_state{provider,key}`
- `provider_hedge_fired_total{provider,operation}`
- `cache_hit_total{provider,cache_type}`
- `analyze_degraded_total{missing_sources}`
- `analyze_e2e_latency_ms`

Logs co structure:

- `trace_id`, `market_id`, `operation`, `selected_key`
- `attempt`, `hedged`, `timeout_budget_remaining_ms`
- `degraded`, `missing_sources`, `penalty_applied`

Alert:

- `P95 analyze > 20s` trong 5p
- `error_rate > 1%` trong 10p
- `all_keys_open_circuit` cho bat ky provider

---

## 12. Rollout plan

### Phase 0 - Instrument only (1-2 ngay)

- Them metrics/log, chua doi behavior.
- Baseline: p50/p95/error theo provider.

### Phase 1 - Manual Signal only (2-3 ngay)

- Bat mesh cho `SerpSignalSource` + `GeminiSignalSource`.
- Flag: `PROVIDER_MESH_ENABLED_MANUAL=1`.

### Phase 2 - Enrichment + I-Ching (2-4 ngay)

- Di chuyen call provider vao mesh.
- Chay canary 10% -> 50% -> 100%.

### Phase 3 - Hedging + stale-if-error full (2 ngay)

- Bat hedge theo operation.
- Bat stale cache fallback.

### Phase 4 - SLO tuning (lien tuc)

- Dieu chinh timeout/hedge delay theo metric that.
- Chot penalty matrix theo quality analysis.

Rollback:

- Tat nhanh qua env:
  - `PROVIDER_MESH_ENABLED=0`
  - `PROVIDER_HEDGING_ENABLED=0`

---

## 13. Test strategy

Unit tests:

- Router chon key theo health score
- Breaker state transitions
- Retry + hedge behavior
- Budget exhaustion handling
- Degrade penalty calculation

Integration tests:

- Serp timeout + Gemini success -> degraded + confidence giam dung
- Serp success + Gemini timeout -> degraded + confidence giam dung
- Ca hai timeout + stale cache available -> fallback stale + degraded
- Ca hai timeout + khong cache -> no_data/fail-open theo policy tong

Load tests:

- 100/300/500 concurrent analyze
- Validate `P95 <= 20s`, timeout <= 1%

Chaos tests:

- Inject random 504/timeout 20-40%
- Verify breaker + hedge + cache van giu SLO

---

## 14. Acceptance criteria

- [ ] P95 Analyze <= 20s tren canary traffic
- [ ] Timeout/Error <= 1% trong 24h
- [ ] Ty le `degraded` co the quan sat ro theo nguon
- [ ] Khong co starvation giua cac luong (tat ca high priority)
- [ ] Co rollback one-switch, khong downtime

---

## 15. Decision log

- D1: Uu tien cao nhat la stability.
- D2: Chon fail-open co kiem soat.
- D3: Tat ca luong deu high priority.
- D4: SLO muc tieu P95 <= 20s, error <= 1%.
- D5: Budget API la unlimited.
- D6: Chap nhan short cache 30-90s.
- D7: Giam confidence theo nguon bi mat.
- D8: Chon `Provider Mesh trong app` (khong gateway service rieng o phase dau). Xem ADR-01 ben duoi.

---

## 16. ADR-01: In-process Mesh vs External Gateway

**Trang thai:** Accepted (2026-04-06)

### Boi canh

Can giam timeout SerpAPI + Gemini ma khong them infrastructure moi o phase nay.
App la desktop GUI (single-process), chay tren may tinh ca nhan, khong co
container orchestration.

### Cac phuong an xem xet

| | In-process Mesh | External Gateway (sidecar/microservice) |
|---|---|---|
| **Do phuc tap** | Thap — pure Python, cung process | Cao — them HTTP hop, deploy rieng |
| **Latency overhead** | 0 (in-memory call) | +1-5ms moi hop |
| **State persistence** | Mat khi app restart | Giu duoc giua cac session |
| **Rollback** | Tat 1 env var | Rollback service rieng, kho hon |
| **Observability** | Logs/metrics trong app | Tap trung hon nhung phuc tap deploy |
| **Scale out** | Khong can (single user) | Phu hop khi multi-instance |

### Quyet dinh

Chon **in-process mesh** vi:

1. App la single-process desktop — khong co nhu cau share state giua nhieu instance.
2. Zero latency overhead la quan trong voi SLO 20s end-to-end.
3. Rollback don gian (`PROVIDER_MESH_ENABLED=0`) la yeu cau bat buoc (D1).
4. Phase dau can ship nhanh — gateway tang thoi gian deploy gap doi.

### Dieu kien xem xet lai

Chuyen sang gateway neu:
- App can chay multi-instance (nhieu cua so / nhieu user).
- Can share circuit breaker state giua cac process.
- Infrastructure da san sang container orchestration.

---

## 17. Task Execution Tracker

### ✅ DONE Task 1 - Scaffold `provider_mesh` core modules
- Da tao day du:
  - `src/enrichment/provider_mesh/models.py`
  - `src/enrichment/provider_mesh/budget.py`
  - `src/enrichment/provider_mesh/circuit_breaker.py`
  - `src/enrichment/provider_mesh/key_pool.py`
  - `src/enrichment/provider_mesh/router.py`
  - `src/enrichment/provider_mesh/cache.py`
  - `src/enrichment/provider_mesh/facade.py`
  - `src/enrichment/provider_mesh/degrade.py`
  - `src/enrichment/provider_mesh/__init__.py`

### ✅ DONE Task 2 - Add mesh + hedge + breaker + cache config
- Da bo sung bien cau hinh trong `src/config.py`:
  - `provider_mesh_enabled`, `provider_hedging_enabled`
  - budget/stage timeout
  - retry/hedge delay
  - cache TTL + stale-if-error
  - breaker threshold/window/cooldown/probe
  - multi-key input: `serpapi_api_keys`, `gemini_text_api_keys`

### ✅ DONE Task 3 - Wire mesh vao luong Manual/Enrichment/I-Ching
- Da tich hop trong `src/gui/__main__.py`:
  - khoi tao `ProviderMeshFacade` khi `provider_mesh_enabled=1`
  - inject adapter mesh cho:
    - Manual Signal
    - Enrichment
    - TimeChecker / LiveState verifier
    - I-Ching filter (llm client)
- Da cap nhat `src/enrichment/worker.py` de uu tien mesh trong worker mode.

### ✅ DONE Task 4 - Graceful shutdown cho mesh facade
- Da them `async shutdown()` trong `src/enrichment/provider_mesh/facade.py`:
  - cancel inflight tasks co track
  - gather `return_exceptions=True`
  - close best-effort Gemini aio clients
- Da hook shutdown trong `finally` cua `src/gui/__main__.py`.

### ✅ DONE Task 5 - Degraded metadata + confidence penalty + tests
- Manual signal:
  - bo sung metadata (`degraded`, `missing_sources`, `penalty_applied`, `fallback_used`) vao `SourceResult`
  - publish metadata qua event `MANUAL_SIGNAL_SOURCE_DONE`
- Enrichment:
  - bo sung degrade fields vao `GatheredData` + `EnrichedSignalEvent`
  - ap penalty vao `confidence_score` khi degraded
- Test:
  - them `tests/enrichment/test_provider_mesh.py`
  - cap nhat/verify cac bo test lien quan GUI/manual/enrichment/events/iching.
