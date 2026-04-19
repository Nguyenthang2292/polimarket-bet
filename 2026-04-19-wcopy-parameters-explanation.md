# WCOPY Wallets - Giải thích các thông số

Tài liệu này tổng hợp đầy đủ phần giải thích cho các cột trong tab WCOPY (Wallets), dựa trên logic hiện tại trong code.

## 1) Score tính dựa trên gì?

Score được tính từ 5 thành phần đã chuẩn hóa về khoảng [0, 1], sau đó nhân trọng số và quy đổi sang thang 100:

- win_score: từ win_rate
- roi_score: từ trung bình có trọng số roi_90d / roi_30d / roi_7d
- sharpe_score: từ sharpe_ratio
- consistency: độ đều đặn hoạt động theo thời gian
- diversity_score: độ đa dạng thị trường

Công thức:

Score = round(100 *(0.35* win_score + 0.25 *roi_score + 0.20* sharpe_score + 0.10 *consistency + 0.10* diversity_score), 2)

Chi tiết chuẩn hóa:

- win_score = clamp(win_rate, 0, 1)
- roi_combined = roi_90d * 0.5 + roi_30d * 0.3 + roi_7d * 0.2
- roi_score = clamp(roi_combined / 2.0, 0, 1)
- sharpe_score = clamp(sharpe_ratio / 3.0, 0, 1)
- consistency = clamp((total_trades / days_since_first / 2.0), 0, 1)
- diversity_score = clamp(market_diversity / 30.0, 0, 1)

Lý do dùng trọng số 50/30/20 cho roi:

- roi_90d (50%): phản ánh hiệu suất dài hạn ổn định
- roi_30d (30%): xu hướng trung hạn
- roi_7d (20%): tín hiệu ngắn hạn, biến động cao hơn nên trọng số thấp hơn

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

- track_top_n = 50
- min_score_to_track = 70.0

Nguồn code:

- src/btc_auto/wallet_copy/scorer.py
- src/btc_auto/wallet_copy/monitor.py
- src/btc_auto/wallet_copy/repository.py
- control_config.yaml

## 3) Thông số Disqualified nghĩa là gì?

Disqualified = TRUE nghĩa là wallet bị loại theo bộ rule chất lượng tối thiểu.

Các rule hiện tại (theo thứ tự kiểm tra, rule đầu tiên fail = reason):

- history_too_short: total_trades < 30
- inactive_30d: không hoạt động quá 30 ngày
- single_market: market_diversity < 5
- win_rate_too_low: win_rate < 0.55
- roi_negative_7d: roi_7d < 0.0 (tín hiệu ngắn hạn xấu — luôn loại)
- roi_negative_medium: roi_30d < 0.0 VÀ roi_90d < 0.0 (cả trung hạn lẫn dài hạn đều âm)

Ghi chú về logic roi_negative:

- roi_negative_7d được kiểm tra trước — nếu tuần gần nhất lỗ là tín hiệu đủ mạnh để loại ngay.
- roi_negative_medium yêu cầu CẢ HAI roi_30d VÀ roi_90d cùng âm. Nếu chỉ một trong hai âm thì wallet không bị loại bởi rule này.
- Một wallet có roi_90d âm nhưng roi_30d dương và roi_7d dương sẽ KHÔNG bị disqualified — đây là trường hợp phục hồi đang diễn ra.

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

| Reason code | Nhãn thân thiện |
|---|---|
| history_too_short | Lịch sử giao dịch chưa đủ (ít hơn 30 lệnh) |
| inactive_30d | Không hoạt động quá 30 ngày gần đây |
| single_market | Đa dạng thị trường thấp (dưới 5 thị trường) |
| win_rate_too_low | Tỉ lệ thắng thấp (dưới 55%) |
| roi_negative_7d | ROI 7 ngày gần nhất đang âm |
| roi_negative_medium | ROI trung hạn và dài hạn cùng âm (30d + 90d) |

Gợi ý UX:

- Có thể bổ sung cột reason_label trong API/UI để hiển thị nhãn thân thiện.
- Vẫn giữ reason code để debug và truy vết hệ thống.

## 6) Ghi chú bổ sung về "reason" trên status bar

Ngoài cột reason của bảng Wallets, UI WCOPY còn có reason trong status bar runtime (RUNNING/STOPPED/ERROR/DISABLED | reason).

Reason này là thông điệp trạng thái runtime, khác hoàn toàn với disqualify_reason của từng wallet:

- disqualify_reason (bảng Wallets): mã rule chất lượng của từng wallet, ví dụ roi_negative_7d
- status bar reason: thông điệp trạng thái hệ thống, ví dụ "Started by user" hoặc mô tả lỗi runtime

Nguồn code:

- src/gui/__main__.py
- src/gui/panels/wallet_copy_parts/wallet_copy_runtime_mixin.py
- src/gui/panels/wallet_copy_parts/wallet_copy_ui_mixin.py
