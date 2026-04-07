# TP Token Override Operator Notes

## Mục đích

Cho phép đặt mục tiêu TP riêng theo từng token_id ngay trong tab Take Profit Positions.

## Cách dùng nhanh

1. Mở tab Take Profit Positions.
2. Expand dòng position cần chỉnh.
3. Nhập giá trị ở TP Override %.
4. Bấm Set để áp dụng override ngay (scan cycle kế tiếp).
5. Bấm Clear để quay về global Target %.

## Dấu hiệu nhận biết

- Cột Threshold hiển thị giá trị effective.
- Nếu token đang dùng override, cột Threshold có nhãn OVERRIDE và màu cảnh báo đỏ.

## Hành vi runtime

- Override chỉ tồn tại trong session hiện tại.
- Restart app sẽ mất toàn bộ override.
- Khi position biến mất khỏi open positions, override của token đó tự động bị xóa.

## Validation

- Giá trị override hợp lệ: 0.1 đến 1000.0.
- Input không hợp lệ sẽ bị từ chối và ghi warning log.

## Lưu ý vận hành

- Global Target % vẫn là fallback mặc định cho token không có override.
- Có thể Set/Clear override kể cả khi engine đang chạy.
- Nếu service không sẵn sàng, panel sẽ ghi warning và không cập nhật lạc quan.
