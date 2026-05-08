# Design Addendum: BTCA Auto-TP Realtime M5 Assurance (Option A)

**Date:** 2026-04-12  
**Status:** Validated in brainstorming, ready for implementation planning

---

## 1. Confirmed Scope

- Mục tiêu: đảm bảo Auto-TP theo kịp thị trường M5 biến động nhanh.
- SLA mục tiêu:
  - Mốc B (API ack nhận lệnh close): <= 1s.
  - Mốc C (khớp lệnh): <= 3s.
- Quy mô đồng thời: 1-5 vị thế mở.
- Phạm vi đóng vị thế: toàn bộ vị thế trong ví.
- Retry policy: retry vô hạn cho đến khi thành công.
- Fairness policy: round-robin, mỗi vòng thử 1 lần trên mỗi vị thế lỗi rồi chuyển vị thế khác.
- Quote policy: cho phép close dựa trên quote stale (ưu tiên tốc độ).
- Reliability policy: tự reconnect/retry trong 60s; quá ngưỡng phát cảnh báo lớn để operator xử lý.

## 2. Architecture (Option A)

Tách runtime thành 3 khối độc lập trong TP engine:

1. Trigger Scanner (fast lane):
   - Chu kỳ ngắn (mục tiêu 200-300ms).
   - Chỉ detect trigger và đẩy token vào hàng đợi.
   - Không thực hiện close trực tiếp để tránh block.

2. Close Scheduler (round-robin fairness):
   - Lập lịch token ở trạng thái pending theo vòng công bằng.
   - Mỗi vòng token chỉ được 1 attempt.
   - Token lỗi không được phép chặn token khác.

3. Execution Worker:
   - Gửi lệnh close, ghi mốc thời gian, cập nhật state token.
   - Quản lý retry vô hạn + backoff theo token.
   - Theo dõi recovery window 60s và phát alert khi vượt ngưỡng.

## 3. Token State Machine

- `IDLE` -> `TRIGGERED` -> `IN_FLIGHT` -> (`DONE` hoặc `RETRY_PENDING`).
- `RETRY_PENDING` -> `IN_FLIGHT` theo round-robin.
- `RETRY_PENDING` -> `DEGRADED_ALERTED` khi lỗi liên tục vượt 60s.
- `DEGRADED_ALERTED` vẫn tiếp tục retry nền (không dừng engine), nhưng có cờ cảnh báo để tránh silent failure.

## 4. Observability and SLA Measurement

Ghi timestamp bắt buộc theo từng token:

- `t_detected`: thời điểm trigger được detect.
- `t_submit_ack`: thời điểm API close trả ack.
- `t_first_fill`: thời điểm fill đầu tiên.
- `t_full_fill`: thời điểm full fill hoàn tất.

KPI bắt buộc:

- P50/P95/P99 cho latency detect->ack và detect->first_fill/full_fill.
- Tỷ lệ đạt SLA B và C theo cửa sổ 1m/5m/1h.
- Số token `RETRY_PENDING` và tuổi pending lớn nhất.
- Số sự kiện `DEGRADED_ALERTED`.
- Tỷ lệ trigger dùng quote stale.

## 5. Error Handling and Recovery

- Lỗi mạng/API tạm thời: chuyển token về `RETRY_PENDING`, không khóa toàn bộ scanner.
- Lỗi kéo dài: tự phục hồi trong cửa sổ 60s.
- Quá 60s: phát cảnh báo lớn cho operator, tiếp tục retry nền.
- Cơ chế idempotency cho close request theo `token_id + cycle_id` để tránh double-close khi có race.

## 6. Testing Strategy

- Unit tests:
  - chuyển trạng thái state machine,
  - fairness round-robin,
  - idempotency,
  - degrade/alert transition.
- Integration tests:
  - timeout,
  - reject,
  - partial fill,
  - stale quote,
  - reconnect trong và ngoài cửa sổ 60s.
- Load tests:
  - 1-5 vị thế trigger đồng thời,
  - đo P95/P99 cho SLA B và C.
- Release gates:
  - fail rollout nếu P95 vi phạm SLA trong môi trường kiểm thử chuẩn.

## 7. Decision Log

| # | Quyết định | Lý do |
|---|-----------|-------|
| D11 | Chọn Option A (Fast lane + Scheduler + Worker) | Cân bằng tốt nhất giữa SLA nghiêm ngặt và độ phức tạp |
| D12 | Dùng round-robin theo token | Tránh starvation khi 1 token lỗi kéo dài |
| D13 | Retry vô hạn nhưng alert sau 60s | Đảm bảo tiến trình close liên tục + có điểm can thiệp rõ ràng |
| D14 | Cho phép close với stale quote | Ưu tiên tốc độ theo yêu cầu vận hành M5 |
| D15 | Theo dõi cả first_fill và full_fill | Đo chất lượng thực thi thực tế, không che lỗi thanh khoản |
