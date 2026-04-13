# HEDGE Tab Implementation To-Do

Nguon yeu cau: docs/2026-04-08-manual-signal-hedge-design.md
Ngay tao: 2026-04-08
Muc tieu: trien khai tab HEDGE doc lap voi quy trinh 3 buoc (Analyze -> Hedge Calculation -> Execute Hedge) va Quick Hedge co popup xac nhan.

## Definition of Done tong

- [x] Co tab HEDGE rieng trong GUI, khong chen vao tab SIG.
- [x] Co day du 6 khoi UI: market link, scanner, time check, research, calculation, execute, quick hedge.
- [x] Pipeline research chay 3 nguon (Grok/Gemini Search/SerpAPI) + Gemini meta-judge tra JSON hop le.
- [x] Tinh dung HRS = uncertainty_score * 0.60 + mispricing_symmetry * 0.40.
- [x] Recommendation label map dung: Strong/Marginal/Exists/No Hedge.
- [x] Tinh hedge tren quote CLOB live, co fee reserve + slippage reserve.
- [x] Execute chi bat khi worst_case_net > 0 va phai recalc truoc khi dat lenh.
- [x] Quick Hedge chay full flow va bat buoc popup xac nhan truoc khi dat lenh.
- [x] Neu leg 1 fill, leg 2 fail thi phat HEDGE_PARTIAL_FILL_ALERT, khong auto-unwind.
- [x] Unit test + GUI test + integration test pass theo checklist.

## Scope file du kien thay doi

- [x] src/gui/app.py
- [x] src/gui/__main__.py
- [x] src/gui/panels/__init__.py
- [x] src/gui/panels/hedge.py (moi)
- [ ] src/gui/panels/manual_signal.py (chi neu can trich widget dung chung)
- [ ] src/gui/panels/take_profit_positions.py (chi neu can trich widget dung chung)
- [ ] src/manual_signal/polymarket_link.py (reuse, chi mo rong neu bat buoc)
- [ ] src/manual_signal/sources.py (reuse)
- [ ] src/manual_signal/time_checker.py (reuse)
- [x] src/hedge/__init__.py (moi)
- [x] src/hedge/models.py (moi)
- [x] src/hedge/resolver.py (moi)
- [x] src/hedge/research.py (moi)
- [x] src/hedge/calculator.py (moi)
- [x] src/hedge/execution.py (moi)
- [x] src/hedge/quick_orchestrator.py (moi)
- [ ] src/events/schemas.py (neu can them schema payload typed)
- [x] tests/gui/test_hedge_panel.py (moi)
- [x] tests/hedge/test_resolver.py (moi)
- [x] tests/hedge/test_research.py (moi)
- [x] tests/hedge/test_calculator.py (moi)
- [x] tests/hedge/test_execution.py (moi)
- [x] tests/hedge/test_quick_orchestrator.py (moi)
- [x] tests/integration/test_hedge_flow.py (moi)

## Phase 0 - Chuan bi va baseline

- [x] Doc lai toan bo docs/2026-04-08-manual-signal-hedge-design.md va chot non-goals.
- [ ] Xac nhan API key/runtime dependencies cho Grok, Gemini, SerpAPI trong moi truong local.
- [ ] Chup baseline GUI layout de so sanh sau khi them tab moi.
- [x] Chot convention tag UI prefix: `hg_`.
- [x] Chot convention event namespace: `HEDGE_*`.

## Phase 1 - Wiring tab HEDGE vao App

- [x] Them panel key `hedge` vao danh sach PANELS.
- [x] Them label sidebar `HEDGE` vao PANEL_LABELS.
- [x] Dang ky panel moi vao PANEL_REGISTRY trong bootstrap GUI.
- [x] Khoi tao dependency cho panel hedge: bus, scanner, time_checker, clients can thiet.
- [x] Dam bao switch panel khong anh huong panel SIG/TP hien tai.

## Phase 2 - Tao panel skeleton va state co ban

- [x] Tao file src/gui/panels/hedge.py voi class HedgePanel(BasePanel).
- [x] Them cac tag chuan cho toan bo widget trong tab HEDGE.
- [x] Tao cac helper reset state: reset_research, reset_calc, reset_execute, reset_quick.
- [x] Them bind subscriptions cho cac event HEDGE_*.
- [x] Dam bao panel chi render UI, khong chua hedge math va execution logic.

## Phase 3 - Market link + Find Live Bets + Check Time Left

- [x] Them market link input `hg_link_input` + status label.
- [x] Reuse validator polymarket link tu manual_signal.polymarket_link.
- [x] Them scanner controls: elapsed%, momentum%, button scan.
- [ ] Them bang ket qua scanner co cot Hedge Gap = 1 - (price_a + price_b).
- [x] Sap xep scanner rows giam dan theo Hedge Gap.
- [x] Click row scanner auto-populate market link input.
- [x] Them block Check Time Left (button + result box).
- [x] Truyen ket qua time check vao context cho buoc Analyze.

## Phase 4 - Shared widget extraction (neu can)

- [ ] Xac dinh phan chung giua SIG/TP/HEDGE: market link block, scanner block, time check block.
- [ ] Trich helper dung chung vao module gui helper phu hop.
- [ ] Dam bao khong lam thay doi hanh vi hien tai cua SIG va TP sau khi trich.
- [ ] Viet regression test/toi thieu smoke test cho SIG va TP sau extraction.

## Phase 5 - Domain model + resolver

- [x] Tao HedgeMarket model (market_id, token map, outcomes, current odds).
- [x] Tao HedgeCalculationSnapshot model (prices, sizes, reserves, net scenarios).
- [x] Tao HedgeResearchSnapshot model (weights, uncertainty, symmetry, hrs, label).
- [x] Tao HedgeResolver de parse link va resolve market metadata.
- [x] Bat buoc reject market khong phai 2 outcomes.
- [x] Bat buoc map dung outcome label -> token id tu metadata, khong theo display order.
- [x] Fail closed neu thieu token mapping hoac metadata khong hop le.

## Phase 6 - Research orchestrator + Gemini meta-judge

- [x] Tao HedgeResearchOrchestrator nhan market + time-check context.
- [x] Chay Grok, Gemini Search, SerpAPI song song bang worker/background thread.
- [x] Emit HEDGE_RESEARCH_SOURCE_DONE moi khi tung nguon xong.
- [x] Gui raw outputs + market odds + time-check vao Gemini meta-judge.
- [x] Dinh nghia strict JSON schema cho meta-judge response:
- [x] - weights per source
- [x] - uncertainty_score (0..1)
- [x] - mispricing_symmetry (0..1)
- [x] Parse JSON fail closed neu malformed/missing fields/out of range.
- [x] Tinh HRS theo cong thuc da chot.
- [x] Map label theo bang recommendation da duyet.
- [x] Emit HEDGE_RESEARCH_RESULT payload day du cho UI.

## Phase 7 - Hedge calculator

- [x] Tao HedgeCalculator lay quote CLOB live cho ca 2 outcomes.
- [x] Dinh nghia aggressive_buy_estimate logic + timeout ngan.
- [x] Tinh size_i = stake_per_outcome / entry_price_i.
- [x] Tinh total_capital, gross_payout_a/b, fee reserve, slippage reserve.
- [x] Tinh net_if_a_wins, net_if_b_wins, worst_case_net, best_case_net.
- [x] Danh dau executable chi khi worst_case_net > 0.
- [x] Emit HEDGE_CALC_RESULT voi snapshot hien thi day du USDC values.
- [x] Fail closed neu quote stale/missing fee data/missing orderbook.

## Phase 8 - Execution service

- [x] Tao HedgeExecutionService nhan request tu panel/orchestrator.
- [x] Recalc bat buoc truoc khi dat lenh, dung quote moi.
- [x] Block execution neu recalc worst_case_net <= 0.
- [x] Dat 2 leg theo thu tu tuan tu (sequential), khong dat song song.
- [x] Ap slippage-capped price cho tung lenh.
- [x] Neu leg 1 fail -> fail toan flow, khong mo leg nao.
- [x] Neu leg 1 fill, leg 2 fail -> emit HEDGE_PARTIAL_FILL_ALERT, giu nguyen leg 1.
- [x] Emit HEDGE_EXEC_RESULT khi full success.
- [x] Emit HEDGE_EXEC_ERROR khi loi he thong.

## Phase 9 - Quick Hedge orchestrator

- [x] Tao QuickHedgeOrchestrator chay sequence: resolve -> research -> calc.
- [x] Emit HEDGE_QUICK_PREVIEW voi summary: worst/best, HRS, label, reserves.
- [x] Panel hien popup xac nhan blocking tren preview event.
- [x] Nhan HEDGE_QUICK_CONFIRMED de tiep tuc execute.
- [x] Nhan HEDGE_QUICK_CANCELLED de dung flow, khong dat lenh.
- [x] Dam bao Quick Hedge cung dung recalc-before-execute trong execution service.

## Phase 10 - UI state, enable/disable, va operator safety

- [x] Analyze button disable trong khi research dang chay.
- [x] Hedge Calculation button chi enable sau Analyze success.
- [x] Execute button chi enable khi co calc snapshot executable.
- [x] Quick Hedge button disable neu link invalid hoac stake <= 0.
- [x] Them quick stake buttons 1/5/10/100 thay the truc tiep gia tri input.
- [x] Hien HRS va per-source weights ro rang truoc khi cho Calculate.
- [x] Hien alert partial-fill noi bat trong `hg_alert_box`.
- [x] Mau label recommendation phan biet ro: Strong/Marginal/Exists/No Hedge.
- [ ] Popup Quick Hedge hien so quan trong o font lon: worst-case net + HRS.

## Phase 11 - Event contracts va logging

- [x] Implement/standardize cac event:
- [x] - HEDGE_SCAN_STARTED / RESULT / ERROR
- [x] - HEDGE_TIME_CHECK_RESULT
- [x] - HEDGE_RESEARCH_STARTED / SOURCE_DONE / RESULT / ERROR
- [x] - HEDGE_CALC_STARTED / RESULT / ERROR
- [x] - HEDGE_EXEC_STARTED / RESULT / ERROR / PARTIAL_FILL_ALERT
- [x] - HEDGE_QUICK_PREVIEW / CONFIRMED / CANCELLED
- [x] Chot payload contract cho tung event de test duoc.
- [x] Them structured logs pre-trade/post-trade cho audit.
- [x] Dam bao timeout va error message de operator de triage.

## Phase 12 - Unit tests

- [x] test_resolver_accepts_2_outcome_market
- [x] test_resolver_rejects_3_outcome_market
- [x] test_resolver_token_mapping_not_by_display_order
- [x] test_hrs_formula_basic
- [x] test_recommendation_mapping_by_hrs_and_worst_case
- [x] test_meta_judge_parse_valid_json
- [x] test_meta_judge_parse_malformed_json_fail_closed
- [x] test_meta_judge_parse_missing_fields_fail_closed
- [x] test_calculator_worst_case_net_formula
- [x] test_calculator_reserve_application
- [x] test_execution_recalc_blocks_negative_worst_case
- [x] test_execution_partial_fill_alert_path
- [x] test_quick_orchestrator_confirm_path
- [x] test_quick_orchestrator_cancel_path

## Phase 13 - GUI tests

- [x] test_quick_stake_buttons_replace_input
- [x] test_analyze_disabled_while_running
- [x] test_calculate_disabled_until_analyze_success
- [x] test_execute_disabled_until_profitable_snapshot
- [x] test_quick_preview_popup_shows_summary_values
- [x] test_quick_cancel_places_no_orders
- [x] test_partial_fill_alert_visible
- [x] test_scanner_has_hedge_gap_column_sorted_desc

## Phase 14 - Integration tests

- [x] manual flow profitable hedge success
- [x] quick hedge profitable success
- [x] market moved between analyze and calculate
- [x] market moved between calculate and execute -> blocked by recalc
- [x] leg1 success leg2 fail -> partial fill alert
- [x] gemini meta-judge timeout -> fail closed

## Phase 15 - Manual operator UAT checklist

- [ ] Paste valid polymarket link -> status valid.
- [ ] Scanner row click -> link auto-filled.
- [ ] Analyze xong thay weights + HRS + label.
- [ ] Calculate xong thay full USDC snapshot.
- [ ] Execute bi khoa khi worst_case_net <= 0.
- [ ] Execute thanh cong khi worst_case_net > 0.
- [ ] Quick Hedge popup hien dung summary va cancel khong dat lenh.
- [ ] Quick Hedge confirm dat lenh theo flow 2 leg tuan tu.
- [ ] Partial fill alert de thay, co thong tin xu ly tiep theo.

## Khong duoc lam (non-goals)

- [x] Khong ho tro market 3 outcomes/draw trong scope nay.
- [x] Khong auto-execute khong co xac nhan operator.
- [x] Khong auto-unwind leg da fill khi partial-fill.
- [x] Khong refactor lon execution pipeline thanh framework moi.
- [x] Khong them persistence hedge draft qua app restart.
- [x] Khong dua I-Ching vao HEDGE tab.

## Tieu chi nghiem thu cuoi

- [ ] Hoan tat toan bo checklist Phase 1 -> Phase 15.
- [x] Unit/GUI/Integration tests pass trong CI local scope.
- [ ] Khong regression tren tab SIG va TP.
- [x] Event logs du de audit cho execute va partial-fill.
- [x] Operator co the thuc hien full flow hedge an toan trong 1 tab.
