# Wallet Copy-Trade Implementation To-Do

Nguon yeu cau: docs/2026-04-14-wallet-copy-trade-design.md
Ngay tao: 2026-04-14
Muc tieu: trien khai full runtime wallet copy-trade theo huong Dune-first (bootstrap + daily rescan), CLOB monitor real-time 30s, va execute copy order qua BTCExecutor/BTCSessionManager da co.

## Definition of Done tong

- [x] Co module `wallet_copy` day du trong `src/btc_auto/wallet_copy/` voi cac thanh phan scanner, scorer, monitor, signal generator, decision, runtime, repository, models.
- [ ] Du lieu bootstrap 500 wallets tu Dune va ghi thanh cong vao bang `wallet_profiles` + `wallet_trades`.
- [x] Co scoring + disqualify rules, va tu dong chon top wallets tracked theo `min_score_to_track` + `track_top_n`.
- [x] Monitor CLOB detect entry/exit moi 30s cho tracked wallets, khong starvation.
- [x] Validation pipeline chay dung thu tu (cheap -> expensive), reject signal sai ly do ro rang.
- [x] Sizing copy_ratio theo wallet score, hard-cap theo bankroll va `max_single_bet_usdc`.
- [x] Runtime su dung lai `BTCExecutor` + `BTCSessionManager` + unresolved queue + TP engine.
- [x] Exit strategy du 3 nhanh: resolve-time, unresolved reconcile, optional early TP close.
- [x] Co config `wallet_copy` trong `control_config.yaml` + env `DUNE_API_KEY`.
- [x] Co unit/integration tests cho scorer, monitor diff, signal validation, decision sizing, runtime main loop.
- [ ] Paper mode chay on dinh toi thieu 7 ngay truoc khi bat live.

## Scope file du kien thay doi

### Files moi can tao

- [x] `src/btc_auto/wallet_copy/__init__.py`
- [x] `src/btc_auto/wallet_copy/models.py`
- [x] `src/btc_auto/wallet_copy/repository.py`
- [x] `src/btc_auto/wallet_copy/scanner.py`
- [x] `src/btc_auto/wallet_copy/scorer.py`
- [x] `src/btc_auto/wallet_copy/monitor.py`
- [x] `src/btc_auto/wallet_copy/signal_generator.py`
- [x] `src/btc_auto/wallet_copy/decision.py`
- [x] `src/btc_auto/wallet_copy/runtime.py`
- [x] `tests/btc_auto/wallet_copy/test_scorer.py`
- [x] `tests/btc_auto/wallet_copy/test_monitor.py`
- [x] `tests/btc_auto/wallet_copy/test_signal_generator.py`
- [x] `tests/btc_auto/wallet_copy/test_decision.py`
- [x] `tests/btc_auto/wallet_copy/test_runtime_integration.py`
- [x] `tests/btc_auto/wallet_copy/test_scanner.py`

### Files hien co can sua

- [x] `src/db/models.py` (them table definitions cho wallet copy-trade)
- [x] `control_config.yaml` (them block `wallet_copy`)
- [x] `.env.example` (them `DUNE_API_KEY`)
- [ ] `src/btc_auto/__init__.py` (neu can expose config/runtime glue)
- [x] `main.py` (wire runtime lifecycle qua `src/gui/__main__.py` khi app start/stop)

### Tai lieu can cap nhat

- [x] `docs/2026-04-14-wallet-copy-trade-design.md`
- [x] `docs/2026-04-14-wallet-copy-trade-implementation-todo.md`
- [x] `docs/tp-position-operator-guide.md` (bo sung phan copy-trade operations)

## Phase 0 - Alignment va implementation contract

- [x] Chot ten class + interface cuoi cung theo design:
- [x] - `DuneWalletScanner`
- [x] - `WalletPerformanceScorer`
- [x] - `WalletActivityMonitor`
- [x] - `CopySignalGenerator`
- [x] - `CopyTradeDecisionEngine`
- [x] - `WalletCopyRuntime`
- [x] Chot naming convention id/key:
- [x] - `WalletTrade.id = {wallet}#{trade_id}`
- [x] - `CopyPosition.id = {our_order_id}`
- [x] - `WalletProfile.sk = #PROFILE`
- [x] Chot source-of-truth policy:
- [x] - Dune cho bootstrap/scoring
- [x] - CLOB chi cho realtime supplement
- [x] Chot fail policy:
- [x] - scanner loi: retry, khong crash runtime
- [x] - decision/execution loi: log + skip signal
- [x] - unresolved queue bat buoc reconcile moi tick

Exit criteria Phase 0:

- [x] Team thong nhat API contract, naming, va non-goals de tranh scope creep.

## Phase 1A - Data models + repository

### 1A.1 Models

- [x] Tao dataclass `WalletProfile` dung fields theo design.
- [x] Tao dataclass `WalletTrade` dung fields theo design.
- [x] Tao dataclass `CopyPosition` dung fields theo design.
- [x] Tao dataclass `NewPositionEvent` dung fields theo design.
- [x] Tao config models:
- [x] - `WalletCopyConfig`
- [x] - `WalletCopyScannerConfig`
- [x] - `WalletCopyMonitorConfig`
- [x] - `WalletCopySignalConfig`
- [x] - `WalletCopySizingConfig`
- [x] - `WalletCopyExitConfig`
- [x] Tao `BtcaLikeConfig` de bridge voi BTCExecutor.

### 1A.2 DynamoDB table definitions

- [x] Them `wallet_profiles` vao `TABLE_DEFINITIONS`.
- [x] Them `wallet_trades` vao `TABLE_DEFINITIONS`.
- [x] Them `copy_positions` vao `TABLE_DEFINITIONS`.
- [x] Khai bao GSI dung yeu cau query:
- [x] - `score-index`
- [x] - `market-index`
- [x] - `wallet-index`
- [x] - `status-index`
- [x] Verify key types la string-compatible cho GSI partition keys.

### 1A.3 Repository CRUD

- [x] Implement `upsert_wallet_profile(profile)`.
- [x] Implement `get_wallet_profile(address)`.
- [x] Implement `list_all_wallet_profiles()`.
- [x] Implement `get_tracked_wallets()`.
- [x] Implement `count_wallet_profiles()`.
- [x] Implement `upsert_wallet_trade(trade)`.
- [x] Implement `bulk_insert_wallet_trades(trades)`.
- [x] Implement `close_wallet_trade(wallet_address, market_id, closed_at)`.
- [x] Implement `record_copy_position_open(event, position)`.
- [x] Implement `close_copy_position(order_id, pnl_usdc)`.
- [x] Implement unresolved queue helpers:
- [x] - `add_to_unresolved_queue()`
- [x] - `get_unresolved_positions()`
- [x] - `remove_from_unresolved_queue()`

Exit criteria Phase 1A:

- [x] Co the upsert/query day du 3 bang voi tests pass va khong loi schema.

## Phase 1B - Dune scanner (bootstrap + daily rescan)

- [x] Tao Dune client wrapper (execute query + poll execution status).
- [x] Implement `bootstrap()`:
- [x] - skip neu da co wallet_profiles
- [x] - fetch top wallets query
- [x] - map row -> WalletProfile
- [x] - upsert profile
- [x] - fetch chi tiet trade history tung wallet
- [x] - bulk insert wallet_trades
- [x] Implement `daily_rescan(limit=500)`:
- [x] - refresh metrics
- [x] - upsert profile
- [x] - tra ve danh sach addresses updated
- [x] Handle retry/backoff khi Dune API timeout/rate-limit.
- [x] Log metrics scanner:
- [x] - total rows
- [x] - success/fail count
- [x] - scan latency

Exit criteria Phase 1B:

- [ ] Bootstrap chay 1 lan thanh cong tren env test, co du lieu 500 wallets.

## Phase 1C - Scorer + disqualification

- [x] Implement `score_wallet(profile)` theo weighted formula.
- [x] Implement `_consistency_score(profile)`.
- [x] Implement `check_disqualified(profile)` voi 5 hard rules.
- [x] Implement helper rank/select tracked wallets:
- [x] - score >= min_score_to_track
- [x] - gioi han top N tracked
- [x] - force untrack neu disqualified
- [x] Ghi `score`, `is_tracked`, `is_disqualified`, `disqualify_reason` ve DB.

### Unit tests scorer

- [x] score wallet happy path (win_rate/roi/sharpe cao).
- [x] cap behavior cho roi/sharpe/diversity.
- [x] disqualify khi `total_trades < 20`.
- [x] disqualify khi `inactive_30d`.
- [x] disqualify khi `market_diversity < 3`.
- [x] disqualify khi `win_rate < 0.55`.
- [x] disqualify khi `roi_90d < 0`.

Exit criteria Phase 1C:

- [x] Top tracked wallets duoc chon on dinh va deterministic theo input.

## Phase 2A - Activity monitor + trade ingester

- [x] Implement monitor loop poll 30s.
- [x] Load tracked wallets moi vong (khong cache list co dinh).
- [x] Implement `_fetch_open_positions(address)` qua PositionsAPIProvider.
- [x] Implement diff detection voi `_last_known` in-memory.
- [x] Emit `NewPositionEvent` khi phat hien market moi.
- [x] Ignore entries nho hon `min_source_position_usdc`.
- [x] Detect exit khi market bien mat khoi snapshot hien tai.
- [x] Ingest WalletTrade OPEN ngay luc detect entry.
- [x] Close WalletTrade khi detect exit.
- [x] Handle restart behavior:
- [x] - vong dau sau restart sync snapshot
- [x] - khong phat false-positive event

### Unit/integration tests monitor

- [x] entry moi -> emit event + insert OPEN trade.
- [x] exit -> close trade.
- [x] position nho hon threshold -> khong emit.
- [x] API fail 1 wallet -> khong crash toan monitor loop.
- [x] restart snapshot sync -> khong duplicate event.

Exit criteria Phase 2A:

- [x] Event flow monitor on dinh trong test scenario 10 wallets polling.

## Phase 2B - Signal generator validation pipeline

- [x] Implement `next_signal()` non-blocking (`get_nowait`).
- [x] Implement validation checks:
- [x] - market still active
- [x] - time to resolution >= min hours
- [x] - liquidity >= min_liquidity_usdc
- [x] - not already in OPEN copy position
- [x] - no duplicate in dedup window
- [x] - price drift <= max_price_drift_pct
- [x] Log reject reason theo ten rule.
- [x] Return `None` neu queue rong hoac bi reject.

### Unit tests signal generator

- [x] queue empty -> None.
- [x] market not found -> None.
- [x] fail tung rule -> reject + log reason.
- [x] pass full pipeline -> return event.

Exit criteria Phase 2B:

- [x] Validation pipeline reject dung ly do, pass dung signal.

## Phase 3A - Decision engine + sizing bridge

- [x] Implement `compute_copy_stake()`.
- [x] Clamp ratio trong range [base, max].
- [x] Cap stake theo bankroll + `max_single_bet_usdc`.
- [x] Floor stake theo `min_bet_usdc`.
- [x] Implement mapper `NewPositionEvent -> synthetic market/signal` cho BTCExecutor.
- [x] Implement `decide_and_execute()`:
- [x] - goi `place_order`
- [x] - log skip info neu `None`
- [x] - tra ve position neu thanh cong

### Unit tests decision

- [x] sizing score=70 dung base ratio.
- [x] sizing score=100 dung max ratio.
- [x] sizing bi cap boi bankroll.
- [x] sizing bi cap boi max single bet.
- [x] place_order skip -> return None + co skip_info.

Exit criteria Phase 3A:

- [x] Decision layer tao stake dung cong thuc va execute bridge chay duoc.

## Phase 3B - Runtime integration va lifecycle

- [x] Implement `WalletCopyRuntime.__init__()` wiring day du components.
- [x] Implement `run()` main loop:
- [x] - bootstrap neu DB rong
- [x] - score va mark tracked
- [x] - start background tasks (daily rescan, monitor, tp)
- [x] - vong lap process tick
- [x] Implement `_process_entry_once()` logic:
- [x] - check session RUNNING
- [x] - neu co active position -> xu ly exit
- [x] - lay signal + decide + execute
- [x] - set active_position + record copy position open
- [x] Implement `_daily_rescan_loop()`.
- [x] Implement `_rescore_and_update_tracked()`.

Exit criteria Phase 3B:

- [x] Runtime boot thanh cong va co the xu ly cycle entry->position open.

## Phase 4 - Exit strategy (3 nhanh)

### 4.1 Resolve-time settlement

- [x] Implement `_handle_active_position_exit()`.
- [x] Neu chua den `closes_at` -> return.
- [x] Neu den `closes_at` va co pnl -> settle + close + clear active.
- [x] Neu `pnl is None` va qua grace -> defer unresolved + clear active.

### 4.2 Unresolved reconciliation

- [x] Implement `_reconcile_unresolved_positions()` moi tick.
- [x] Retry unresolved den khi co pnl.
- [x] Settle thanh cong -> close position + remove queue.

### 4.3 Optional early TP close

- [x] Wire `PositionTakeProfitService` cho copy runtime.
- [x] Dam bao close path su dung chung MarketCloseExecutor.
- [x] Dam bao settle callback cap nhat session + repository dung 1 lan.

### Tests exit

- [x] resolve on-time co pnl.
- [x] unresolved defer sau grace.
- [x] unresolved eventually settled.
- [x] early TP close path khong double-settle.

Exit criteria Phase 4:

- [ ] Khong co active position bi ket vo thoi han; unresolved queue duoc drain dung.

## Phase 5 - Config, env, wiring app

- [x] Them block `wallet_copy` vao `control_config.yaml` voi default an toan.
- [x] Them `.env.example` key `DUNE_API_KEY`.
- [x] Parse config wallet_copy vao runtime config model.
- [x] Wire run mode:
- [x] - `enabled=false` mac dinh
- [x] - cho phep `dry_run=true` paper mode
- [x] - isolate `dynamodb_table_prefix=copy-trade`
- [x] Validate config range:
- [x] - `poll_interval_sec >= 5`
- [x] - `track_top_n` hop ly
- [x] - `max_copy_ratio >= base_copy_ratio`

Exit criteria Phase 5:

- [x] Runtime co the bat/tat qua config ma khong anh huong BTCA runtime chinh.

## Phase 6 - Logging, metrics, ops visibility

- [x] Standardize log events:
- [x] - bootstrap start/success/fail
- [x] - daily rescan start/success/fail
- [x] - tracked wallets changed
- [x] - signal rejected reason
- [x] - order opened/skipped/closed
- [x] - unresolved deferred/reconciled
- [x] Add counters/gauges:
- [x] - `wallet_copy_tracked_count`
- [x] - `wallet_copy_signal_reject_total{reason}`
- [x] - `wallet_copy_open_positions`
- [x] - `wallet_copy_unresolved_count`
- [x] - `wallet_copy_daily_pnl_usdc`
- [ ] (Optional) GUI panel/telemetry hook cho tracked wallets + copy positions.
- [ ] (Optional) Telegram alerts cho open/close/degraded scanner.

Exit criteria Phase 6:

- [ ] Operator co the theo doi suc khoe runtime va ly do bo qua signal.

## Phase 7 - Test matrix va quality gate

### Unit test gate

- [x] `pytest tests/btc_auto/wallet_copy/test_scorer.py -q`
- [x] `pytest tests/btc_auto/wallet_copy/test_monitor.py -q`
- [x] `pytest tests/btc_auto/wallet_copy/test_signal_generator.py -q`
- [x] `pytest tests/btc_auto/wallet_copy/test_decision.py -q`

### Integration test gate

- [x] `pytest tests/btc_auto/wallet_copy/test_runtime_integration.py -q`
- [x] Bootstrap + monitor + signal + decision happy path pass.
- [x] Dune timeout/rate-limit retry pass.
- [x] CLOB API intermittent errors khong lam runtime crash.
- [x] Unresolved queue reconciliation eventual success pass.

### Static quality gate

- [x] `mypy src/btc_auto/wallet_copy`
- [ ] `pytest -q` (khong fail regression co san)

Exit criteria Phase 7:

- [ ] Toan bo test gate xanh truoc paper run.

## Phase 8 - Paper mode soak va go-live checklist

### Paper run (toi thieu 7 ngay)

- [ ] Chay `wallet_copy.enabled=true`, `dry_run=true`.
- [ ] Theo doi KPI moi ngay:
- [ ] - signal accepted/rejected ratio
- [ ] - average price drift tai luc detect
- [ ] - unresolved queue growth
- [ ] - virtual pnl theo ngay
- [ ] - tracked wallet churn
- [ ] Verify khong co deadlock `active_position`.
- [ ] Verify khong duplicate order cho cung market.

### Go-live gate

- [ ] Co bao cao paper mode + ket luan pass.
- [ ] Chot bankroll live ban dau (de xuat 300 USDC).
- [ ] Chot hard caps (`max_single_bet_usdc`, `max_copy_ratio`).
- [ ] Bat `dry_run=false` theo canary:
- [ ] - ngay 1: 1-3 wallets
- [ ] - ngay 2-3: 5 wallets
- [ ] - ngay 4+: full track_top_n neu on dinh
- [ ] Co rollback switch nhanh (`wallet_copy.enabled=false`).

Exit criteria Phase 8:

- [ ] Runtime live on dinh, khong anh huong runtime chinh, va co rollback ro rang.

## Open questions can chot truoc khi code

- [ ] Dune query id cuoi cung la bao nhieu (prod/staging)?
- [ ] `score` luu kieu nao de sort dung tren GSI (string padded hay numeric strategy khac)?
- [ ] Co can close theo tin hieu wallet nguon thoat lenh hay giu resolve/TP-only?
- [ ] Runtime copy-trade co can GUI panel rieng ngay Phase 1 khong, hay de Phase 2?
- [ ] Muc `min_source_position_usdc` de mac dinh bao nhieu cho canary (500 hay cao hon)?

## Rollback plan

- [ ] Tat feature flag: `wallet_copy.enabled=false`.
- [ ] Dung background monitor/scanner tasks an toan.
- [ ] Giu nguyen data tables de forensic, khong xoa ngay.
- [ ] Neu can clean state runtime:
- [ ] - clear unresolved queue
- [ ] - clear in-memory `_last_known`
- [ ] - verify `active_position` null truoc restart



