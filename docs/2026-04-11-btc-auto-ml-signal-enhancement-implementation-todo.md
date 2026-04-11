# BTC Auto ML Signal Enhancement Implementation To-Do

Nguon yeu cau: docs/2026-04-11-btc-auto-ml-signal-enhancement-design.md  
Ngay tao: 2026-04-11  
Muc tieu: bo sung lop ML gate vao BTCSignalEngine de nang win rate theo co che AND gate (indicator score + ML P(WIN)), co training offline, online update theo live trades, va GUI quan ly/tracking day du.

## Definition of Done tong

- [x] ML layer co the bat/tat doc lap qua config va GUI, mac dinh an toan (disabled).
- [x] Luong signal live da co AND gate: indicator threshold pass va ML probability threshold pass.
- [x] Co pipeline backtester tu OHLCV Binance 1m tao dataset co labels WIN/LOSS dung logic 5-candle window.
- [x] Co 3 model wrappers hoat dong: XGBoost, LSTM (PyTorch CPU), Bayesian (Beta-Binomial bucket).
- [x] Co ensemble weighted average co config weights, validate tong weights = 1.0.
- [x] Co offline trainer train/save/load model files vao models/btc_ml.
- [x] Co online update flow: trigger theo batch live trades, fail-soft neu update loi.
- [x] GUI BTC AUTO co section ML CONFIG + hien thi ML SIGNAL runtime + progress backtest/train.
- [x] EventBus da phat cac event ML theo design de panel update trang thai.
- [x] Unit test + integration test + GUI test cho ML feature dat theo checklist.

## Scope file du kien thay doi

### Files moi (tao)

- [x] src/btc_auto/ml/__init__.py
- [x] src/btc_auto/ml/backtester.py
- [x] src/btc_auto/ml/feature_builder.py
- [x] src/btc_auto/ml/ensemble.py
- [x] src/btc_auto/ml/trainer.py
- [x] src/btc_auto/ml/ml_signal_engine.py
- [x] src/btc_auto/ml/models/__init__.py
- [x] src/btc_auto/ml/models/xgboost_model.py
- [x] src/btc_auto/ml/models/lstm_model.py
- [x] src/btc_auto/ml/models/bayesian_model.py
- [x] tests/btc_auto/ml/test_feature_builder.py
- [x] tests/btc_auto/ml/test_backtester.py
- [x] tests/btc_auto/ml/test_ensemble.py
- [x] tests/btc_auto/ml/test_bayesian_model.py
- [x] tests/btc_auto/ml/test_ml_signal_engine.py

### Files can sua

- [x] src/btc_auto/__init__.py (them ML config dataclasses)
- [x] src/btc_auto/signal_engine.py (inject MLSignalEngine + AND gate)
- [x] src/gui/panels/btc_auto.py (ML CONFIG + runtime display + actions)
- [x] control_config.yaml (them btc_auto.ml section)
- [x] pyproject.toml (xgboost, torch, pandas, pyarrow)
- [x] .gitignore (bo sung models/btc_ml/ neu chua co)

### Artifacts/runtime du kien sinh ra

- [ ] models/btc_ml/backtester_data.parquet
- [ ] models/btc_ml/xgboost.pkl
- [ ] models/btc_ml/lstm_state.pt
- [ ] models/btc_ml/bayesian_buckets.pkl

## Phase 0 - Alignment va implementation contract

- [x] Doc va khoa scope theo docs/2026-04-11-btc-auto-ml-signal-enhancement-design.md.
- [x] Xac nhan feature count thuc te la 32 (khop decision log D10), cap nhat comments/docstrings tranh lech voi gia tri 39 cu.
- [x] Chot threshold defaults:
- [x] - probability_threshold = 0.60
- [x] - sequence_length = 20
- [x] - online_update_batch_size = 10
- [x] Chot behavior cold start:
- [x] - Neu model chua train/khong load duoc => disable ML gate, khong chan signal.
- [x] - Co log warning ro nguyen nhan.
- [x] Xac nhan khong mo rong scope sang GPU/cloud/external signals.

Exit criteria Phase 0:
- [x] Team thong nhat implementation order, acceptance criteria, va fallback matrix.

## Phase 1 - Config schema va dependency wiring

- [x] Bo sung schema btc_auto.ml trong control_config.yaml dung key naming trong design.
- [x] Them dataclasses/config objects: MLConfig, EnsembleWeights, model_dir settings.
- [x] Add parser/loader defaults de app startup khong fail khi section ml thieu.
- [x] Wire dependency creation trong startup path de BTC panel va signal engine co the nhan optional MLSignalEngine.
- [x] Gate runtime bang flag enabled (khong enabled thi bo qua predict).

Exit criteria Phase 1:
- [x] App khoi dong binh thuong voi ca 2 mode: co/khong co section ml.

## Phase 2 - Feature Builder implementation

- [x] Implement FeatureVector dataclass (values, sequence, timestamp).
- [x] Implement FeatureBuilder.build(candles) voi precondition candles du lookback.
- [x] Implement indicator features:
- [x] - RSI
- [x] - EMA delta
- [x] - MACD histogram
- [x] - BB position
- [x] - Volume ratio
- [x] Implement lag features t-1, t-3, t-5 cho 5 indicator tren.
- [x] Implement momentum features: return_1m, return_5m, return_15m.
- [x] Implement cyclical time encoding: hour_sin/cos, dow_sin/cos.
- [x] Implement volatility features: ATR_5, BB_width.
- [x] Implement candle shape features: body_ratio, upper_wick, lower_wick.
- [x] Dam bao output values shape (32,) va sequence shape (20, 32).
- [x] Add input sanitation cho divide-by-zero (1e-9) va NaN handling.

Exit criteria Phase 2:
- [x] FeatureBuilder tra output dung shape, khong NaN/Inf trong test fixtures.

## Phase 3 - Backtester va dataset labeling

- [x] Implement BTCBacktester.fetch_ohlcv voi CCXT Binance 1m, months_history config.
- [x] Implement sliding-window flow:
- [x] - build features tai t
- [x] - run indicator signal tai t
- [x] - bo qua NEUTRAL
- [x] - tao label theo future close[t+5] va signal direction
- [x] Implement metadata columns: signal_direction, timestamp, score.
- [x] Tinh va tra BacktestResult summary metrics (win_rate, n_samples, n_up, n_down, date_range).
- [x] Save dataset parquet vao models/btc_ml/backtester_data.parquet.
- [x] Add progress callback 0.0..1.0 de GUI co progress bar.
- [x] Implement retry logic cho fetch fail (3 lan) va error message ro rang.

Exit criteria Phase 3:
- [x] Backtester tao parquet hop le va summary metrics co y nghia tren data mau.

## Phase 4 - Model wrappers

### XGBoost wrapper

- [x] Implement XGBoostMLModel.predict_proba(features) tra float [0,1].
- [x] Implement train/init model voi hyperparameters trong design.
- [x] Implement update warm-start tren rolling window (xgb_model existing booster).
- [x] Implement save/load xgboost.pkl.

### LSTM wrapper (PyTorch CPU)

- [x] Implement LSTM network theo spec: input 20x32, hidden 64, 2 layers, dropout 0.2.
- [x] Implement predict_proba(sequence) tra float [0,1].
- [x] Implement update mini-batch gradient steps (Adam, lr=1e-4).
- [x] Add guard NaN gradients/output va fallback reload pre-trained state neu can.
- [x] Implement save/load lstm_state.pt.

### Bayesian wrapper

- [x] Implement bucketization schema 162 buckets theo RSI/EMA/MACD/BB/Volume states.
- [x] Implement prior alpha=1, beta=1 va predict mean alpha/(alpha+beta).
- [x] Implement per-trade update won/loss.
- [x] Implement overflow normalization giu ratio khi alpha+beta qua nguong.
- [x] Implement save/load bayesian_buckets.pkl.

Exit criteria Phase 4:
- [x] Ca 3 wrappers predict/save/load duoc, khong raise loi tren happy path va edge path.

## Phase 5 - Ensemble va MLSignalEngine

- [x] Implement MLSignalResult dataclass (probability, per-model probs, passes_gate, is_cold_start).
- [x] Implement WeightedEnsemble voi validation tong weights = 1.0.
- [x] Implement MLSignalEngine.load_models(): load dong bo 3 models, handle missing/corrupt fail-soft.
- [x] Implement MLSignalEngine.predict(feature_vector):
- [x] - call xgb/lstm/bayesian predict
- [x] - aggregate weighted probability
- [x] - apply threshold gate
- [x] Implement live trade buffer va on_trade_result(feature_vector, signal_direction, won).
- [x] Implement _trigger_online_update theo batch size config.
- [x] Tach online update khoi main signal path (background/task) de tranh block trading loop.
- [x] Emit logs ro rang cho cac state: cold_start, update_started, update_success, update_failed.

Exit criteria Phase 5:
- [x] Co full ML flow predict + buffered update chay on dinh trong integration test.

## Phase 6 - Trainer offline

- [x] Implement BTCMLTrainer.train_from_backtest:
- [x] - split 80/20 train/validation
- [x] - train XGBoost
- [x] - train LSTM
- [x] - initialize Bayesian buckets
- [x] - evaluate per-model va ensemble
- [x] - save models vao model_dir
- [x] Implement TrainingMetrics dataclass/report object de GUI hien ket qua.
- [x] Implement progress callback theo stage (backtest/train/eval/save).
- [x] Ensure training path fail-soft + error surface ro cho operator.

Exit criteria Phase 6:
- [x] Run training end-to-end tu backtester data va sinh du bo model artifacts.

## Phase 7 - Integrate voi BTCSignalEngine (AND gate)

- [x] Sua signal pipeline hien co de them ML gate sau indicator score.
- [x] Logic vao lenh chi pass khi:
- [x] - indicator score >= configured threshold
- [x] - ML probability >= configured probability_threshold
- [x] Dam bao neu ML disabled/cold start/load fail thi van theo indicator-only mode.
- [x] Bo sung ly do skip chi tiet vao logs/UI (indicator fail, ml fail, ratio fail, etc.).
- [x] Khong thay doi behavior non-ML path da co.

Exit criteria Phase 7:
- [ ] End-to-end dry run xac nhan AND gate dung khi ML enabled va fallback dung khi ML unavailable.

## Phase 8 - GUI BTC AUTO panel additions

- [x] Them section ML SIGNAL FILTER:
- [x] - checkbox enabled
- [x] - probability threshold input
- [x] - ensemble weight inputs (xgb/lstm/bayes)
- [x] - model status indicator (trained/cold start/error)
- [x] Them action buttons:
- [x] - Run Backtester
- [x] - Train Models
- [x] Them progress UI:
- [x] - backtest progress bar
- [x] - training stage/progress text
- [x] Them runtime output section ML SIGNAL:
- [x] - P(WIN) final
- [x] - XGB/LSTM/Bayes probabilities
- [x] - pass/fail badge
- [x] - live trade count for online update
- [x] Disable/enable controls dung state khi dang backtest/train.

Exit criteria Phase 8:
- [x] Operator co the trigger backtest/train tu GUI va xem live ML probabilities khi chay session.

## Phase 9 - EventBus va observability

- [x] Emit BTC_ML_BACKTEST_PROGRESS (progress 0..1).
- [x] Emit BTC_ML_TRAIN_COMPLETE (metrics payload).
- [x] Emit BTC_ML_PREDICT (probabilities + passes_gate).
- [x] Emit BTC_ML_UPDATED (trade_count + model identifier).
- [x] Add structured logging cho:
- [x] - model load status
- [x] - predict latency/model latency
- [x] - online update trigger + ket qua
- [x] - fallback path decisions

Exit criteria Phase 9:
- [x] UI va logs nhan du event de theo doi troubleshooting real-time.

## Phase 10 - Error handling hardening

- [x] Model files missing/corrupt -> disable ML gate session-level + log warning.
- [x] XGBoost update fail -> keep old model + continue.
- [x] LSTM update NaN -> rollback to last good state + continue.
- [x] Bayesian bucket overflow -> normalize params.
- [x] Backtester CCXT fetch fail -> retry x3, abort with explicit error.
- [x] PyTorch unavailable -> auto disable LSTM, run XGBoost+Bayesian if available.
- [x] Ensure khong crash GUI/trading loop khi bat ky model nao loi.

Exit criteria Phase 10:
- [ ] Fault-injection tests cho cac failure modes pass fail-soft requirements.

## Phase 11 - Testing strategy implementation

### Unit tests

- [x] tests/btc_auto/ml/test_feature_builder.py
- [x] - test_feature_shapes_values_and_sequence
- [x] - test_lag_feature_alignment
- [x] - test_time_encoding_range
- [x] tests/btc_auto/ml/test_backtester.py
- [x] - test_label_logic_up_down
- [x] - test_neutral_signals_filtered
- [x] - test_output_schema_and_summary
- [x] tests/btc_auto/ml/test_ensemble.py
- [x] - test_weights_validation
- [x] - test_probability_aggregation
- [x] - test_threshold_gate
- [x] tests/btc_auto/ml/test_bayesian_model.py
- [x] - test_prior_is_half
- [x] - test_update_win_loss_shifts_prob
- [x] - test_bucket_determinism
- [x] tests/btc_auto/ml/test_ml_signal_engine.py
- [x] - test_predict_full_flow
- [x] - test_cold_start_behavior
- [x] - test_online_update_trigger_by_batch

### Integration tests

- [x] Integration: backtester -> trainer -> load_models -> live predict.
- [x] Integration: on_trade_result x N trades -> online update called.
- [x] Integration: one model failure khong lam fail toan predict path.

### GUI tests

- [x] tests/gui related btc_auto panel:
- [x] - test_ml_controls_render
- [x] - test_backtest_button_emits_progress
- [x] - test_train_button_emits_complete
- [x] - test_ml_runtime_display_updates_from_predict_event

Exit criteria Phase 11:
- [x] Tat ca test lien quan ML pass xanh trong CI/local.

## Phase 12 - Manual UAT checklist

- [ ] Bat ML gate, dat threshold 0.60, xac nhan signal co pass/fail theo P(WIN).
- [ ] Tat ML gate, xac nhan behavior quay ve indicator-only.
- [ ] Run Backtester tu GUI, progress cap nhat den 100%.
- [ ] Train Models tu GUI, model status chuyen sang Trained.
- [ ] Quan sat runtime: P(WIN) + 3 thanh phan model cap nhat moi cycle.
- [ ] Sau moi 10 live trades, online update trigger va log/indicator cap nhat.
- [ ] Gia lap model file loi, app khong crash va fallback dung.
- [ ] Gia lap LSTM unavailable (khong torch), flow van chay voi model con lai.
- [ ] Restart app sau khi da train, models duoc load lai dung.

## Khong duoc lam (non-goals)

- [x] Khong bo sung external data feeds (news, funding, on-chain).
- [x] Khong su dung GPU/cloud training.
- [x] Khong thay doi trading strategy core thanh ML-only.
- [x] Khong introduce model serving API rieng.
- [x] Khong implement A/B model rollout trong phase nay.

## Milestones de giao viec

### M1 - Config + ML skeleton

- [x] Hoan tat Phase 1 + Phase 2
- [x] Demo: app boot, FeatureBuilder output dung shape.

### M2 - Backtester + models + trainer

- [x] Hoan tat Phase 3 + Phase 4 + Phase 6
- [x] Demo: train duoc bo model artifacts trong models/btc_ml.

### M3 - Signal integration + GUI

- [ ] Hoan tat Phase 5 + Phase 7 + Phase 8 + Phase 9
- [ ] Demo: live panel hien P(WIN), gate pass/fail va events day du.

### M4 - Hardening + test + UAT

- [ ] Hoan tat Phase 10 + Phase 11 + Phase 12
- [ ] Demo: fail-soft matrix pass, test suite xanh, manual UAT dat.

## Tieu chi nghiem thu cuoi

- [ ] Hoan tat checklist M1 -> M4.
- [ ] Khong regression luong BTC auto trader hien tai.
- [x] ML gate hoat dong dung khi enabled va fallback an toan khi disabled/error.
- [x] Co tai lieu to-do nay de cap nhat tien do [ ]/[x] trong suot implementation.
