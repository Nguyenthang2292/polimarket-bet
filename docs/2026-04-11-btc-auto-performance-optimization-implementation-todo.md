# BTC Auto Performance Optimization Implementation To-Do

Nguon yeu cau: docs/2026-04-11-btc-auto-performance-optimization-design.md  
Ngay tao: 2026-04-11  
Muc tieu: toi uu hieu nang src/btc_auto theo uu tien impact > safety > effort, giu nguyen behavior nghiep vu, co benchmark truoc/sau va gate regression ro rang.

## Definition of Done tong

- [ ] Co baseline benchmark cho train, feature build, predict, online update, memory.
- [ ] Hoan tat Wave 1 (vectorization + memory-path cleanup) theo checklist.
- [ ] Khong doi behavior nghiep vu (signal decision parity dat tieu chi).
- [ ] Test suite lien quan btc_auto va btc_auto/ml xanh.
- [ ] Co bao cao before/after cho cac metric chinh.
- [ ] Chi mo Wave 2/3 neu metric cho thay con bottleneck lon.

## Guardrails (bat buoc)

- [ ] Khong doi threshold, ensemble weights, label logic, persistence path.
- [ ] Khong them log nhay cam (token/credential).
- [ ] Khong doi data flow persistence hien tai.
- [ ] Moi toi uu deu co check parity output va regression test.

## Scope file du kien thay doi

### Files can sua (Wave 1 core)

- [ ] src/btc_auto/ml/trainer.py
- [ ] src/btc_auto/ml/feature_builder.py
- [ ] src/btc_auto/ml/ml_signal_engine.py
- [ ] src/btc_auto/ml/models/bayesian_model.py
- [ ] src/btc_auto/ml/backtester.py

### Files test du kien cap nhat/bo sung

- [ ] tests/btc_auto/ml/test_feature_builder.py
- [ ] tests/btc_auto/ml/test_ml_signal_engine.py
- [ ] tests/btc_auto/ml/test_bayesian_model.py
- [ ] tests/btc_auto/ml/test_backtester.py
- [ ] tests/btc_auto/ml/test_integration_pipeline.py

### Optional files (chi khi can, sau profile)

- [ ] src/btc_auto/signal_engine.py
- [ ] docs/2026-04-11-btc-auto-performance-optimization-design.md (append decision updates)

## Phase 0 - Baseline benchmark va lock contracts

- [ ] Chot input fixture benchmark co tinh dai dien (single-process, single-market).
- [ ] Do baseline metric:
- [ ] - End-to-end train runtime (trainer).
- [ ] - Feature batch build runtime (feature_builder).
- [ ] - Predict latency va online-update latency (ml_signal_engine).
- [ ] - Peak RSS/alloc pressure quanh hot path.
- [ ] Luu ket qua baseline vao artifacts/report markdown.
- [ ] Chot tolerance parity output (exact hoac numeric tolerance) cho regression.

Exit criteria Phase 0:
- [ ] Co bang baseline metric + test contract parity duoc thong nhat.

## Phase 1 - Regression safety net truoc toi uu

- [ ] Bo sung test cho sequence alignment index/end-index trong trainer.
- [ ] Bo sung test parity bucket semantics cho bayesian update_batch/predict_batch.
- [ ] Bo sung test dtype boundary (float32/int8/int64) cho cac ham hot.
- [ ] Bo sung test online update path de dam bao order va behavior khong doi.

Exit criteria Phase 1:
- [ ] Test safety net chay xanh truoc khi toi uu.

## Phase 2 - Wave 1 implementation (impact cao, rui ro thap-vua)

### 2.1 trainer.py

- [ ] Toi uu _build_sequences:
- [ ] - Thay loop copy cua so bang sliding-window/stride-safe approach.
- [ ] - Dam bao contiguous safety check va fallback an toan neu can.
- [ ] Toi uu evaluate remap:
- [ ] - Loai bo dict+loop map neu co the vectorized index remap.
- [ ] - Giu fallback 0.5 cho phan tu khong co sequence.
- [ ] Giam np.asarray/astype lap lai tren duong hot.

### 2.2 feature_builder.py

- [ ] Vectorize time encoding (hour_sin/cos, dow_sin/cos), bo loop per-row.
- [ ] Chuan hoa dtype flow float32 o cac doan co the.
- [ ] Dam bao khong phat sinh NaN/Inf sau vectorization.

### 2.3 ml_signal_engine.py

- [ ] Toi uu on_trade_result/_trigger_online_update:
- [ ] - Giam temporary allocations.
- [ ] - Doi triple list-comprehension sang single-pass construction.
- [ ] Giam convert lap lai trong predict path (convert boundary 1 lan).

### 2.4 bayesian_model.py

- [ ] Toi uu predict_proba_batch/update_batch:
- [ ] - Giam per-row overhead, uu tien grouped/batch bucketing.
- [ ] - Giu nguyen bucket semantics hien tai.
- [ ] Giam asarray lap lai trong predict/update don le neu khong can.

### 2.5 backtester.py

- [ ] Toi uu extraction/list conversion sang direct array path noi bo.
- [ ] Kiem soat dtype va copy count trong flow tao dataset.

Exit criteria Phase 2:
- [ ] Wave 1 code hoan tat va test lien quan xanh.

## Phase 3 - Verify after Wave 1

- [ ] Chay lai benchmark y het Phase 0.
- [ ] So sanh before/after theo metric:
- [ ] - train runtime
- [ ] - feature build runtime
- [ ] - predict + online update latency
- [ ] - memory
- [ ] Chay parity check output tren fixed dataset.
- [ ] Chay full test subset btc_auto.

Exit criteria Phase 3:
- [ ] Co bao cao before/after + xac nhan khong regression.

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

- [ ] Cap nhat design decision log voi ket qua implementation.
- [ ] Viet changelog toi uu hieu nang (what changed, why, measured impact).
- [ ] Chot runbook benchmark de theo doi drift sau nay.
- [ ] Chot danh sach task deferred (neu co) cho sprint tiep theo.

Exit criteria Phase 6:
- [ ] To-do dong trang thai, co evidence benchmark + test + parity.

## Checklist command goi y

- [ ] Run test subset:
- [ ] - pytest tests/btc_auto -q
- [ ] - pytest tests/btc_auto/ml -q
- [ ] Run focused tests sau moi muc toi uu.
- [ ] Run benchmark scripts/profiler scripts da chot o Phase 0.

## Risks can theo doi trong luc lam

- [ ] Sequence alignment drift sau toi uu sliding window.
- [ ] Bayesian semantic drift do grouped update.
- [ ] Hidden dtype drift dan den sai so tinh toan.
- [ ] Benchmark sai do do trong moi truong khong giong runtime thread thuc te.

---

Ready to execute Phase 0 when requested.
