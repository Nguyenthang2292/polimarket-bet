# BTC Auto Tab Implementation To-Do

Nguon yeu cau: docs/2026-04-11-btc-auto-tab-design.md
Ngay tao: 2026-04-11
Muc tieu: trien khai tab BTC AUTO TRADER cho Polymarket BTC Up/Down 5-minute theo design, co signal engine CCXT, market auto-discovery, quan ly session TP/SL, va persistence DynamoDB.

## Definition of Done tong

- [x] Co tab BTC AUTO TRADER trong GUI, hoat dong on dinh va khong gay regression cac tab hien co.
- [x] Signal engine tinh score 0-100 tu RSI/EMA/MACD/Volume/Bollinger, ho tro profile + custom weights.
- [x] Entry filter duoc ap dung dung thu tu: score threshold -> ratio range -> session running -> no active position.
- [x] Market finder tim duoc BTC 5-minute active market hop le (time + liquidity + outcomes).
- [x] Executor dat lenh qua CLOB client, cho settlement, tinh PnL USDC dung.
- [x] Session manager dung state machine IDLE/RUNNING/STOPPED, auto stop khi TP/SL hit.
- [x] Toan bo session va trade duoc persist vao DynamoDB schema da thiet ke.
- [x] Worker loop 30s chay fail-soft, khong crash app khi API loi tam thoi.
- [x] Unit test + integration test + GUI wiring test dat theo checklist.

## Scope file du kien thay doi

### Files moi (tao)

- [x] src/btc_auto/__init__.py
- [x] src/btc_auto/signal_engine.py
- [x] src/btc_auto/session_manager.py
- [x] src/btc_auto/market_finder.py
- [x] src/btc_auto/executor.py
- [x] src/gui/panels/btc_auto.py
- [x] tests/btc_auto/test_signal_engine.py
- [x] tests/btc_auto/test_session_manager.py
- [x] tests/btc_auto/test_market_finder.py
- [x] tests/btc_auto/test_executor.py
- [x] tests/gui/test_btc_auto_panel.py

### Files can sua

- [x] src/gui/app.py (them panel key + label)
- [x] src/gui/__main__.py (panel registry + dependency wiring)
- [x] src/gui/panels/__init__.py (expose btc_auto panel)
- [x] control_config.yaml (them section btc_auto)
- [x] pyproject.toml (them ccxt neu chua co)

## Phase 0 - Alignment va baseline

- [x] Doc lai docs/2026-04-11-btc-auto-tab-design.md va khoa scope/non-goals.
- [x] Xac nhan naming convention tag UI: prefix `btc_auto_`.
- [x] Xac nhan su dung CLOB client hien co trong src/execution/clob_client.py.
- [x] Xac nhan event/polling pattern theo panel dang dung trong codebase.
- [x] Chot default config theo design:
- [x] - score_threshold = 65
- [x] - ratio_min = 52, ratio_max = 75
- [x] - poll_interval_sec = 30
- [x] - timeframe = 1m, lookback = 50

Exit criteria Phase 0:
- [x] Team thong nhat implementation order va acceptance criteria.

## Phase 1 - Config va wiring skeleton

- [x] Bo sung section `btc_auto:` vao control_config.yaml dung schema trong design.
- [x] Tao dataclass config cho btc_auto neu project dang dung config typed.
- [x] Kiem tra parse config khong vo startup khi thieu key (co default/fallback).
- [x] Tao package src/btc_auto/ voi skeleton class va public interface.
- [x] Tao panel skeleton BTCAutoPanel(BasePanel) voi placeholder build_ui.
- [x] Them panel vao app:
- [x] - PANELS list
- [x] - PANEL_LABELS
- [x] - PANEL_REGISTRY va dependency injection

Exit criteria Phase 1:
- [x] App boot duoc va hien tab BTC AUTO TRADER (du la UI tam).

## Phase 2 - Implement BTCSignalEngine

- [x] Tao SignalResult dataclass:
- [x] - direction (UP/DOWN/NEUTRAL)
- [x] - score (0-100)
- [x] - breakdown dict
- [x] - timestamp
- [x] Implement fetch candles tu CCXT:
- [x] - exchange binance
- [x] - symbol BTC/USDT
- [x] - timeframe 1m
- [x] - lookback 50
- [x] Implement indicator calculators:
- [x] - RSI(14)
- [x] - EMA cross (9/21)
- [x] - MACD (12/26/9)
- [x] - Volume spike (vol > 1.5x MA20)
- [x] - Bollinger Bands (20,2)
- [x] Implement scoring normalization:
- [x] - contribution = direction * confidence * weight
- [x] - raw in [-1, +1]
- [x] - normalized to 0..100
- [x] Implement direction mapping:
- [x] - >= threshold => UP
- [x] - <= (100-threshold) => DOWN (mac dinh <=35)
- [x] - else NEUTRAL
- [x] Implement preset profile weights:
- [x] - momentum
- [x] - trend
- [x] - volatility
- [x] Implement update_weights() hot-reload tu UI.

Exit criteria Phase 2:
- [x] get_signal() tra ket qua hop le tren du lieu mock + du lieu thuc.

## Phase 3 - Implement BTCMarketFinder

- [x] Implement goi Gamma API lay active markets (active=true, closed=false).
- [x] Filter keyword match: BTC/Bitcoin + 5 minute + up/down.
- [x] Parse va validate closes_at:
- [x] - con >= 90 giay moi cho phep vao lenh
- [x] - uu tien market sap close nhat trong cua so hop le
- [x] Validate outcomes (co YES/NO) va liquidity min >= 50.
- [x] Return Market object chuan hoa cho executor.
- [x] Log ly do skip market de debug (keyword fail/time fail/liquidity fail).

Exit criteria Phase 3:
- [x] find_active_market() tim duoc market hop le trong dieu kien API mock va thuc te.

## Phase 4 - Implement BTCSessionManager

- [x] Tao SessionState dataclass theo design.
- [x] Implement state machine:
- [x] - IDLE -> RUNNING (start)
- [x] - RUNNING -> STOPPED (TP/SL/MANUAL)
- [x] - STOPPED -> RUNNING (start lai)
- [x] Implement start_session(capital, tp_pct, sl_pct).
- [x] Implement stop_session(reason).
- [x] Implement on_trade_result(pnl_usdc):
- [x] - update capital_current
- [x] - update win/loss counters
- [x] - check TP/SL va tra stop reason neu hit
- [x] Implement _check_tp_sl() dung cong thuc %.
- [x] Implement _persist() to DynamoDB:
- [x] - session snapshot
- [x] - config snapshot
- [x] Implement recover/resume state khi app restart.

Exit criteria Phase 4:
- [x] Session manager pass unit tests state transition + TP/SL boundary.

## Phase 5 - Implement BTCExecutor

- [x] Tao Position dataclass theo design.
- [x] Implement sizing mode fixed:
- [x] - amount = fixed_amount_usdc
- [x] Implement sizing mode kelly:
- [x] - p tu signal.score
- [x] - b tu entry_price
- [x] - kelly_full + fractional multiplier
- [x] - clamp max_single_bet_usdc
- [x] - neu kelly <= 0 thi fallback fixed + warning log
- [x] Implement place_order():
- [x] - map signal direction -> outcome (UP=>YES, DOWN=>NO)
- [x] - dat lenh qua clob_client
- [x] - tao Position va tra ve status phu hop
- [x] Implement get_position_result():
- [x] - cho market settle
- [x] - lay outcome win/loss
- [x] - tinh pnl_usdc
- [x] Implement cancel_all() khi TP/SL hoac manual stop.
- [x] Persist trade records vao bang btc_auto_trades.

Exit criteria Phase 5:
- [x] place_order/get_position_result/cancel_all hoat dong voi mock CLOB va fail-soft.

## Phase 6 - Orchestration poll loop (core runtime)

- [x] Implement tick flow dung thu tu Data Flow trong design:
- [x] - get signal
- [x] - score gate
- [x] - market find
- [x] - ratio gate
- [x] - session running gate
- [x] - active position gate
- [x] - place order
- [x] - wait settle
- [x] - on_trade_result
- [x] - TP/SL gate + cancel_all + stop_session
- [x] Dam bao 1 lenh tai 1 thoi diem (hard guard).
- [x] Implement background worker thread:
- [x] - start/stop idempotent
- [x] - stop_event wait timeout = poll interval
- [x] - khong block UI thread
- [x] Error handling fail-soft tung cycle:
- [x] - CCXT fail => skip cycle
- [x] - market fail => skip cycle
- [x] - order fail => skip cycle
- [x] Log structured cho moi decision branch (SKIP/ENTRY/RESULT/STOP).

Exit criteria Phase 6:
- [ ] Loop chay on dinh >= 30 phut test local khong memory leak/khong deadlock.

## Phase 7 - Build BTCAutoPanel UI

- [x] Build section SESSION CONFIG:
- [x] - capital
- [x] - TP%
- [x] - SL%
- [x] - sizing mode (fixed/kelly)
- [x] - fixed amount / kelly fraction inputs
- [x] Build section SIGNAL CONFIG:
- [x] - profile dropdown
- [x] - score threshold
- [x] - ratio min/max
- [x] - indicator weights sliders
- [x] Build section SESSION STATUS:
- [x] - pnl usdc + pnl pct
- [x] - trades won/lost
- [x] - TP target value + SL floor value
- [x] - progress bar to TP
- [x] Build section CURRENT SIGNAL:
- [x] - direction badge
- [x] - score
- [x] - indicator breakdown
- [x] - current poly selected-side ratio (`UP -> YES`, `DOWN -> NO`) + entry valid/invalid
- [x] Build section ACTIVE POSITION:
- [x] - market id
- [x] - side
- [x] - amount
- [x] - entry price
- [x] - expires
- [x] - status
- [x] Build START/STOP controls:
- [x] - START validate config -> start session + start worker
- [x] - STOP manual -> cancel_all + stop session + stop worker
- [x] Build LOG viewer cho cac su kien runtime.
- [x] Disable/enable controls dung theo running state.

Exit criteria Phase 7:
- [ ] UI thao tac duoc end-to-end trong local app, khong freeze.

## Phase 8 - Persistence va recovery

- [x] Tao helper save/load state cho session va active position.
- [x] Khi app restart:
- [x] - neu session RUNNING truoc do -> recover state an toan
- [x] - neu active position dang pending -> reconcile status
- [ ] Implement idempotent recovery de tranh double order.
- [x] Bo sung config_snapshot vao session item.
- [x] Bo sung audit fields (timestamps, reason codes).

Exit criteria Phase 8:
- [ ] Kill app giua session va restart, state duoc recover dung logic.

## Phase 9 - Test implementation

### Unit tests

- [x] tests/btc_auto/test_signal_engine.py
- [x] - test_score_normalization_range_0_100
- [x] - test_direction_mapping_up_down_neutral
- [x] - test_preset_profile_weights_applied
- [x] - test_update_weights_hot_reload
- [x] tests/btc_auto/test_market_finder.py
- [x] - test_filter_keyword_btc_5min
- [x] - test_reject_market_when_closes_under_90s
- [x] - test_reject_illiquid_market
- [x] - test_pick_earliest_valid_market
- [x] tests/btc_auto/test_session_manager.py
- [x] - test_state_transitions
- [x] - test_tp_trigger
- [x] - test_sl_trigger
- [x] - test_on_trade_result_updates_capital_and_counters
- [x] tests/btc_auto/test_executor.py
- [x] - test_fixed_sizing
- [x] - test_kelly_sizing_positive
- [x] - test_kelly_negative_fallback_fixed
- [x] - test_direction_to_outcome_mapping

### Integration + GUI tests

- [x] tests/gui/test_btc_auto_panel.py
- [x] - test_panel_build_smoke
- [x] - test_start_stop_button_state
- [x] - test_profile_change_updates_weights
- [x] - test_worker_start_stop_idempotent
- [x] - test_log_updates_on_skip_entry_result
- [x] Wiring tests:
- [x] - app co panel btc_auto trong PANELS
- [x] - PANEL_LABELS map dung
- [x] - PANEL_REGISTRY inject du dependencies

Exit criteria Phase 9:
- [x] Test suite lien quan pass xanh.

## Phase 10 - Manual UAT checklist

- [ ] Open app thay tab BTC AUTO TRADER va switch tab khong loi.
- [ ] Start session voi fixed mode, worker chay va co poll log moi 30s.
- [ ] Signal NEUTRAL thi skip dung.
- [ ] Signal valid + ratio valid thi dat lenh.
- [ ] Dang co active position thi khong vao lenh moi.
- [ ] Ket qua trade settle va cap nhat PnL/win-loss.
- [ ] TP hit thi stop session + cancel all.
- [ ] SL hit thi stop session + cancel all.
- [ ] Stop manual thi worker dung ngay va khong tao lenh moi.
- [ ] Gia lap CCXT API fail, app khong crash va cycle sau tiep tuc.
- [ ] Gia lap Gamma API fail, app khong crash va cycle sau tiep tuc.
- [ ] Restart app giua session va xac nhan recovery behavior.

## Khong duoc lam (non-goals)

- [x] Khong trade Binance futures/spot truc tiep.
- [x] Khong ho tro multi-session song song.
- [x] Khong dua LLM enrichment vao signal BTC auto.
- [x] Khong auto-restart session sau TP/SL hit.
- [x] Khong mo rong sang altcoin trong release nay.

## Milestones de giao viec

### M1 - Skeleton + config + panel wiring

- [x] Hoan tat Phase 1
- [x] Demo: tab moi hien trong app

### M2 - Core engine stack

- [x] Hoan tat Phase 2 + Phase 3 + Phase 4 + Phase 5
- [x] Demo: run dry mode voi mock APIs

### M3 - Runtime loop + GUI interactions

- [x] Hoan tat Phase 6 + Phase 7
- [ ] Demo: end-to-end local run voi logs day du

### M4 - Persistence + tests + UAT

- [ ] Hoan tat Phase 8 + Phase 9 + Phase 10
- [ ] Demo: test pass + restart recovery + TP/SL auto stop

## Tieu chi nghiem thu cuoi

- [ ] Hoan tat toan bo checklist M1 -> M4.
- [x] Khong co regression panel khac trong GUI.
- [x] Runtime fail-soft o cac diem API critical.
- [x] Co tai lieu To-Do nay de theo doi va cap nhat tien do theo [ ]/[x].
