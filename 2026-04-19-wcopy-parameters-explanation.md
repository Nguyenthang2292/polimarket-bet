# WCOPY Wallets - Giải thích các thông số

Tài liệu này tổng hợp đầy đủ phần giải thích cho các cột trong tab WCOPY (Wallets), dựa trên logic hiện tại trong code.

## 1) Score tính dựa trên gì?

Score được tính từ 5 thành phần đã chuẩn hóa về khoảng [0, 1], sau đó nhân trọng số và quy đổi sang thang 100:

- win_score: từ win_rate
- roi_score: từ roi_90d
- sharpe_score: từ sharpe_ratio
- consistency: độ đều đặn hoạt động theo thời gian
- diversity_score: độ đa dạng thị trường

Công thức:

Score = round(100 *(0.35* win_score + 0.25 *roi_score + 0.20* sharpe_score + 0.10 *consistency + 0.10* diversity_score), 2)

Chi tiết chuẩn hóa:

- win_score = clamp(win_rate, 0, 1)
- roi_score = clamp(roi_90d / 2.0, 0, 1)
- sharpe_score = clamp(sharpe_ratio / 3.0, 0, 1)
- consistency = clamp((total_trades / days_since_first / 2.0), 0, 1)
- diversity_score = clamp(market_diversity / 30.0, 0, 1)

Lưu ý quan trọng:

- Khi scanner nạp dữ liệu từ Dune, profile ban đầu có score = 0.0.
- Sau đó runtime sẽ gọi hàm rescore để tính lại score thật.

Nguồn code:

- src/btc_auto/wallet_copy/scorer.py
- src/btc_auto/wallet_copy/scanner.py
- src/btc_auto/wallet_copy/runtime.py

## 2) Thông số Tracked nghĩa là gì?

Tracked cho biết wallet có nằm trong danh sách được theo dõi để monitor vị thế mỗi hay không.

Wallet chỉ được đánh dấu tracked = TRUE khi đồng thời thỏa:

- Không bị disqualified
- Score >= min_score_to_track
- Nằm trong top track_top_n theo thứ tự score giảm dần

Nếu không thỏa, tracked = FALSE.

Giá trị config hiện tại trong control_config.yaml:

- track_top_n = 10
- min_score_to_track = 70.0

Nguồn code:

- src/btc_auto/wallet_copy/scorer.py
- src/btc_auto/wallet_copy/monitor.py
- src/btc_auto/wallet_copy/repository.py
- control_config.yaml

## 3) Thông số Disqualified nghĩa là gì?

Disqualified = TRUE nghĩa là wallet bị loại theo bộ rule chất lượng tối thiểu.

Các rule hiện tại:

- history_too_short: total_trades < 20
- inactive_30d: không hoạt động quá 30 ngày
- single_market: market_diversity < 3
- win_rate_too_low: win_rate < 0.55
- roi_negative: roi_90d < 0.0

Khi bị disqualified:

- score bị ép về 0.0
- tracked bị ép về FALSE
- disqualify_reason được gán bằng mã rule bị fail

Nguồn code:

- src/btc_auto/wallet_copy/scorer.py

## 4) Reason dựa vào đâu?

Trong bảng Wallets, cột reason hiển thị từ trường disqualify_reason.

Cách sinh reason:

- Hệ thống duyệt DISQUALIFY_RULES theo đúng thứ tự khai báo.
- Rule đầu tiên fail sẽ được chọn làm reason.
- Nếu không bị disqualified thì reason là chuỗi rỗng.

Vì vậy reason trong UI hiện tại là mã kỹ thuật (vd: history_too_short), chưa phải câu mô tả thân thiện.

Nguồn code:

- src/btc_auto/wallet_copy/scorer.py
- src/btc_auto/wallet_copy/repository.py
- src/gui/panels/wallet_copy_parts/wallet_copy_ui_mixin.py

## 5) Diễn giải để đọc cho từng reason code

Bảng mapping gợi ý hiển thị thân thiện cho người dùng:

- history_too_short: Lịch sử giao dịch chưa đủ (ít hơn 20 lệnh)
- inactive_30d: Vì không hoạt động quá 30 ngày gần đây
- single_market: Do đa dạng thị trường thấp (dưới 3 thị trường)
- win_rate_too_low: Tỉ lệ thắng thấp (dưới 55%)
- roi_negative: ROI 90 ngày đang âm

Gợi ý UX:

- Có thể bổ sung cột reason_label trong API/UI để hiển thị nhãn thân thiện.
- Vẫn giữ reason code để debug và truy vết hệ thống.

## 6) Ghi chú bổ sung về "reason" trên status bar

Ngoài cột reason của bảng Wallets, UI WCOPY còn có reason trong status bar runtime (RUNNING/STOPPED/ERROR/DISABLED | reason).

Reason này là thông điệp trạng thái runtime, khác hoàn toàn với disqualify_reason của từng wallet.

Nguồn code:

- src/gui/__main__.py
- src/gui/panels/wallet_copy_parts/wallet_copy_runtime_mixin.py
- src/gui/panels/wallet_copy_parts/wallet_copy_ui_mixin.py
