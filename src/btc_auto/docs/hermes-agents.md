Phần 1: Cài đặt Hermes thông qua Atomic

Tải và cài đặt Atomic:

Truy cập vào trang web atomicbot.ai và chọn Hermes agent từ trang chủ.

Bạn có thể tải ứng dụng Atomic về máy (kéo vào thư mục Applications nếu dùng Mac), hoặc chọn "Run in Cloud" ở góc phải màn hình để đăng nhập qua Google và chạy trực tiếp trên trình duyệt.

Kết nối mô hình ngôn ngữ (API):

Sau khi truy cập bảng điều khiển (dashboard) của Atomic, bạn cần cung cấp một API của mô hình AI để làm "đầu não" xử lý logic cho bot. Bạn có thể sử dụng Qwen API của mình cho hệ thống này, hoặc tự do khám phá thêm các lựa chọn API khác cũng được hỗ trợ rất tốt như Claude, Google AI hay OpenAI Codex.

Kết nối với Telegram Bot:

Trong giao diện Atomic, nhấn vào tab "Skills" ở góc dưới bên trái, sau đó chọn Telegram.

Mở ứng dụng Telegram, tìm @BotFather để tạo một bot mới. Sau khi tạo xong, copy mã API Token do BotFather cung cấp và dán vào Atomic để hoàn tất việc liên kết.

Phần 2: Thiết lập Logic Giao dịch trên Polymarket (Thị trường Crypto UP/DOWN)
Tác giả khuyến nghị không nên viết code từ đầu. Thay vào đó, hãy lấy các kho lưu trữ (repository) có sẵn trên GitHub (ví dụ: JLowo/gengar_polymarket_bot hoặc joicodev/polymarket-bot) và đưa prompt cho Hermes để nó tự tối ưu chiến lược. Trình tự ra lệnh (prompt) cho Hermes như sau:

Xây dựng logic: Cung cấp thông tin từ các repo GitHub nói trên để bot xây dựng logic giao dịch. Tác giả khuyên nên yêu cầu bot sử dụng công thức Quarter-Kelly để quản lý rủi ro tốt hơn.

Thiết lập ví: Hermes có các kỹ năng an toàn tích hợp sẵn. Hãy xác nhận với bot rằng bạn đã hiểu rõ rủi ro, sau đó yêu cầu nó tự tạo và quản lý một ví giao dịch.

Cập nhật hệ thống khớp lệnh: Ra lệnh cho bot cập nhật logic để sử dụng hệ thống CLOB2 mới nhất của Polymarket.

Cấu hình môi trường: Yêu cầu bot lưu trữ tất cả thông tin ví, cài đặt rủi ro và các thiết lập giao dịch trực tiếp vào file .env.

Thiết lập tài liệu: Ra lệnh cho bot tạo tài liệu giải thích cách cài đặt, cấu hình và chạy an toàn ở chế độ thử nghiệm (dry-run) hoặc chạy thật (live).

Kiểm thử (Testing): Yêu cầu bot chạy các bài kiểm tra toán học và API để chứng minh logic hoạt động đúng và ngăn ngừa lỗi hệ thống.

Xác minh (Verification): Yêu cầu bot xác nhận lại rằng toàn bộ mã nguồn đã biên dịch thành công và vượt qua các bài test trước khi chính thức đưa vào hoạt động.