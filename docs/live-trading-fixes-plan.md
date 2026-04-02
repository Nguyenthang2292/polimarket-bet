# Live Trading Fixes — Implementation Plan

> **Trạng thái:** Ready for implementation
> **Ngày tạo:** 2026-04-01
> **Scope:** Live mode only (`paper_mode=False`)

## Goal
Sửa 3 vấn đề live trading đã chốt trong brainstorming:
- GUI chính phải hiển thị đúng `OPEN_ORDER` live trên tài khoản Polymarket và `OPEN_POSITION`, ưu tiên `OPEN_ORDER`.
- Program chỉ chọn market `Sport` ngắn hạn theo horizon cấu hình trong GUI, mặc định `<= 24 giờ`.
- Execution mặc định dùng `maker`, bám `best bid/ask`, và tự `cancel + repost` khi không khớp.

## Execution Team
- Team blueprint: `docs/live-trading-fixes-agents-team.md`
- Execution mode: orchestrator + domain implementers + 2-stage reviewers (`spec compliance`, `code quality`)

## Baseline Decisions
- Nguồn thật cho `OPEN_ORDER`: Polymarket live API, không phải chỉ DynamoDB.
- Bảng chính: hiển thị chung `OPEN_ORDER` + `OPEN_POSITION`.
- Sorting: `OPEN_ORDER` trước, rồi mới `OPEN_POSITION`.
- Time anchor: ưu tiên `resolve/end time`, fallback `game start time`.
- Horizon filter: cấu hình trong GUI, mặc định `24h`.
- Maker repricing: timeout cấu hình trong GUI, mặc định `60s`.
- Giá maker: ưu tiên `best bid/ask`, fallback `midpoint`.
- Mỗi lần repost: lệch tối đa `2-3 ticks`.
- GUI refresh dữ liệu live: mặc định `5s`.
- Khi API lỗi: giữ snapshot gần nhất và gắn trạng thái `stale/error`.

## Tasks
- [x] **Task 1: Mở rộng GUI config cho live trading policy**
  Files: `src/gui/models/config_store.py`, `src/gui/models/control_proxy.py`, `src/config.py`, `.env.example`
  Add các key mới: `sports_max_horizon_hours`, `live_orders_refresh_sec`, `maker_repost_timeout_sec`, `maker_reprice_ticks`.
  Verify: giá trị mới được lưu trong `control_config.yaml`, restart app vẫn load lại đúng.

- [x] **Task 2: Thêm control UI cho các tham số mới**
  Files: `src/gui/panels/control.py`
  Add input/combo phù hợp trong khu vực live control để user chỉnh horizon, refresh interval, repost timeout, tick offset ngay trên GUI.
  Verify: đổi giá trị trên GUI cập nhật `settings` runtime và summary panel phản ánh đúng.

- [x] **Task 3: Tạo lớp hợp nhất live exposure cho GUI**
  Files: `src/gui/models/live_exposure_view.py` (mới), `src/gui/models/open_orders_fetcher.py`
  Implement adapter chuẩn hóa `OPEN_ORDER` + `OPEN_POSITION` về cùng shape render, có `row_type`, `sort_priority`, `is_stale`, `last_error`, `last_success_at`.
  Verify: input giả lập gồm cả orders và positions cho output đã sort đúng với `OPEN_ORDER` lên trước.

- [x] **Task 4: Wire live open orders vào luồng polling chính**
  Files: `src/gui/__main__.py`, `src/gui/poller.py`
  Inject `OpenOrdersFetcher` vào poller hoặc service hợp nhất để `DATA_UPDATED` mang thêm `live_exposure_rows` và trạng thái fetch.
  Verify: live mode poll mỗi `5s`, lỗi API không làm poller chết và payload vẫn giữ snapshot cũ.

- [x] **Task 5: Đổi bảng chính từ positions-only sang unified live table**
  Files: `src/gui/panels/control.py`
  Render chung `OPEN_ORDER` và `OPEN_POSITION` trong bảng chính, có cột phân loại rõ `Type/State`, và ưu tiên hiển thị order live phía trên.
  Verify: khi có order treo thật trên sàn nhưng chưa fill, GUI chính hiển thị được hàng `OPEN_ORDER` mà không cần mở popup riêng.

- [x] **Task 6: Thêm short-horizon market filter cho live runtime**
  Files: `src/ingestion/polymarket_client.py`, `src/live_trading/runtime.py`
  Áp dụng filter theo `resolve/end time`, fallback `game start time`, chỉ giữ market nằm trong horizon cấu hình từ GUI.
  Verify: market dài hạn kiểu futures/tournament xa bị loại; log nêu rõ số market bị loại bởi horizon filter.

- [x] **Task 7: Nâng quote resolver thành top-of-book resolver**
  Files: `src/execution/quote_resolver.py`, `src/execution/trade_executor.py`
  Trả về đủ metadata để maker pricing dùng được: `best_bid`, `best_ask`, `midpoint`, `tick_size`, `price_source`.
  Verify: với cả side `YES/NO`, giá anchor được tính nhất quán và fallback sang `midpoint` chỉ khi thiếu top-of-book.

- [x] **Task 8: Thêm maker execution lifecycle với cancel/repost**
  Files: `src/execution/maker_execution_manager.py` (mới), `src/execution/trade_executor.py`, `src/live_trading/runtime.py`, `src/gui/models/open_orders_fetcher.py`
  Post order theo kiểu maker, theo dõi timeout, hủy lệnh chưa khớp sau `maker_repost_timeout_sec`, rồi tính lại giá mới trong biên `2-3 ticks`.
  Verify: trong dry-run/unit test có thể thấy flow `place -> wait -> cancel -> repost`; trong live path không dùng lại midpoint làm giá mặc định khi có best bid/ask.

- [x] **Task 9: Bổ sung test cho config, merge view, horizon filter và maker repricing**
  Files: `tests/gui/...`, `tests/live_trading/...`, `tests/execution/...`
  Add unit tests cho persistence config, sort `OPEN_ORDER` trước `OPEN_POSITION`, stale snapshot handling, market horizon filtering, và quote/repost policy.
  Verify: test mới fail khi bỏ logic mới và pass sau khi implement.

- [ ] **Task 10: Manual verification trên live mode với stake nhỏ**
  Files: không giới hạn; dùng app runtime thực tế
  Chạy `main.py` live, đặt một maker order nhỏ, quan sát GUI chính, xác nhận market dài hạn bị loại và order không khớp sẽ được reprice sau timeout.
  Verify: có bằng chứng log/UI cho đủ 3 mục tiêu chính trước khi đánh dấu done toàn bộ plan.

## Done When
- [x] GUI chính hiển thị đúng `OPEN_ORDER` live và `OPEN_POSITION` chung một bảng, `OPEN_ORDER` đứng trước.
- [x] Sports market dài hơn horizon cấu hình không còn được chọn ở live runtime.
- [x] Maker order không còn neo giá quá xa; có timeout `cancel + repost` hoạt động theo config GUI.
- [x] Tất cả config mới chỉnh được từ GUI và persist qua restart.
- [ ] Có test tự động cho các logic mới và có một lượt manual verification live thành công.

## Notes
- Giữ popup `Open Orders` hiện có như công cụ phụ; bảng chính mới là bề mặt quan sát chuẩn.
- Không mở rộng scope sang `paper mode` ngoài phần phải giữ tương thích UI.
- Nếu `post_only` semantics của CLOB path hiện tại không ổn định, ưu tiên tách logic vào `MakerExecutionManager` thay vì nhồi vào `TradeExecutor`.
