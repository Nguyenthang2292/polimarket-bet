# 2026-04-07 - Option A TP Position TODO

Trang thai: In Progress (da implement mot phan)
Nguon: docs/design/option-a-tab-tp-position-live-polymarket.md
Muc tieu: Trien khai tab TP position-level cho Live Polymarket theo Option A.

## 0) Checklist chuan bi

- [ ] Xac nhan requirement voi stakeholder: trigger theo CURRENT / COST, khong dung account-level PnL.
- [ ] Xac nhan pham vi: chi Live mode, Paper mode thi disable.
- [ ] Xac nhan quyet dinh order type: FOK-only, khong fallback FAK.
- [ ] Xac nhan default config: target 10%, slippage 2%, interval 5s, retry 3 lan.
- [ ] Chot naming chinh thuc cho tab moi: TP.
- [ ] Chot event name schema cho TP service.

## 1) Tao skeleton file moi

- [x] Tao file src/gui/panels/take_profit_positions.py.
- [x] Tao file src/execution/position_take_profit_service.py.
- [x] Tao file src/execution/wallet_position_provider.py.
- [x] Tao file src/execution/market_close_executor.py.
- [x] Them placeholder class + docstring cho 4 file tren.
- [x] Them import wiring toi uu de khong gay circular import.

## 2) Config model va persistence

- [x] Them key tp_pos_enabled vao config store (default false).
- [x] Them key tp_pos_target_pct vao config store (default 10.0).
- [x] Them key tp_pos_slippage_pct vao config store (default 2.0).
- [x] Them key tp_pos_scan_interval_sec vao config store (default 5).
- [x] Them key tp_pos_retry_max vao config store (default 3).
- [x] Them key tp_pos_retry_backoff_sec vao config store (default 1.0).
- [x] Them validate min/max cho target/slippage/interval/retry.
- [x] Dam bao backward compatibility khi config file cu khong co key moi.
- [x] Cap nhat src/gui/models/control_proxy.py de expose get/set cho toan bo key TP.
- [x] Test save/reload control_config.yaml de xac nhan persist qua restart.

## 3) UI tab TP

- [x] Dang ky panel TP trong src/gui/app.py (ben canh CTRL, SIG, PIPE, PAPER).
- [x] Wiring panel TP trong src/gui/__main__.py.
- [x] Tao layout co nhom controls: enable, target, slippage, interval, retry.
- [x] Them nut Start engine.
- [x] Them nut Stop engine.
- [x] Them nut Apply config.
- [x] Render bang positions voi cac cot:
- [x] Market.
- [x] Outcome.
- [x] Qty.
- [x] Avg Entry.
- [x] Cost (USDC).
- [x] Current (USDC).
- [x] Quote Age (s).
- [x] PnL (USDC).
- [x] PnL %.
- [x] Threshold.
- [x] Will Trigger.
- [x] Last Action.
- [x] Last Error.
- [x] Updated At.
- [x] Them khu log rieng cho TP tab.
- [x] Them mau hien thi STALE cho Will Trigger khi quote age > 10s.
- [x] Disable controls phu hop khi engine dang running.
- [x] Hien thong bao ro rang khi paper_mode = true.

## 4) WalletPositionProvider (position-level data)

- [x] Implement fetch open positions tu wallet/CLOB (khong dua vao Dynamo positions table).
- [x] Gom nhom theo token_id de tinh net_qty.
- [x] Implement rolling notional:
- [x] total_buy_qty.
- [x] total_sell_qty.
- [x] avg_entry_price.
- [x] cost_usdc = net_qty * avg_entry_price.
- [x] Skip position neu total_buy_qty == 0.
- [x] Skip position neu net_qty <= epsilon (dust).
- [x] Bo sung incremental sync bang last_seen_trade_id.
- [x] Luu cache fill history trong memory.
- [x] Batch quote fetch cho danh sach token dang mo.
- [x] Neu quote API timeout thi fallback cache + danh dau stale.

## 5) PositionTakeProfitService loop

- [x] Tao loop background voi interval config (default 5s).
- [x] Kiem tra guard: chi run khi paper_mode = false.
- [x] Kiem tra guard: neu tp_pos_enabled false thi bo qua scan.
- [x] Pull open positions tu WalletPositionProvider moi vong.
- [x] Tinh current_usdc bang best-bid * net_qty.
- [x] Tinh pnl_abs_usdc.
- [x] Tinh pnl_pct = (current_usdc / cost_usdc - 1) * 100.
- [x] Neu cost_usdc <= 0 thi skip + log reason COST_ZERO.
- [x] Neu quote stale (>10s) thi skip + log reason STALE_QUOTE.
- [x] Neu pnl_pct >= target_pct thi trigger close full size.
- [x] Cap nhat state Last Action = CLOSING khi bat dau close.
- [x] Cap nhat state Last Action = CLOSED neu thanh cong.
- [x] Cap nhat state Last Action = FAILED neu qua max retry.
- [x] Publish event TP_POSITIONS_UPDATED moi vong scan.
- [x] Publish event TP_ENGINE_STATUS khi start/stop.

## 6) MarketCloseExecutor

- [x] Implement close 100% qty theo huong nguoc vi the.
- [x] Lay ref_price tu orderbook.
- [x] Tinh slippage cap tu slippage_pct.
- [x] Submit market-like order voi order_type=FOK.
- [x] Khong fallback FAK.
- [x] Implement retry toi da max_retries.
- [x] Implement backoff theo tp_pos_retry_backoff_sec.
- [x] Ghi log day du cho moi lan retry.
- [x] Tra ve ket qua chuan hoa (success, error, retry_count, order_id/fill).

## 7) Race-condition guard voi runtime

- [x] Tao shared state tp_cancelling theo token_id (co lock).
- [x] Set tp_cancelling[token_id] = true truoc khi submit close.
- [x] Clear flag khi close done (success/fail-final).
- [x] Cap nhat live trading runtime de skip dat lenh neu token dang tp_cancelling.
- [x] Them test tranh double-order khi TP va runtime trung thoi diem.

## 8) Event bus contracts

- [x] Them event TP_POSITIONS_UPDATED.
- [x] Them event TP_POSITION_TRIGGERED.
- [x] Them event TP_POSITION_CLOSE_RESULT.
- [x] Them event TP_ENGINE_STATUS.
- [x] Them LOG_LINE scope take_profit_position.
- [x] Cap nhat GUI subscriber de consume toan bo event moi.

## 9) Dry-run behavior

- [x] Dry-run van tinh trigger va cap nhat UI day du.
- [x] Dry-run khong gui order that.
- [x] Dry-run van set/clear tp_cancelling de test race logic.
- [x] Log thong diep ro: DRY RUN - order not sent.

## 10) Migration UI TP cu

- [x] Remove TP section account-level khoi tab CTRL.
- [x] Remove TP section account-level khoi tab SIG.
- [x] Kiem tra khong con duplicate controls TP.
- [x] Kiem tra khong con route/event cu gay dead code.

## 11) Unit tests

- [x] Test rolling notional voi chuoi BUY/SELL xen ke.
- [x] Test avg_entry_price khong doi khi partial sell.
- [x] Test trigger dung khi pnl_pct == target_pct.
- [x] Test trigger khong dat khi pnl_pct < target_pct.
- [x] Test stale quote -> Will Trigger = STALE.
- [x] Test dust position -> skip.
- [x] Test cost_usdc <= 0 -> skip.
- [x] Test FOK retry: fail-fail-success.
- [x] Test FOK retry: fail toi max -> FAILED.
- [x] Test dry-run khong submit order.

## 12) Integration tests

- [x] Mock CLOB: close order success flow.
- [x] Mock CLOB: close order fail flow.
- [x] Mock wallet co manual open position ngoai bot.
- [x] Verify manual position van duoc detect va close.
- [x] Verify incremental fetch chi lay fills moi.
- [x] Verify quote batch path hoat dong.
- [x] Verify quote timeout fallback cache.
- [x] Verify persisted config duoc nap dung sau restart.

## 13) Concurrency tests

- [x] Start/stop TP service lien tuc khong deadlock.
- [x] TP loop va runtime song song khong double submit.
- [x] tp_cancelling duoc clear dung trong moi nhanh error.

## 14) Acceptance checklist mapping

- [x] AC1: Co tab TP tren sidebar.
- [x] AC2: Scan wallet positions moi 5s.
- [x] AC3: PnL theo CURRENT/COST dung.
- [x] AC4: pnl_pct >= target thi close 100%.
- [x] AC5: Slippage default 2% + config duoc.
- [x] AC6: Target default 10% + config duoc.
- [x] AC7: Auto retry khi close fail.
- [x] AC8: Config duoc persist qua restart.
- [x] AC9: Position mo thu cong van detect va xu ly.

## 15) Rollout execution

- [x] Phase 1: Tab TP + persist + mock mode.
- [x] Phase 2: WalletPositionProvider + quote live.
- [x] Phase 3: Enable MarketCloseExecutor (dry-run truoc).
- [ ] Phase 4: Enable live close voi size nho, target cao.
- [x] Phase 5: Remove UI TP cu, finalize migration.
- [ ] Phase 6: Soak test production (monitor 24-48h).

## 16) Observability va runbook

- [x] Bo sung metric: tp_scan_cycle_ms.
- [x] Bo sung metric: tp_trigger_count.
- [x] Bo sung metric: tp_close_success_count.
- [x] Bo sung metric: tp_close_failure_count.
- [x] Bo sung metric: tp_skip_reason_count by reason.
- [x] Viet runbook: cach xu ly TP fail lien tuc.
- [x] Viet runbook: cach rollback nhanh ve dry-run.

## 17) Done definition

- [x] Tat ca unit/integration/concurrency tests pass.
- [x] Khong con error type checking trong scope file touched.
- [x] Khong con TP account-level UI o CTRL/SIG.
- [ ] Demo duoc 1 case trigger close thanh cong tren live (size nho).
- [x] Cap nhat docs su dung tab TP cho operator.
