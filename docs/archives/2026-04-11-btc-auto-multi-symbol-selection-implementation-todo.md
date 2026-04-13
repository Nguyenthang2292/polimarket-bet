# BTC Auto Multi-Symbol Selection Implementation To-Do

Nguon yeu cau: docs/2026-04-11-btc-auto-multi-symbol-selection-design.md  
Ngay tao: 2026-04-11  
Muc tieu: mo rong BTCA tu BTC-only sang quet nhieu symbol crypto, chon 1 co hoi tot nhat theo score moi chu ky, van giu 1 session / 1 active position.

## Definition of Done tong

- [x] BTCA co the scan nhieu symbol crypto tu Polymarket Gamma API, khong hard-code market list.
- [x] He thong chi nhan market crypto Up/Down 5-minute active, bo qua market mo ho/khong map deterministic.
- [x] Moi chu ky (khi khong co active position) chon duoc 1 TradeOpportunity co score cao nhat.
- [x] Van giu behavior hien tai: neu da co active position thi khong scan symbol moi.
- [x] Ratio gate duoc ap sau khi da chon best opportunity; fail gate thi skip chu ky, khong fallback rank #2.
- [x] Runtime event payload va UI hien thi ro symbol dang duoc danh gia/chon.
- [x] Session persistence co luu symbol trong active_position.
- [ ] Unit test + integration test + GUI test pass theo checklist trong file nay.

## Scope file du kien thay doi

### Files moi (tao)

- [x] src/btc_auto/candidate_selector.py
- [x] tests/btc_auto/test_candidate_selector.py

### Files can sua

- [x] src/btc_auto/__init__.py
- [x] src/btc_auto/market_finder.py
- [x] src/btc_auto/signal_engine.py
- [x] src/gui/panels/btc_auto.py
- [x] control_config.yaml
- [x] tests/btc_auto/test_market_finder.py
- [x] tests/btc_auto/test_signal_engine.py
- [x] tests/gui/test_btc_auto_panel.py

## Phase 0 - Alignment va implementation contract

- [ ] Doc lai toan bo design va khoa scope/non-goals.
- [x] Xac nhan giu nguyen ten class BTCAutoConfig/BTCSignalConfig (chi doi semantics signal.symbol thanh fallback/default).
- [x] Xac nhan ratio gate dat sau ranking (Decision D5) va khong fallback rank #2 (Decision D6).
- [x] Xac nhan `find_active_markets()` la pre-dedup va `find_symbol_candidates()` la post-dedup (Decision D11).
- [x] Xac nhan event symbol lay tu TradeOpportunity.symbol, khong them symbol vao SignalResult (Decision D12).

Exit criteria Phase 0:
- [ ] Team thong nhat implementation order, acceptance criteria, va tie-break deterministic rule.

## Phase 1 - Domain model va config extension

- [x] Mo rong dataclass Market:
- [x] - them `asset_code: str | None`
- [x] - them `ccxt_symbol: str | None`
- [x] Tao dataclass TradeOpportunity:
- [x] - symbol
- [x] - market
- [x] - signal
- [x] - score
- [x] Khong them `ratio_pct` vao TradeOpportunity (doc ratio qua market.yes_ratio_pct).
- [x] Them section config `market_selection` vao control_config.yaml:
- [x] - close_window_min_sec
- [x] - close_window_max_sec
- [x] - min_liquidity
- [x] Khong them `mode` field (YAGNI theo decision log D9).
- [x] Dam bao backward compatibility config cu voi `signal.symbol`.

Exit criteria Phase 1:
- [ ] App load duoc config cu va config moi, khong vo startup.

## Phase 2 - Market discovery multi-symbol (market_finder)

- [x] Bo sung method `find_active_markets() -> list[Market]`:
- [x] - fetch gamma markets active
- [x] - parse + validate + normalize
- [x] - tra ve raw list pre-dedup
- [x] Bo sung method `find_symbol_candidates() -> list[Market]`:
- [x] - nhan raw list
- [x] - dedup toi da 1 market/symbol
- [x] - dung rule tie-break deterministic
- [x] Giu method `find_active_market()` cho backward compatibility:
- [x] - goi `find_symbol_candidates()`
- [x] - loc theo fallback symbol
- [x] Implement parse market pattern:
- [x] - co asset crypto ro rang
- [x] - co up/down
- [x] - co 5 minute | 5-minute | 5min
- [x] Implement deterministic asset mapping:
- [x] - alias map (BTC/ETH/SOL/XRP/DOGE)
- [x] - map sang ccxt symbol (*/USDT)
- [x] Reject ambiguity:
- [x] - match nhieu asset
- [x] - khong match asset
- [x] - market mo ho/event khong spot-price
- [x] Validate close window/liquidity/outcomes/tokens theo config.
- [x] De-dup per symbol:
- [x] - closes_at som hon (nhung >= close_window_min_sec)
- [x] - neu bang nhau -> liquidity cao hon
- [x] - neu van bang -> market_id lexical order
- [x] Add observability log: raw market count, parsed count, symbol count.

Exit criteria Phase 2:
- [x] `find_active_markets()` va `find_symbol_candidates()` hoat dong dung semantics pre/post dedup.

## Phase 3 - Signal engine symbol override

- [x] Mo rong BTCSignalEngine.__init__ de nhan `symbol_override: str | None`.
- [x] Luu `self._symbol = symbol_override or config.signal.symbol`.
- [x] _fetch_ohlcv() dung self._symbol thay vi doc cung tu config.
- [x] Dam bao co the tao nhieu BTCSignalEngine instance cho nhieu symbol trong cung chu ky.
- [x] Khong pha vo behavior cu khi khong truyen symbol_override.

Exit criteria Phase 3:
- [x] Test xac nhan override dung va backward compatibility khong doi.

## Phase 4 - Candidate selector moi

- [x] Tao `src/btc_auto/candidate_selector.py`.
- [x] Implement class CandidateSelector:
- [x] - init(config, signal_engine_factory)
- [x] - async select_best_opportunity(markets)
- [x] Flow cho moi market:
- [x] - lay market.ccxt_symbol
- [x] - tao signal engine theo symbol
- [x] - fetch/tinh signal
- [x] - neu loi CCXT: log warning, skip symbol
- [x] - neu signal NEUTRAL: skip
- [x] - tao TradeOpportunity neu pass
- [x] Ranking rule:
- [x] - score desc
- [x] - closes_at asc
- [x] - liquidity desc
- [x] - symbol lexical asc
- [x] Tra None neu khong co opportunity hop le.
- [x] Ratio gate KHONG thuoc selector.

Exit criteria Phase 4:
- [x] Selector tra ket qua deterministic dung theo tie-break rule.

## Phase 5 - Runtime loop (_tick) orchestration

- [x] Refactor _tick() khi khong co active position:
- [x] - markets = find_symbol_candidates()
- [x] - neu rong -> SKIP no valid market
- [x] - best = select_best_opportunity(markets)
- [x] - neu None -> SKIP no signal candidate
- [x] - emit SIGNAL co symbol
- [x] - apply ratio gate tren best.market
- [x] - ratio fail -> SKIP, khong fallback
- [x] - place order bang best.market + best.signal
- [x] - set active position
- [x] - emit ENTRY co symbol
- [x] Giu nguyen nhanh active position settle hien tai (khong scan symbol moi).
- [x] Them `symbol` vao payload SKIP khi can cho debug.
- [x] Them log cycle summary:
- [x] - gamma markets, parsed, symbols, best symbol, best score

Exit criteria Phase 5:
- [x] Runtime loop hoat dong dung thu tu moi, van fail-soft khi API loi.

## Phase 6 - Session persistence va event payload

- [x] Bo sung `symbol` vao active_position dict khi persist.
- [x] Dam bao recover state sau restart van doc duoc position symbol.
- [x] Bo sung symbol vao runtime events:
- [x] - SIGNAL
- [x] - ENTRY
- [x] - SKIP (neu co candidate_count)
- [x] Dung source of truth la TradeOpportunity.symbol.

Exit criteria Phase 6:
- [x] UI va logs co the truy vet day du symbol da chon.

## Phase 7 - GUI BTCA updates

- [x] Them status lines moi:
- [x] - Selected symbol: -
- [x] - Candidates: 0
- [x] - Last scanned symbols: ...
- [x] Doi label config `signal.symbol` thanh `Fallback Symbol`.
- [x] Cap nhat runtime display:
- [x] - Direction: UP (ETH/USDT)
- [x] - Market: <market_id> | Symbol: ETH/USDT
- [x] - log entry: <symbol> -> <market_id>
- [x] Dam bao mau chu/trang thai dong bo voi style da nang cap cho BTCA.

Exit criteria Phase 7:
- [x] Operator nhin UI co the biet ngay symbol nao dang duoc danh gia/chon.

## Phase 8 - ML gate compatibility + observability

- [x] Giu ML gate optional nhu hien tai.
- [x] Them per-symbol ML gate log (bat buoc):
- [x] - symbol
- [x] - ml_gate PASS/BLOCK/SKIP
- [x] - ml_score
- [x] - direction
- [x] Them per-symbol CCXT failure log voi thong diep skip ro rang.
- [x] Dam bao khong crash khi mot symbol fail fetch, van tiep tuc symbol khac.

Exit criteria Phase 8:
- [x] Co du log de aggregate bias theo symbol va debug fetch failures.

## Phase 9 - Unit tests (chi tiet)

### tests/btc_auto/test_market_finder.py

- [x] test_parse_eth_sol_xrp_from_question
- [x] test_reject_ambiguous_asset_match
- [x] test_reject_non_5minute_market
- [x] test_find_active_markets_returns_pre_dedup
- [x] test_find_symbol_candidates_returns_post_dedup
- [x] test_dedup_tiebreak_closes_at_then_liquidity_then_market_id
- [x] test_dedup_reads_close_window_min_from_config

### tests/btc_auto/test_signal_engine.py

- [x] test_symbol_override_precedence_over_config_symbol
- [x] test_multiple_engine_instances_with_different_symbols
- [x] test_backward_compat_without_symbol_override

### tests/btc_auto/test_candidate_selector.py

- [x] test_select_highest_score_candidate
- [x] test_tiebreak_closes_at_then_liquidity_then_symbol
- [x] test_neutral_candidates_are_filtered_out
- [x] test_partial_ccxt_failure_skips_only_failed_symbol
- [x] test_all_symbol_fail_returns_none
- [x] test_trade_opportunity_uses_market_yes_ratio_pct
- [x] test_selector_does_not_apply_ratio_gate

### tests/gui/test_btc_auto_panel.py

- [x] test_render_selected_symbol_candidate_count_fields
- [x] test_runtime_event_updates_symbol_display
- [x] test_fallback_symbol_label_is_rendered

Exit criteria Phase 9:
- [x] Tat ca unit test moi pass xanh.

## Phase 10 - Integration scenarios

- [ ] Scenario 1 Happy path:
- [ ] - Gamma tra BTC/ETH/SOL
- [ ] - score BTC=61, ETH=72, SOL=68
- [ ] - ETH duoc chon
- [ ] - ratio pass
- [ ] - executor nhan market ETH
- [ ] Scenario 2 Ratio gate reject:
- [ ] - best fail ratio
- [ ] - skip chu ky
- [ ] - khong execute rank #2
- [ ] Scenario 3 All CCXT fail:
- [ ] - selector tra None
- [ ] - _tick skip no signal candidate
- [ ] - session van RUNNING
- [ ] Scenario 4 Partial CCXT fail:
- [ ] - mot symbol fail fetch
- [ ] - symbol con lai van duoc rank/chon

Exit criteria Phase 10:
- [ ] Integration test pass, khong regression flow cu.

## Phase 11 - Regression + manual UAT

- [x] Chay regression subset:
- [x] - tests/btc_auto
- [x] - tests/gui/test_btc_auto_panel.py
- [ ] Manual UAT:
- [ ] - khong co active position: thay scan nhieu symbol
- [ ] - co active position: khong scan symbol moi
- [ ] - skip no valid market/no signal candidate hien thi dung
- [ ] - selected symbol va candidates hien thi dung
- [ ] - ratio fail skip khong fallback
- [ ] - restart app, active_position symbol recover dung

Exit criteria Phase 11:
- [ ] Manual flow dat theo checklist, khong crash GUI.

## Phase 12 - Release prep va handoff

- [ ] Cap nhat docs lien quan neu can (operator notes / architecture summary).
- [ ] Chot changelog cho BTCA multi-symbol selection.
- [ ] Tong hop known risks con lai va follow-up de xet asyncio.gather khi can.
- [ ] De xuat metric theo doi sau deploy:
- [ ] - candidate_count trung binh/chu ky
- [ ] - skip reason distribution
- [ ] - ml_gate block rate theo symbol

Exit criteria Phase 12:
- [ ] Co handoff note ro rang cho van hanh va vong toi uu tiep theo.

## Khong duoc lam (non-goals)

- [ ] Khong chuyen BTCA thanh multi-position engine.
- [ ] Khong support market ngoai crypto Up/Down 5-minute.
- [ ] Khong su dung heuristic mo ho de suy dien asset.
- [ ] Khong doi session manager thanh portfolio manager.
- [ ] Khong bo sung provider market data ngoai CCXT trong scope nay.

## Milestones de giao viec

### M1 - Discovery + domain model

- [ ] Hoan tat Phase 1 + Phase 2
- [ ] Demo: in ra raw vs dedup symbol candidates dung quy tac

### M2 - Selection + runtime wiring

- [ ] Hoan tat Phase 3 + Phase 4 + Phase 5 + Phase 6
- [ ] Demo: chon 1 best symbol theo score va dat lenh dung symbol

### M3 - UI + observability + tests

- [ ] Hoan tat Phase 7 + Phase 8 + Phase 9 + Phase 10
- [ ] Demo: UI hien symbol/candidate + logs day du + test pass

### M4 - Regression + handoff

- [ ] Hoan tat Phase 11 + Phase 12
- [ ] Demo: regression xanh va UAT checklist dat
