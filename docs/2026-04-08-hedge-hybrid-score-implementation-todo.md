# HEDGE Hybrid Score V2 Implementation To-Do

Nguon yeu cau: docs/2026-04-08-hedge-hybrid-score-design.md
Ngay tao: 2026-04-08
Muc tieu: nang cap Step 2 sang Hybrid V2 (EV + HRS + Monte Carlo + sizing mode), bo hard gate worst_case_net, va chuyen execute gate sang final_hybrid_score.

## Definition of Done tong

- [x] Step 1 HRS giu nguyen cong thuc va hanh vi hien tai.
- [x] Step 2 co sizing mode: balanced, aggressive, safestest.
- [x] Tong von giu co dinh: total_capital = 2 x stake_per_outcome.
- [x] Research payload co market_prob + gemini_prob + model_prob (anchored/clamped).
- [x] Calculator/decision payload co EV score, base_hybrid_score, final_hybrid_score.
- [x] Monte Carlo hoat dong voi 3 vai tro: risk overlay, score input, sizing refinement.
- [x] Execute button va execute service dung gate final_hybrid_score >= 0.48.
- [x] worst_case_net chi con la thong tin tham khao tren UI/log.
- [x] Quick Hedge popup hien sizing USDC/% cho 2 leg + base/MC/final score.
- [x] Unit test + integration test + GUI test pass theo checklist ben duoi.

## Scope file du kien thay doi

- [x] src/hedge/models.py
- [x] src/hedge/research.py
- [x] src/hedge/calculator.py
- [x] src/hedge/execution.py
- [x] src/hedge/quick_orchestrator.py
- [x] src/hedge/sizing.py (moi)
- [x] src/hedge/decision.py (moi)
- [x] src/hedge/monte_carlo.py (moi)
- [x] src/gui/panels/hedge.py
- [x] src/events/schemas.py (neu can schema typed cho event moi)
- [x] control_config.yaml
- [x] src/config.py (neu can map bien runtime moi)
- [x] tests/hedge/test_research.py
- [x] tests/hedge/test_calculator.py
- [x] tests/hedge/test_execution.py
- [x] tests/hedge/test_quick_orchestrator.py
- [x] tests/hedge/test_sizing.py (moi)
- [x] tests/hedge/test_decision.py (moi)
- [x] tests/hedge/test_monte_carlo.py (moi)
- [x] tests/gui/test_hedge_panel.py
- [x] tests/integration/test_hedge_flow.py

## Phase 0 - Chuan bi va feature flag

- [x] Them feature flag hedge_hybrid_v2 (default false) de rollout an toan.
- [ ] Chot strategy migration: debug mode hien song song old/new score truoc khi cutover.
- [x] Chot fallback behavior khi MC unavailable: final_hybrid_score = base_hybrid_score, mc_status=fallback.
- [x] Chot execute thresholds runtime:
- [x] - strong_threshold = 0.68
- [x] - execute_threshold = 0.48
- [x] Chot sigmoid constants: ev_sigmoid_k=20, mc logistic k=10 cho p50/cvar.

## Phase 1 - Mo rong data models

### HedgeResearchSnapshot

- [x] Them market_prob_a, market_prob_b.
- [x] Them gemini_prob_a, gemini_prob_b, gemini_confidence.
- [x] Them model_prob_a, model_prob_b.
- [x] Them probability_note de luu thong tin clamp/fallback.
- [x] Cap nhat to_payload de day du cac field moi.

### HedgeCalculationSnapshot

- [x] Them sizing_mode, stake_a, stake_b, sizing_weight_a, sizing_weight_b.
- [x] Them market_prob_a, market_prob_b.
- [x] Them ev_net, ev_roi, ev_score, base_hybrid_score.
- [x] Them mc_risk_score, final_hybrid_score, hybrid_label, execute_allowed, mc_status.
- [x] Them mc stats: expected pnl/roi, prob_profit, prob_breakeven_or_better, p5/p50/p95, cvar95, max_draw_proxy.
- [x] Them sizing_note.
- [x] Giu field cu executable/worst_case_net de backward compatibility (deprecate executable trong logic moi).

## Phase 2 - Research probability pipeline (market -> gemini -> anchored model)

- [x] Tinh market baseline prob tu entry prices snapshot: p_mkt = price / (price_a + price_b).
- [x] Fail closed neu tong gia <= 0.
- [x] Mo rong meta-judge schema de tra p_gemini_a, p_gemini_b, confidence.
- [x] Normalize p_gemini de tong = 1.
- [x] Clamp drift theo HRS:
- [x] - delta_cap = 0.03 + 0.12 * HRS
- [x] - p_model_a = clamp(p_gemini_a, p_mkt_a - delta_cap, p_mkt_a + delta_cap)
- [x] - p_model_b = 1 - p_model_a
- [x] Luu note khi co clamp/fallback vao probability_note.
- [x] Emit HEDGE_RESEARCH_RESULT payload moi (co baseline/gemini/model probs).

## Phase 3 - Sizing strategy engine

- [x] Tao HedgeSizingStrategyEngine trong src/hedge/sizing.py.
- [x] Input: market probs, entry prices, reserves rates, total_capital, mode.
- [x] Output: weights va stake A/B + note.

### balanced

- [x] Implement w_a = 0.5, w_b = 0.5.

### aggressive

- [x] Xac dinh low_prob_leg tu market_prob.
- [x] Implement tilt:
- [x] - edge = abs(p_mkt_a - p_mkt_b)
- [x] - tilt = clamp(base_tilt + edge_multiplier * edge, tilt_min, tilt_max)
- [x] Config defaults: base_tilt=0.05, edge_multiplier=0.50, tilt_min=0.05, tilt_max=0.20.
- [x] Allocate them von cho low_prob_leg.

### safestest

- [x] Xac dinh high_prob_leg tu market_prob.
- [x] Implement closed-form w_h_star theo design.
- [x] Guard denominator <= 0 thi bo qua closed-form.
- [x] Neu w_h_star ngoai range, chon w_h best-effort toi uu abs(net_if_high_prob_wins).
- [x] Enforce w_h >= 0.5.
- [x] Config defaults: min_high_prob_weight=0.50, max_high_prob_weight=0.95.

## Phase 4 - Decision engine (deterministic score)

- [x] Tao HedgeDecisionEngine trong src/hedge/decision.py.
- [x] Input: sizing output + calc snapshot + model probs + HRS.
- [x] Tinh EV:
- [x] - ev_net = p_model_a * net_if_a_wins + p_model_b * net_if_b_wins
- [x] - ev_roi = ev_net / total_capital
- [x] Implement EV sigmoid score:
- [x] - ev_score = 1 / (1 + exp(-20 * ev_roi))
- [x] Tinh base_hybrid_score = 0.70 * ev_score + 0.30 * HRS.
- [x] Implement label mapping moi:
- [x] - >= 0.68 => Strong Hedge
- [x] - 0.48..0.67 => Marginal Hedge
- [x] - < 0.48 => Below Threshold (UI text: Hedge Exists - Score Too Low)

## Phase 5 - Monte Carlo engine

- [x] Tao HedgeMonteCarloEngine trong src/hedge/monte_carlo.py.
- [x] Input: quote/reserve snapshot + selected sizing + probs + HRS + config.
- [x] Implement sampling p_true_a (truncated normal, clamped theo delta cap).
- [x] Implement slippage multiplier triangular (0.5, 1.0, 1.5).
- [x] Implement fee jitter +/-10%.
- [x] Tinh outputs: expected pnl/roi, prob_profit, prob_breakeven_or_better, p5/p50/p95, cvar95, max_draw_proxy.
- [x] Implement mc_risk_score:
- [x] - mc_p50_component = logistic(10 * mc_p50_roi)
- [x] - mc_tail_component = logistic(10 * mc_cvar_roi)
- [x] - mc_risk_score = clamp(0.50*prob_profit + 0.30*p50_component + 0.20*tail_component)
- [x] Blend final score:
- [x] - final_hybrid_score = (1 - mc_weight) * base_hybrid_score + mc_weight * mc_risk_score
- [x] Default mc_weight = 0.20.
- [x] Implement fallback status khi MC loi/timeouts: mc_status=fallback.

## Phase 6 - Refactor calculator pipeline cho V2

- [x] Chia logic theo ordering:
- [x] - SizingStrategyEngine ra deterministic target allocation.
- [x] - DecisionEngine tinh base score tu allocation hien tai.
- [x] - MonteCarloEngine scan candidate allocations theo mode objective.
- [x] - Neu MC doi allocation, DecisionEngine re-run de dong bo score va net.
- [x] Cap nhat HedgeCalculator de luu du market_prob/model_prob va score fields vao snapshot.
- [x] Van tinh/luu worst_case_net de operator tham khao.
- [x] Backward compatibility: van emit field cu de panel cu khong vo ngay.

## Phase 7 - Execution gate migration

- [x] Trong HedgeExecutionService, doi hard block:
- [x] - Bo check recalc.worst_case_net <= 0 lam blocker.
- [x] - Them check recalc.final_hybrid_score < execute_threshold la blocker.
- [x] Error payload moi khi bi block:
- [x] - threshold, current_final_score, base_score, mc_status, sizing_mode.
- [x] Log pre-trade/post-trade bo sung base/final/mc score va mode.
- [x] Van bat buoc recalc truoc execute.

## Phase 8 - Quick Hedge orchestrator update

- [x] Quick preview payload them sizing mode + stake A/B USDC/%.
- [x] Preview payload them base_hybrid_score, mc_risk_score, final_hybrid_score, execute_allowed.
- [x] Preview payload them market/gemini/model probs.
- [x] Preview payload van show worst_case_net nhung danh dau reference_only.
- [x] Confirm path dung gate moi final_hybrid_score.

## Phase 9 - GUI Step 2 + popup

- [x] Them sizing mode selector tren panel HEDGE (balanced/aggressive/safestest).
- [x] Render cac field moi trong block Hedge Calculation:
- [x] - Sizing mode
- [x] - Market baseline probs
- [x] - Gemini probs + confidence
- [x] - Model probs (anchored)
- [x] - Leg A USDC (%)
- [x] - Leg B USDC (%)
- [x] - EV ROI
- [x] - EV Score (sigmoid k=20)
- [x] - Base Hybrid Score
- [x] - MC Risk Score
- [x] - Final Hybrid Score
- [x] - MC Prob Profit
- [x] - MC P5/P50/P95
- [x] - MC CVaR95
- [x] - Recommendation (Strong/Marginal/Exists)
- [x] - worst-case net (reference)
- [x] Execute button enable theo execute_allowed (threshold 0.48).
- [x] Label Below Threshold hien thi ro: Hedge Exists - Score Too Low.
- [x] Quick Hedge popup them sizing mode, stake 2 leg USDC/%, base/mc/final score, execute_allowed.

## Phase 10 - Event contracts

- [x] HEDGE_RESEARCH_RESULT co baseline/gemini/model probs.
- [x] HEDGE_CALC_RESULT co sizing + score + MC stats + execute_allowed + hybrid_label + mc_status.
- [x] HEDGE_EXEC_ERROR co payload block-by-score chi tiet.
- [x] Dam bao consumers cu khong crash khi event them field moi.

## Phase 11 - Configuration va runtime wiring

- [x] Mo rong control_config.yaml voi block hedge.hybrid/sizing/monte_carlo theo design.
- [x] Mapping config vao runtime (qua src/config.py hoac config loader hien tai).
- [x] Defaults:
- [x] - ev_weight=0.70, hrs_weight=0.30, mc_weight=0.20
- [x] - execute_threshold=0.48, strong_threshold=0.68
- [x] - ev_sigmoid_k=20
- [x] - interactive_paths=1000
- [x] - candidate_steps_per_side=4
- [x] - prob sigma/slippage/fee jitter params theo design
- [x] Validate range config de fail fast khi sai.

## Phase 12 - Observability

- [x] Structured logs moi cho moi decision:
- [x] - market_id, sizing_mode, stake_a/b (USDC + %)
- [x] - HRS, p_mkt, p_gemini, p_model
- [x] - ev_roi, ev_score, base_hybrid, mc_risk, final_hybrid
- [x] - mc_prob_profit, p5, cvar95
- [x] - worst_case_net(reference), execute_allowed, mc_status
- [x] Them metrics:
- [x] - hedge_base_hybrid_score
- [x] - hedge_final_hybrid_score
- [x] - hedge_mc_risk_score
- [x] - hedge_ev_roi
- [x] - hedge_mc_prob_profit
- [x] - hedge_execute_blocked_by_score_total
- [x] - hedge_execute_allowed_total
- [x] - hedge_sizing_mode_selected_total{mode}

## Phase 13 - Unit tests

- [x] Test probability normalization + clamp drift cap theo HRS.
- [x] Test EV sigmoid monotonic (k=20).
- [x] Test base score formula 70/30.
- [x] Test final score blend voi mc_weight.
- [x] Test aggressive tilt bounds + huong ve low_prob_leg.
- [x] Test safestest closed-form trong case feasible.
- [x] Test safestest fallback khi denominator <= 0 hoac infeasible.
- [x] Test total_capital giu nguyen qua moi mode.
- [x] Test boundary labels tai 0.48 va 0.68.
- [x] Test execute_allowed dung threshold 0.48.
- [x] Test MC fallback status.
- [x] Test MC score components p50/cvar logistic.

## Phase 14 - Integration tests

- [x] balanced cho split 50/50 nhu legacy.
- [x] aggressive day nhieu von vao low_market_prob leg.
- [x] safestest day nhieu von vao high_market_prob leg.
- [x] safestest giam abs(net_if_high_prob_wins) so voi balanced.
- [x] Case A: worst_case_net < 0 nhung final score >= 0.48 => execute duoc phep.
- [x] Case B: worst_case_net > 0 nhung final score < 0.48 => execute bi khoa.
- [x] Recalc truoc execute lam score roi duoi threshold => bi block.
- [x] Gemini probability payload malformed => fail closed.
- [x] MC unavailable => fallback base_hybrid_score + mc_status=fallback.

## Phase 15 - GUI tests va UAT

- [x] GUI test: hien sizing mode selector.
- [x] GUI test: hien stake USDC/% cho 2 leg.
- [x] GUI test: hien MC lines (prob profit, p5/p50/p95, cvar95).
- [x] GUI test: execute button driven boi final score threshold.
- [x] GUI test: worst-case luon hien reference-only.
- [x] GUI test: quick popup co sizing % + base/mc/final.
- [ ] Manual UAT: validate cac mode tren 3 market mau.
- [ ] Manual UAT: compare old/new score trong debug mode truoc cutover.

## Phase 16 - Rollout

- [ ] Step 1: merge code sau feature flag off (safe deploy).
- [ ] Step 2: bat debug dual-values cho nhom operator nho.
- [ ] Step 3: bat selector sizing mode + MC diagnostics tren UI.
- [ ] Step 4: chuyen execute gate sang final_hybrid_score.
- [ ] Step 5: tat logic cu hard gate worst_case_net trong execution path.
- [ ] Step 6: cleanup field deprecate (executable) sau 1 chu ky on dinh.

## Khong duoc lam (non-goals)

- [x] Khong doi sang strategy 1-leg directional.
- [x] Khong auto-trade khi chua co thao tac operator.
- [x] Khong bo fee/slippage accounting.
- [x] Khong thay doi cong thuc Step 1 HRS.
- [x] Khong tang tong von khi doi sizing mode.
- [x] Khong thay deterministic score bang MC-only optimizer.

## Tieu chi nghiem thu cuoi

- [ ] Hoan tat checklist Phase 0 -> Phase 16.
- [x] Execute gate su dung final_hybrid_score o tat ca code path manual + quick.
- [x] UI hien ro score stack: EV -> Base Hybrid -> MC -> Final Hybrid.
- [x] Log/metrics du de audit moi quyet dinh hedge.
- [x] Khong regression cho flow HEDGE hien tai khi mode balanced + MC fallback.

