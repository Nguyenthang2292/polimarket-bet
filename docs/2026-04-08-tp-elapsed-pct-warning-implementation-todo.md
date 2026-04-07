# TP Elapsed % Warning Implementation To-Do

Nguon yeu cau: docs/design-tp-elapsed-pct-warning.md
Ngay tao: 2026-04-08
Muc tieu: them elapsed_pct vao TimeCheckResult va hien canh bao khi "Check Time Left" cho thay thay tran dau chua qua 60%.

## Definition of Done tong

- [x] TimeCheckResult co 2 field moi: elapsed_pct va elapsed_pct_estimated.
- [x] Link path tinh elapsed_pct tu timestamp/remaining minutes voi do chinh xac cao.
- [x] Gemini path tinh elapsed_pct theo period + league; fallback heuristic khi thieu du lieu.
- [x] TP panel hien "Elapsed: X%" khi co data, va hien warning cam khi elapsed_pct < 0.60.
- [x] Neu elapsed_pct la uoc tinh, UI them suffix "(est.)" va warning co note estimated.
- [x] SIG tab khong bi thay doi hanh vi.
- [x] Co unit test cho parser/tinh toan elapsed va regression test cho flow cu.

## Phase 0 - Chuan bi

- [x] Xac nhan pham vi file thay doi:
	- src/manual_signal/models.py
	- src/manual_signal/time_checker.py
	- src/gui/panels/take_profit_positions.py
- [x] Chot constant nguong canh bao som: _EARLY_MATCH_THRESHOLD = 0.60.
- [x] Chot policy UI: elapsed_pct is None => khong hien dong elapsed/warning.

## Phase 1 - Data model (TimeCheckResult)

- [x] Them elapsed_pct: float | None = None vao dataclass TimeCheckResult.
- [x] Them elapsed_pct_estimated: bool = False vao dataclass TimeCheckResult.
- [x] Dam bao vi tri field moi co default de khong pha vo constructor call hien tai.
- [x] Ra soat typing/mypy cho cac diem khoi tao TimeCheckResult.

## Phase 2 - Time checker constants va parser

- [x] Tai su dung _SPORT_DURATION_MINUTES tu src/manual_signal/polymarket_link.py.
- [x] Them _SPORT_PERIOD_MINUTES trong src/manual_signal/time_checker.py.
- [x] Bao gom mapping period cho soccer/football, nba/basketball, ncaab, nfl/ncaaf.
- [x] Ghi chu ro nhung mon khong fixed-time (mlb, tennis, esports) se vao heuristic.
- [x] Them regex constants:
	- _ORDINAL_PERIOD_RE
	- _Q_PATTERN_RE
- [x] Them static method _parse_period_index(period) -> tuple[int, int | None] | None.
- [x] Xu ly cac case dac biet trong parser:
	- Extra Time / OT / Penalties => tra None de caller xu ly.
	- Half Time / Halftime => (1, 2).
	- Q1..Q4 => (idx, 4).
	- "1st Half", "2nd Quarter", "Set 2", "Map 3" => parse dung index.

## Phase 3 - elapsed_pct cho link path

- [x] Them method _compute_elapsed_from_link(linked_market, minutes_remaining, now).
- [x] Logic uu tien 1: total - minutes_remaining.
- [x] Logic fallback 2: now - game_start_time.
- [x] Clamp ket qua vao [0.0, 1.0].
- [x] Tra ve tuple (elapsed_pct, is_estimated) voi is_estimated=False cho link path.
- [x] Neu khong du du lieu total/start/remaining => tra (None, False).

## Phase 4 - elapsed_pct cho Gemini path

- [x] Them method _infer_sport_from_league(league) de map keyword -> sport key.
- [x] Bao gom alias bo sung cho soccer va esports trong infer logic.
- [x] Them method _compute_elapsed_from_gemini(period, minutes_remaining, league).
- [x] Xu ly special periods:
	- Extra Time / OT / Penalties => (1.0, False).
- [x] Exact path khi co period_structure + period_index:
	- completed_mins + elapsed_in_current
	- total_duration = sum(period_structure)
	- clamp [0.0, 1.0]
	- is_estimated=False
- [x] Heuristic path khi parse duoc period nhung thieu total structure:
	- neu co total_periods => heuristic = (period_idx - 0.5) / total_periods
	- is_estimated=True
- [x] Truong hop con lai => (None, False).

## Phase 5 - Tich hop vao 2 code path hien co

- [x] Trong _check_from_link, goi _compute_elapsed_from_link.
- [x] Truyen elapsed_pct va elapsed_pct_estimated vao TimeCheckResult.
- [x] Trong check (Gemini/text path), goi _compute_elapsed_from_gemini.
- [x] Truyen elapsed_pct va elapsed_pct_estimated vao TimeCheckResult.
- [x] Xac nhan khong co thay doi side effect voi polymarket_confirmed/market_id flow.

## Phase 6 - UI TP panel (result box)

- [x] Them tag moi trong src/gui/panels/take_profit_positions.py:
	- _TAG_TIME_CHECK_ELAPSED
	- _TAG_TIME_CHECK_WARN_EARLY
- [x] Tang child window height result box 90 -> 115.
- [x] Them text line cho elapsed (mac dinh show=False).
- [x] Them text line warning mau cam, co wrap, show=False.
- [x] Cap nhat _on_time_check_result() theo logic:
	- elapsed_pct co gia tri => hien "Elapsed: X%".
	- elapsed_pct_estimated=True => them "(est.)".
	- elapsed_pct < _EARLY_MATCH_THRESHOLD => hien warning cam.
	- elapsed_pct is None => hide elapsed + warning.
- [x] Dam bao reset/hide warning khi check lan sau khong con dieu kien.

## Phase 7 - Unit test va validation

- [x] Them test cho _parse_period_index:
	- "1st Half", "2nd Half", "Q1", "Q4", "Set 2", "Map 3", "Half Time", "Extra Time".
- [x] Them test cho _compute_elapsed_from_link:
	- Co minutes_remaining.
	- Fallback game_start_time.
	- Khong du du lieu => None.
	- Clamp duoi 0 va tren 1.
- [x] Them test cho _compute_elapsed_from_gemini:
	- Exact path co period structure.
	- Heuristic path (total_periods known).
	- Extra Time/OT => 1.0.
	- period/league thieu du lieu => None.
- [x] Them test regression cho constructor TimeCheckResult cu khong break.
- [ ] Them test UI-level (neu suite ho tro) cho hien/hidden elapsed va warning.

## Phase 8 - Manual E2E checklist

- [ ] Case 1 (link path, match som): elapsed < 60%, warning hien mau cam.
- [ ] Case 2 (link path, match sau): elapsed >= 60%, warning an.
- [ ] Case 3 (gemini exact): period/league ro rang, elapsed hien khong co "(est.)".
- [ ] Case 4 (gemini heuristic): elapsed hien co "(est.)" va warning note estimated.
- [ ] Case 5 (khong du data): khong hien elapsed, khong hien warning.
- [ ] Xac nhan SIG tab va flow khac khong thay doi.

## Khong duoc lam

- [ ] Khong duplicate _SPORT_DURATION_MINUTES o noi khac.
- [ ] Khong dua business logic elapsed computation vao GUI layer.
- [ ] Khong them warning khi elapsed_pct is None.
- [ ] Khong mo rong scope sang tab khac ngoai TakeProfitPositionsPanel.

## Tieu chi nghiem thu cuoi

- [ ] Toan bo checklist Phase 1 -> Phase 8 dat.
- [x] Test pass cho scope manual_signal + gui lien quan.
- [x] Khong co regression trong flow check time left hien tai.
- [x] Operator nhan duoc thong tin ro rang: elapsed %, estimated status, va canh bao som.
