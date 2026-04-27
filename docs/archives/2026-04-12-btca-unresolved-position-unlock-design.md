# Thiết kế Mở khóa Vị thế Chưa Resolve trong BTCA

Ngày: 2026-04-12
Trạng thái: Thiết kế sẵn sàng bàn giao cho triển khai
Phạm vi: Hành vi runtime BTC Auto khi lệnh cũ đã hết hạn nhưng thị trường vẫn chưa resolve

## Tóm tắt Hiểu biết

- Runtime hiện tại duy trì khóa một vị thế active duy nhất và chặn vào lệnh mới khi còn active_position.
- Sau closes_at, nếu chưa có kết quả settlement, runtime ghi log "position awaiting resolution" rồi return.
- Hành vi này có thể kéo dài vô thời hạn khi resolve bị trễ, khiến bot bị khóa thực tế.
- Mục tiêu của người dùng là đảm bảo bot tiếp tục hoạt động, đồng thời vẫn giữ đúng đắn về settlement.
- Đây không chỉ là vấn đề UX/log, mà là vấn đề vòng đời trạng thái và vốn.
- Phi mục tiêu: không bỏ qua settlement thật hoặc làm mất PnL chưa resolve một cách âm thầm.

## Giả định

- Chiến lược mặc định được chọn: mở khóa có điều kiện sau thời gian chờ (grace timeout).
- Grace timeout mặc định: 60 giây sau closes_at.
- Chỉ được mở khóa nếu các kiểm tra an toàn đều đạt (định nghĩa bên dưới).
- Settlement trì hoãn vẫn phải được áp dụng sau đó cho các vị thế chưa resolve.
- Chính sách hiện tại "mỗi lần chỉ một active position" vẫn giữ nguyên cho luồng bình thường.

## Phi mục tiêu Tường minh

- Không thay đổi logic tạo tín hiệu.
- Không thay đổi công thức sizing lệnh.
- Không loại bỏ bước xác thực settlement.
- Không bắt buộc thao tác clear thủ công cho vận hành bình thường.

## Yêu cầu Phi chức năng

### Hiệu năng

- Vòng lặp chính phải giữ nhịp polling hiện tại.
- Logic reconciliation bổ sung phải giữ độ phức tạp O(n) theo unresolved queue.
- Mục tiêu overhead mỗi chu kỳ: dưới 50 ms khi unresolved queue <= 50 phần tử.

### Quy mô

- Unresolved queue dự kiến nhỏ (thường 0-5), nhưng thiết kế hỗ trợ an toàn tới 100.
- Dữ liệu phải bền vững qua restart tiến trình.

### Bảo mật / An toàn

- Không bao giờ áp dụng settlement hai lần.
- Không làm mất record unresolved trade khi mở khóa active slot.
- Lý do mở khóa và replay settlement phải truy vết/audit được.

### Độ tin cậy

- Bot phải tiếp tục scan/vào lệnh sau khi mở khóa theo grace timeout.
- Settlement bị trễ cuối cùng vẫn phải reconcile vốn khi có winner.

### Bảo trì

- Hành vi phải cấu hình được qua control config.
- Phát runtime event tường minh để quan sát và debug.

## Các Phương án Thiết kế

## Phương án A (Khóa cứng đến khi Resolve)

Giữ nguyên hành vi hiện tại, luôn chờ settlement xuất hiện.

Ưu điểm:

- Mô hình hạch toán đơn giản nhất.
- Không cần queue deferred.

Nhược điểm:

- Rủi ro bị khóa vĩnh viễn.
- Downtime vận hành khi resolve bị trễ.

Kết luận: loại.

## Phương án B (Mở khóa cứng rồi bỏ qua)

Clear active position sau timeout và không reconcile lệnh cũ nữa.

Ưu điểm:

- Duy trì liên tục nhanh nhất.

Nhược điểm:

- Mất tính đúng đắn về vốn.
- Trôi PnL và phát sinh rủi ro ẩn.

Kết luận: loại.

## Phương án C (Khuyến nghị) Mở khóa có điều kiện + Reconciliation trì hoãn

Sau grace timeout, mở khóa active slot với điều kiện an toàn, chuyển vị thế vào unresolved queue, tiếp tục giao dịch và reconcile sau.

Ưu điểm:

- Giữ được cả tính liên tục lẫn tính đúng đắn hạch toán.
- Vòng đời trạng thái tường minh, dễ quan sát.

Nhược điểm:

- Tăng độ phức tạp state machine.
- Cần cơ chế chống trùng (dedupe).

Kết luận: chấp nhận.

## Thiết kế Được chọn (Phương án C)

### Mô hình Trạng thái

Vòng đời active position hiện tại được mở rộng thêm nhánh deferred:

- ACTIVE_PENDING
- EXPIRED_WAIT_RESOLVE (sau closes_at, trước grace timeout)
- EXPIRED_UNLOCKED_UNRESOLVED (đã chuyển vào unresolved queue)
- RESOLVED_APPLIED (khi settlement xuất hiện và đã áp dụng)

### Trường Runtime mới

Lưu trong session state:

- unresolved_positions: danh sách record vị thế chưa resolve
- unresolved_version: int (phục vụ tương thích tiến hóa schema)

Mỗi unresolved record gồm:

- order_id
- market_id
- outcome
- amount_usdc
- entry_price
- closes_at
- unlocked_at
- unlock_reason
- settlement_applied (bool)
- settled_at
- pnl_usdc

### Khóa Config mới

- btc_auto_unresolved_unlock_enabled: bool (mặc định true)
- btc_auto_unresolved_grace_sec: int (mặc định 60)
- btc_auto_unresolved_max_queue: int (mặc định 100)

### Thay đổi Luồng Runtime

Trong tick cycle cho active_position:

1. Nếu now < closes_at: giữ hành vi pending hiện tại.
2. Nếu now >= closes_at:

- gọi get_position_result(position)
- nếu có pnl: giữ luồng settle hiện tại.
- nếu pnl là None:
  - nếu unlock bị tắt: giữ skip hiện tại.
  - nếu elapsed_since_close < grace: giữ skip hiện tại.
  - ngược lại chạy các kiểm tra an toàn để mở khóa.

Các kiểm tra an toàn khi mở khóa:

- active_position hợp lệ về cấu trúc.
- unresolved queue size < max queue.
- không có unresolved record trùng order_id.

Khi mở khóa:

- append unresolved record (settlement_applied=false)
- clear active_position
- phát runtime event: UNRESOLVED_UNLOCKED
- chu kỳ kế tiếp tiếp tục scan ứng viên như bình thường.

### Vòng Reconciliation trì hoãn

Ở mỗi tick (trước khi quyết định vào lệnh mới):

- duyệt unresolved_positions với settlement_applied=false
- gọi get_position_result(unresolved_position)
- nếu có pnl:
  - áp dụng session_manager.on_trade_result(pnl)
  - đánh dấu settlement_applied=true, settled_at=now, pnl_usdc=pnl
  - phát runtime event: UNRESOLVED_SETTLED
- giữ unresolved records để audit theo retention window (cleanup task tùy chọn).

### Quy tắc Hạch toán

- Chống trùng theo order_id khi áp dụng settlement.
- Mỗi unresolved trade chỉ áp dụng PnL đúng một lần.
- Recompute capital_current và pnl_pct bằng logic hiện có của session manager.

### Xử lý Lỗi

- Nếu gọi reconciliation lỗi, ghi warning và retry ở chu kỳ sau.
- Nếu persist unresolved queue lỗi, giữ queue trên memory và phát ERROR event.
- Nếu queue vượt max size, phát alert và giữ khóa cứng cho các vị thế unresolved phát sinh thêm.

### Khả năng Quan sát

Thêm loại log/event:

- UNRESOLVED_WAIT (vẫn còn trong grace)
- UNRESOLVED_UNLOCKED
- UNRESOLVED_RECONCILE_RETRY
- UNRESOLVED_SETTLED
- UNRESOLVED_QUEUE_OVERFLOW

Metrics:

- unresolved_queue_count
- unresolved_oldest_age_sec
- unresolved_settled_total
- unresolved_unlock_total

## Edge Cases

- Restart khi còn unresolved: queue được khôi phục từ session đã persist.
- Market resolve sau khi đã vào nhiều lệnh mới: PnL cũ vẫn chỉ áp dụng đúng một lần.
- Response settlement bị lặp: chặn bằng settlement_applied flag + dedupe order_id.
- Delayed PnL âm làm chạm SL/TP: cho phép và phải đi theo stop logic hiện tại.

## Chiến lược Kiểm thử

Unit tests:

- chỉ mở khóa sau grace timeout.
- unlock disabled thì vẫn khóa cứng.
- deferred settlement chỉ áp dụng một lần.
- unresolved record trùng bị bỏ qua.

Integration tests:

- timeline: entry -> close timeout -> unresolved unlock -> cho phép entry mới -> settlement cũ đến -> vốn được reconcile.
- recovery sau restart: unresolved queue sống qua restart và reconcile bình thường.

Regression tests:

- luồng settle bình thường cho active-position không bị thay đổi.
- khi market resolve nhanh thì hành vi không đổi.

## Rủi ro và Giảm thiểu

- Rủi ro: áp dụng PnL hai lần.
Giảm thiểu: settlement_applied flag và dedupe order_id.

- Rủi ro: unresolved queue phình to.
Giảm thiểu: max queue cap + overflow alert.

- Rủi ro: vận hành khó hiểu.
Giảm thiểu: event/log tường minh và hiển thị queue count trên UI status.

## Nhật ký Quyết định

1. Quyết định: không giữ khóa cứng vô hạn.

- Phương án thay thế: khóa cứng đến khi resolve.
- Lý do chọn: khóa cứng gây deadlock vận hành.

1. Quyết định: không bỏ unresolved positions sau mở khóa.

- Phương án thay thế: mở khóa cứng rồi bỏ qua.
- Lý do chọn: bảo toàn tính đúng đắn hạch toán.

1. Quyết định: dùng grace timeout trước khi mở khóa.

- Phương án thay thế: mở khóa ngay tại closes_at.
- Lý do chọn: tránh mở khóa quá sớm khi chỉ trễ resolve ngắn.

1. Quyết định: grace timeout mặc định 60 giây.

- Phương án thay thế: 5 hoặc 15 phút.
- Lý do chọn: cân bằng giữa độ trễ và an toàn.

1. Quyết định: deferred reconciliation chạy mỗi tick.

- Phương án thay thế: luồng riêng thread/service.
- Lý do chọn: thay đổi kiến trúc tối thiểu, rollout đơn giản hơn.

## Mức sẵn sàng Bàn giao Triển khai

Thiết kế đã sẵn sàng cho lập kế hoạch triển khai với phạm vi refactor thấp đến trung bình, tập trung vào:

- mở rộng persistence cho session state
- cập nhật tick flow trong btc_auto runtime
- thêm nhánh unresolved reconciliation
- bổ sung test và observability
