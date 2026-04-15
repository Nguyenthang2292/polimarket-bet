# Wallet Copy-Trade Implementation To-Do

Nguon yeu cau: docs/2026-04-14-wallet-copy-trade-design.md
Ngay tao: 2026-04-14
Muc tieu: trien khai full runtime wallet copy-trade theo huong Dune-first (bootstrap + daily rescan), CLOB monitor real-time 30s, va execute copy order qua BTCExecutor/BTCSessionManager da co.

## Definition of Done tong

- [ ] Co module `wallet_copy` day du trong `src/btc_auto/wallet_copy/` voi cac thanh phan scanner, scorer, monitor, signal generator, decision, runtime, repository, models.
- [ ] Du lieu bootstrap 500 wallets tu Dune va ghi thanh cong vao bang `wallet_profiles` + `wallet_trades`.
- [ ] Co scoring + disqualify rules, va tu dong chon top wallets tracked theo `min_score_to_track` + `track_top_n`.
- [ ] Monitor CLOB detect entry/exit moi 30s cho tracked wallets, khong starvation.
- [ ] Validation pipeline chay dung thu tu (cheap -> expensive), reject signal sai ly do ro rang.
- [ ] Sizing copy_ratio theo wallet score, hard-cap theo bankroll va `max_single_bet_usdc`.
- [ ] Runtime su dung lai `BTCExecutor` + `BTCSessionManager` + unresolved queue + TP engine.
- [ ] Exit strategy du 3 nhanh: resolve-time, unresolved reconcile, optional early TP close.
- [ ] Co config `wallet_copy` trong `control_config.yaml` + env `DUNE_API_KEY`.
- [ ] Co unit/integration tests cho scorer, monitor diff, signal validation, decision sizing, runtime main loop.
- [ ] Paper mode chay on dinh toi thieu 7 ngay truoc khi bat live.

## Scope file du kien thay doi

### Files moi can tao

- [ ] `src/btc_auto/wallet_copy/__init__.py`
- [ ] `src/btc_auto/wallet_copy/models.py`
- [ ] `src/btc_auto/wallet_copy/repository.py`
- [ ] `src/btc_auto/wallet_copy/scanner.py`
- [ ] `src/btc_auto/wallet_copy/scorer.py`
- [ ] `src/btc_auto/wallet_copy/monitor.py`
- [ ] `src/btc_auto/wallet_copy/signal_generator.py`
- [ ] `src/btc_auto/wallet_copy/decision.py`
- [ ] `src/btc_auto/wallet_copy/runtime.py`
- [ ] `tests/btc_auto/wallet_copy/test_scorer.py`
- [ ] `tests/btc_auto/wallet_copy/test_monitor.py`
- [ ] `tests/btc_auto/wallet_copy/test_signal_generator.py`
- [ ] `tests/btc_auto/wallet_copy/test_decision.py`
- [ ] `tests/btc_auto/wallet_copy/test_runtime_integration.py`

### Files hien co can sua

- [ ] `src/db/models.py` (them table definitions cho wallet copy-trade)
- [ ] `control_config.yaml` (them block `wallet_copy`)
- [ ] `.env.example` (them `DUNE_API_KEY`)
- [ ] `src/btc_auto/__init__.py` (neu can expose config/runtime glue)
- [ ] `main.py` (wire runtime lifecycle neu chay cung app)

### Tai lieu can cap nhat

- [x] `docs/2026-04-14-wallet-copy-trade-design.md`
- [x] `docs/2026-04-14-wallet-copy-trade-implementation-todo.md`
- [ ] `docs/tp-position-operator-guide.md` (bo sung phan copy-trade operations)

## Phase 0 - Alignment va implementation contract

- [ ] Chot ten class + interface cuoi cung theo design:
- [ ] - `DuneWalletScanner`
- [ ] - `WalletPerformanceScorer`
- [ ] - `WalletActivityMonitor`
- [ ] - `CopySignalGenerator`
- [ ] - `CopyTradeDecisionEngine`
- [ ] - `WalletCopyRuntime`
- [ ] Chot naming convention id/key:
- [ ] - `WalletTrade.id = {wallet}#{trade_id}`
- [ ] - `CopyPosition.id = {our_order_id}`
- [ ] - `WalletProfile.sk = #PROFILE`
- [ ] Chot source-of-truth policy:
- [ ] - Dune cho bootstrap/scoring
- [ ] - CLOB chi cho realtime supplement
- [ ] Chot fail policy:
- [ ] - scanner loi: retry, khong crash runtime
- [ ] - decision/execution loi: log + skip signal
- [ ] - unresolved queue bat buoc reconcile moi tick

Exit criteria Phase 0:

- [ ] Team thong nhat API contract, naming, va non-goals de tranh scope creep.

## Phase 1A - Data models + repository

### 1A.1 Models

- [ ] Tao dataclass `WalletProfile` dung fields theo design.
- [ ] Tao dataclass `WalletTrade` dung fields theo design.
- [ ] Tao dataclass `CopyPosition` dung fields theo design.
- [ ] Tao dataclass `NewPositionEvent` dung fields theo design.
- [ ] Tao config models:
- [ ] - `WalletCopyConfig`
- [ ] - `WalletCopyScannerConfig`
- [ ] - `WalletCopyMonitorConfig`
- [ ] - `WalletCopySignalConfig`
- [ ] - `WalletCopySizingConfig`
- [ ] - `WalletCopyExitConfig`
- [ ] Tao `BtcaLikeConfig` de bridge voi BTCExecutor.

### 1A.2 DynamoDB table definitions

- [ ] Them `wallet_profiles` vao `TABLE_DEFINITIONS`.
- [ ] Them `wallet_trades` vao `TABLE_DEFINITIONS`.
- [ ] Them `copy_positions` vao `TABLE_DEFINITIONS`.
- [ ] Khai bao GSI dung yeu cau query:
- [ ] - `score-index`
- [ ] - `market-index`
- [ ] - `wallet-index`
- [ ] - `status-index`
- [ ] Verify key types la string-compatible cho GSI partition keys.

### 1A.3 Repository CRUD

- [ ] Implement `upsert_wallet_profile(profile)`.
- [ ] Implement `get_wallet_profile(address)`.
- [ ] Implement `list_all_wallet_profiles()`.
- [ ] Implement `get_tracked_wallets()`.
- [ ] Implement `count_wallet_profiles()`.
- [ ] Implement `upsert_wallet_trade(trade)`.
- [ ] Implement `bulk_insert_wallet_trades(trades)`.
- [ ] Implement `close_wallet_trade(wallet_address, market_id, closed_at)`.
- [ ] Implement `record_copy_position_open(event, position)`.
- [ ] Implement `close_copy_position(order_id, pnl_usdc)`.
- [ ] Implement unresolved queue helpers:
- [ ] - `add_to_unresolved_queue()`
- [ ] - `get_unresolved_positions()`
- [ ] - `remove_from_unresolved_queue()`

Exit criteria Phase 1A:

- [ ] Co the upsert/query day du 3 bang voi tests pass va khong loi schema.

## Phase 1B - Dune scanner (bootstrap + daily rescan)

- [ ] Tao Dune client wrapper (execute query + poll execution status).
- [ ] Implement `bootstrap()`:
- [ ] - skip neu da co wallet_profiles
- [ ] - fetch top wallets query
- [ ] - map row -> WalletProfile
- [ ] - upsert profile
- [ ] - fetch chi tiet trade history tung wallet
- [ ] - bulk insert wallet_trades
- [ ] Implement `daily_rescan(limit=500)`:
- [ ] - refresh metrics
- [ ] - upsert profile
- [ ] - tra ve danh sach addresses updated
- [ ] Handle retry/backoff khi Dune API timeout/rate-limit.
- [ ] Log metrics scanner:
- [ ] - total rows
- [ ] - success/fail count
- [ ] - scan latency

Exit criteria Phase 1B:

- [ ] Bootstrap chay 1 lan thanh cong tren env test, co du lieu 500 wallets.

## Phase 1C - Scorer + disqualification

- [ ] Implement `score_wallet(profile)` theo weighted formula.
- [ ] Implement `_consistency_score(profile)`.
- [ ] Implement `check_disqualified(profile)` voi 5 hard rules.
- [ ] Implement helper rank/select tracked wallets:
- [ ] - score >= min_score_to_track
- [ ] - gioi han top N tracked
- [ ] - force untrack neu disqualified
- [ ] Ghi `score`, `is_tracked`, `is_disqualified`, `disqualify_reason` ve DB.

### Unit tests scorer

- [ ] score wallet happy path (win_rate/roi/sharpe cao).
- [ ] cap behavior cho roi/sharpe/diversity.
- [ ] disqualify khi `total_trades < 20`.
- [ ] disqualify khi `inactive_30d`.
- [ ] disqualify khi `market_diversity < 3`.
- [ ] disqualify khi `win_rate < 0.55`.
- [ ] disqualify khi `roi_90d < 0`.

Exit criteria Phase 1C:

- [ ] Top tracked wallets duoc chon on dinh va deterministic theo input.

## Phase 2A - Activity monitor + trade ingester

- [ ] Implement monitor loop poll 30s.
- [ ] Load tracked wallets moi vong (khong cache list co dinh).
- [ ] Implement `_fetch_open_positions(address)` qua PositionsAPIProvider.
- [ ] Implement diff detection voi `_last_known` in-memory.
- [ ] Emit `NewPositionEvent` khi phat hien market moi.
- [ ] Ignore entries nho hon `min_source_position_usdc`.
- [ ] Detect exit khi market bien mat khoi snapshot hien tai.
- [ ] Ingest WalletTrade OPEN ngay luc detect entry.
- [ ] Close WalletTrade khi detect exit.
- [ ] Handle restart behavior:
- [ ] - vong dau sau restart sync snapshot
- [ ] - khong phat false-positive event

### Unit/integration tests monitor

- [ ] entry moi -> emit event + insert OPEN trade.
- [ ] exit -> close trade.
- [ ] position nho hon threshold -> khong emit.
- [ ] API fail 1 wallet -> khong crash toan monitor loop.
- [ ] restart snapshot sync -> khong duplicate event.

Exit criteria Phase 2A:

- [ ] Event flow monitor on dinh trong test scenario 10 wallets polling.

## Phase 2B - Signal generator validation pipeline

- [ ] Implement `next_signal()` non-blocking (`get_nowait`).
- [ ] Implement validation checks:
- [ ] - market still active
- [ ] - time to resolution >= min hours
- [ ] - liquidity >= min_liquidity_usdc
- [ ] - not already in OPEN copy position
- [ ] - no duplicate in dedup window
- [ ] - price drift <= max_price_drift_pct
- [ ] Log reject reason theo ten rule.
- [ ] Return `None` neu queue rong hoac bi reject.

### Unit tests signal generator

- [ ] queue empty -> None.
- [ ] market not found -> None.
- [ ] fail tung rule -> reject + log reason.
- [ ] pass full pipeline -> return event.

Exit criteria Phase 2B:

- [ ] Validation pipeline reject dung ly do, pass dung signal.

## Phase 3A - Decision engine + sizing bridge

- [ ] Implement `compute_copy_stake()`.
- [ ] Clamp ratio trong range [base, max].
- [ ] Cap stake theo bankroll + `max_single_bet_usdc`.
- [ ] Floor stake theo `min_bet_usdc`.
- [ ] Implement mapper `NewPositionEvent -> synthetic market/signal` cho BTCExecutor.
- [ ] Implement `decide_and_execute()`:
- [ ] - goi `place_order`
- [ ] - log skip info neu `None`
- [ ] - tra ve position neu thanh cong

### Unit tests decision

- [ ] sizing score=70 dung base ratio.
- [ ] sizing score=100 dung max ratio.
- [ ] sizing bi cap boi bankroll.
- [ ] sizing bi cap boi max single bet.
- [ ] place_order skip -> return None + co skip_info.

Exit criteria Phase 3A:

- [ ] Decision layer tao stake dung cong thuc va execute bridge chay duoc.

## Phase 3B - Runtime integration va lifecycle

- [ ] Implement `WalletCopyRuntime.__init__()` wiring day du components.
- [ ] Implement `run()` main loop:
- [ ] - bootstrap neu DB rong
- [ ] - score va mark tracked
- [ ] - start background tasks (daily rescan, monitor, tp)
- [ ] - vong lap process tick
- [ ] Implement `_process_entry_once()` logic:
- [ ] - check session RUNNING
- [ ] - neu co active position -> xu ly exit
- [ ] - lay signal + decide + execute
- [ ] - set active_position + record copy position open
- [ ] Implement `_daily_rescan_loop()`.
- [ ] Implement `_rescore_and_update_tracked()`.

Exit criteria Phase 3B:

- [ ] Runtime boot thanh cong va co the xu ly cycle entry->position open.

## Phase 4 - Exit strategy (3 nhanh)

### 4.1 Resolve-time settlement

- [ ] Implement `_handle_active_position_exit()`.
- [ ] Neu chua den `closes_at` -> return.
- [ ] Neu den `closes_at` va co pnl -> settle + close + clear active.
- [ ] Neu `pnl is None` va qua grace -> defer unresolved + clear active.

### 4.2 Unresolved reconciliation

- [ ] Implement `_reconcile_unresolved_positions()` moi tick.
- [ ] Retry unresolved den khi co pnl.
- [ ] Settle thanh cong -> close position + remove queue.

### 4.3 Optional early TP close

- [ ] Wire `PositionTakeProfitService` cho copy runtime.
- [ ] Dam bao close path su dung chung MarketCloseExecutor.
- [ ] Dam bao settle callback cap nhat session + repository dung 1 lan.

### Tests exit

- [ ] resolve on-time co pnl.
- [ ] unresolved defer sau grace.
- [ ] unresolved eventually settled.
- [ ] early TP close path khong double-settle.

Exit criteria Phase 4:

- [ ] Khong co active position bi ket vo thoi han; unresolved queue duoc drain dung.

## Phase 5 - Config, env, wiring app

- [ ] Them block `wallet_copy` vao `control_config.yaml` voi default an toan.
- [ ] Them `.env.example` key `DUNE_API_KEY`.
- [ ] Parse config wallet_copy vao runtime config model.
- [ ] Wire run mode:
- [ ] - `enabled=false` mac dinh
- [ ] - cho phep `dry_run=true` paper mode
- [ ] - isolate `dynamodb_table_prefix=copy-trade`
- [ ] Validate config range:
- [ ] - `poll_interval_sec >= 5`
- [ ] - `track_top_n` hop ly
- [ ] - `max_copy_ratio >= base_copy_ratio`

Exit criteria Phase 5:

- [ ] Runtime co the bat/tat qua config ma khong anh huong BTCA runtime chinh.

## Phase 6 - Logging, metrics, ops visibility

- [ ] Standardize log events:
- [ ] - bootstrap start/success/fail
- [ ] - daily rescan start/success/fail
- [ ] - tracked wallets changed
- [ ] - signal rejected reason
- [ ] - order opened/skipped/closed
- [ ] - unresolved deferred/reconciled
- [ ] Add counters/gauges:
- [ ] - `wallet_copy_tracked_count`
- [ ] - `wallet_copy_signal_reject_total{reason}`
- [ ] - `wallet_copy_open_positions`
- [ ] - `wallet_copy_unresolved_count`
- [ ] - `wallet_copy_daily_pnl_usdc`
- [ ] (Optional) GUI panel/telemetry hook cho tracked wallets + copy positions.
- [ ] (Optional) Telegram alerts cho open/close/degraded scanner.

Exit criteria Phase 6:

- [ ] Operator co the theo doi suc khoe runtime va ly do bo qua signal.

## Phase 7 - Test matrix va quality gate

### Unit test gate

- [ ] `pytest tests/btc_auto/wallet_copy/test_scorer.py -q`
- [ ] `pytest tests/btc_auto/wallet_copy/test_monitor.py -q`
- [ ] `pytest tests/btc_auto/wallet_copy/test_signal_generator.py -q`
- [ ] `pytest tests/btc_auto/wallet_copy/test_decision.py -q`

### Integration test gate

- [ ] `pytest tests/btc_auto/wallet_copy/test_runtime_integration.py -q`
- [ ] Bootstrap + monitor + signal + decision happy path pass.
- [ ] Dune timeout/rate-limit retry pass.
- [ ] CLOB API intermittent errors khong lam runtime crash.
- [ ] Unresolved queue reconciliation eventual success pass.

### Static quality gate

- [ ] `mypy src/btc_auto/wallet_copy`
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
