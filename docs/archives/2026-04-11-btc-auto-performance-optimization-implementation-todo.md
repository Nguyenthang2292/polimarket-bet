# BTC Auto Performance Optimization Implementation To-Do

Nguon yeu cau: docs/2026-04-11-btc-auto-performance-optimization-design.md  
Ngay tao: 2026-04-11  
Muc tieu: toi uu hieu nang src/btc_auto theo uu tien impact > safety > effort, giu nguyen behavior nghiep vu, co benchmark truoc/sau va gate regression ro rang.

## Definition of Done tong

- [x] Co baseline benchmark cho train, feature build, predict, online update, memory.
- [x] Hoan tat Wave 1 (vectorization + memory-path cleanup) theo checklist.
- [x] Khong doi behavior nghiep vu (signal decision parity dat tieu chi).
- [x] Test suite lien quan btc_auto va btc_auto/ml xanh.
- [x] Co bao cao before/after cho cac metric chinh.
- [x] Chi mo Wave 2/3 neu metric cho thay con bottleneck lon.

## Guardrails (bat buoc)

- [x] Khong doi threshold, ensemble weights, label logic, persistence path.
- [x] Khong them log nhay cam (token/credential).
- [x] Khong doi data flow persistence hien tai.
- [x] Moi toi uu deu co check parity output va regression test.

## Scope file du kien thay doi

### Files can sua (Wave 1 core)

- [x] src/btc_auto/ml/trainer.py
- [x] src/btc_auto/ml/feature_builder.py
- [x] src/btc_auto/ml/ml_signal_engine.py
- [x] src/btc_auto/ml/models/bayesian_model.py
- [x] src/btc_auto/ml/backtester.py

### Files test du kien cap nhat/bo sung

- [x] tests/btc_auto/ml/test_feature_builder.py
- [x] tests/btc_auto/ml/test_ml_signal_engine.py
- [x] tests/btc_auto/ml/test_bayesian_model.py
- [x] tests/btc_auto/ml/test_backtester.py
- [x] tests/btc_auto/ml/test_integration_pipeline.py
- [x] tests/btc_auto/ml/test_trainer.py (bo sung moi)

### Optional files (chi khi can, sau profile)

- [ ] src/btc_auto/signal_engine.py
- [x] docs/2026-04-11-btc-auto-performance-optimization-design.md (append decision updates)

## Phase 0 - Baseline benchmark va lock contracts

- [x] Chot input fixture benchmark co tinh dai dien (single-process, single-market).
- [x] Do baseline metric:
- [x] - End-to-end train runtime (trainer).
- [x] - Feature batch build runtime (feature_builder).
- [x] - Predict latency va online-update latency (ml_signal_engine).
- [x] - Peak RSS/alloc pressure quanh hot path.
- [x] Luu ket qua baseline vao artifacts/report markdown.
- [x] Chot tolerance parity output (exact hoac numeric tolerance) cho regression.

Exit criteria Phase 0:
- [x] Co bang baseline metric + test contract parity duoc thong nhat.

## Phase 1 - Regression safety net truoc toi uu

- [x] Bo sung test cho sequence alignment index/end-index trong trainer.
- [x] Bo sung test parity bucket semantics cho bayesian update_batch/predict_batch.
- [x] Bo sung test dtype boundary (float32/int8/int64) cho cac ham hot.
- [x] Bo sung test online update path de dam bao order va behavior khong doi.

Exit criteria Phase 1:
- [x] Test safety net chay xanh truoc khi toi uu.

## Phase 2 - Wave 1 implementation (impact cao, rui ro thap-vua)

### 2.1 trainer.py

- [x] Toi uu _build_sequences:
- [x] - Thay loop copy cua so bang sliding-window/stride-safe approach.
- [x] - Dam bao contiguous safety check va fallback an toan neu can.
- [x] Toi uu evaluate remap:
- [x] - Loai bo dict+loop map neu co the vectorized index remap.
- [x] - Giu fallback 0.5 cho phan tu khong co sequence.
- [x] Giam np.asarray/astype lap lai tren duong hot.

### 2.2 feature_builder.py

- [x] Vectorize time encoding (hour_sin/cos, dow_sin/cos), bo loop per-row.
- [x] Chuan hoa dtype flow float32 o cac doan co the.
- [x] Dam bao khong phat sinh NaN/Inf sau vectorization.

### 2.3 ml_signal_engine.py

- [x] Toi uu on_trade_result/_trigger_online_update:
- [x] - Giam temporary allocations.
- [x] - Doi triple list-comprehension sang single-pass construction.
- [x] Giam convert lap lai trong predict path (convert boundary 1 lan).

### 2.4 bayesian_model.py

- [x] Toi uu predict_proba_batch/update_batch:
- [x] - Giam per-row overhead, uu tien grouped/batch bucketing.
- [x] - Giu nguyen bucket semantics hien tai.
- [x] Giam asarray lap lai trong predict/update don le neu khong can.

### 2.5 backtester.py

- [x] Toi uu extraction/list conversion sang direct array path noi bo.
- [x] Kiem soat dtype va copy count trong flow tao dataset.

Exit criteria Phase 2:
- [x] Wave 1 code hoan tat va test lien quan xanh.

## Phase 3 - Verify after Wave 1

- [x] Chay lai benchmark y het Phase 0.
- [x] So sanh before/after theo metric:
- [x] - train runtime
- [x] - feature build runtime
- [x] - predict + online update latency
- [x] - memory
- [x] Chay parity check output tren fixed dataset.
- [x] Chay full test subset btc_auto.

Exit criteria Phase 3:
- [x] Co bao cao before/after + xac nhan khong regression.

## Phase 4 - Wave 2 gate (chi mo neu can)

Dieu kien mo Wave 2:
- [ ] Sau Wave 1 van con bottleneck lon tren benchmark.

Neu mo Wave 2:
- [ ] Memory layout tuning sau profile (copy elimination bo sung).
- [ ] Preallocation refinement o duong update/train.
- [ ] Bayesian grouped path nang cao (neu chua dat target).

Exit criteria Phase 4:
- [ ] Co gain bo sung ro rang va khong regression.

## Phase 5 - Wave 3 gate (Numba/Cython/native, optional)

Dieu kien mo Wave 3:
- [ ] Wave 2 khong dat muc gain mong muon.
- [ ] Co bang chung hotspot con lai la kernel tinh toan thuần.

Neu mo Wave 3:
- [ ] POC Numba cho kernel duoc profile-confirm.
- [ ] Danh gia startup overhead, deploy complexity, maintainability.
- [ ] Chi merge neu gain thuc te xung dang trade-off.

Exit criteria Phase 5:
- [ ] Quyết dinh go/no-go co du lieu benchmark va rui ro van hanh.

## Phase 6 - Finalization va handoff

- [x] Cap nhat design decision log voi ket qua implementation.
- [x] Viet changelog toi uu hieu nang (what changed, why, measured impact).
- [x] Chot runbook benchmark de theo doi drift sau nay.
- [x] Chot danh sach task deferred (neu co) cho sprint tiep theo.

Exit criteria Phase 6:
- [x] To-do dong trang thai, co evidence benchmark + test + parity.

## Checklist command goi y

- [x] Run test subset:
- [x] - pytest tests/btc_auto -q
- [x] - pytest tests/btc_auto/ml -q
- [x] Run focused tests sau moi muc toi uu.
- [x] Run benchmark scripts/profiler scripts da chot o Phase 0.

## Risks can theo doi trong luc lam

- [x] Sequence alignment drift sau toi uu sliding window.
- [x] Bayesian semantic drift do grouped update.
- [x] Hidden dtype drift dan den sai so tinh toan.
- [x] Benchmark sai do do trong moi truong khong giong runtime thread thuc te.

---

Note gate:
- Wave 2/3 khong mo vi chua co bang chung bottleneck lon ton tai sau Wave 1.
