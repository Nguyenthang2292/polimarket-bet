# Todo sửa lỗi timeout Grok Web

Ngày: 2026-05-07

## Bối cảnh

Telegram production đã báo:

```text
Event: enrichment.web_client_action_required
Market: 2138755
Error: Grok web client failed: timed out after 150.0s. Action: refresh Grok login on the Europe EC2 via noVNC, or change the headless provider config and redeploy. Automatic API/Serp fallback is disabled for live web-client failures.
```

Điều tra cho thấy profile Grok trên EC2 Europe vẫn đang đăng nhập. Việc tái hiện trực tiếp trên EC2 với đúng profile Grok đó, đúng market `2138755`, đúng live fallback prompt, và cùng timeout 150 giây đã trả kết quả thành công trong khoảng 46 giây.

Vì vậy, vấn đề hiện tại chưa được chứng minh là lỗi đăng nhập. Nhánh production đang ánh xạ lỗi timeout của Grok web thành thông báo operator chung `web_client_action_required`, và hiện tại thông báo này vẫn bảo operator refresh Grok login ngay cả khi lỗi gốc chỉ là timeout tạm thời.

## Mục tiêu

- Tách timeout Grok web tạm thời ra khỏi các lỗi auth, CAPTCHA và session-expired.
- Giữ các lỗi auth thật sự ở mức rõ ràng và có thể hành động được qua Telegram.
- Thêm đủ chẩn đoán để hiểu lần timeout tiếp theo mà không phải đoán qua nội dung Telegram.
- Khóa hành vi bằng các test tập trung trước khi triển khai.

## Việc cần làm

### 1. Tách timeout Grok Web khỏi thông điệp login/auth

Cập nhật luồng phân loại lỗi để các lỗi chỉ do timeout không sinh ra chỉ dẫn refresh login.

Các khu vực liên quan:

- `src/enrichment/data_gatherer.py`
- `src/live_trading/telegram_bridge.py`
- `src/enrichment/exceptions.py`

Hành vi mong đợi:

- `TimeoutError` hoặc `GrokTimeoutError`:
  - Tóm tắt Telegram phải nói Grok web client đã timeout.
  - Thông điệp không được nói "refresh Grok login" trừ khi có bằng chứng auth/CAPTCHA.
  - Hành động gợi ý nên là retry, xem diagnostics, hoặc tinh chỉnh timeout/chính sách circuit của provider.

- `GrokAuthError`, `GrokSessionExpiredError`, `GrokCaptchaError`:
  - Telegram vẫn phải nói rõ là cần operator can thiệp.
  - Thông điệp vẫn giữ hướng dẫn refresh login qua noVNC.

### 2. Thêm diagnostics cho các lần gọi Grok Web bị timeout

Khi một response Grok web bị timeout, cần chụp trạng thái browser trước khi ném exception cuối cùng.

Các trường nên có trong payload diagnostics:

- `market_id`
- `provider`
- `elapsed_sec`
- `timeout_sec`
- `page.url`
- `page.title`
- độ dài body text
- phần đuôi hoặc preview của body text
- số ký tự của prompt
- prompt đó có phải prompt trích xuất tín hiệu hay không
- đường dẫn screenshot, nếu chụp screenshot thành công

Định dạng file gợi ý:

```text
logs/grok_timeout_<market_id>_<timestamp>.json
logs/grok_timeout_<market_id>_<timestamp>.png
```

Việc triển khai phải tránh lộ bí mật. Không được ghi `.env`, cookies, API keys, private keys, hoặc toàn bộ browser storage state.

### 3. Cải thiện logging quanh bước chờ response Grok Web

Thêm structured logs với tần suất thấp ở các ranh giới của một request Grok web.

Các event hữu ích:

- `grok_web_client.request_started`
- `grok_web_client.prompt_submitted`
- `grok_web_client.response_detected`
- `grok_web_client.response_timeout`

Bao gồm:

- `market_id` khi có thể
- `prompt_chars`
- `response_chars`
- `elapsed_sec`
- `page_url`

Mặc định không log toàn bộ prompt. Nếu cần preview prompt thì phải ngắn và đã được làm sạch.

### 4. Thêm unit test cho phân loại Telegram/lỗi

Thêm test để khóa hành vi thông điệp operator mới.

Các trường hợp bắt buộc:

- Lỗi timeout không chứa wording refresh login/noVNC.
- Lỗi auth/session-expired có chứa wording refresh login/noVNC.
- Lỗi CAPTCHA có chứa wording cần operator can thiệp.
- Luồng forwarding hiện có của `enrichment.web_client_action_required` vẫn hoạt động.

File test có khả năng phù hợp:

```text
tests/live_trading/test_telegram_bridge.py
```

### 5. Thêm unit test cho timeout ở Grok fallback của DataGatherer

Thêm test cho `DataGatherer._try_grok_fallback`.

Các trường hợp bắt buộc:

- Grok timeout log `enrichment.grok_timeout`.
- Grok timeout không bị phân loại là auth/CAPTCHA.
- Ở chế độ live fail-fast, timeout vẫn ném `DataGatheringError` có kiểm soát, nhưng detail phải nói timeout thay vì login refresh.
- Lỗi auth/CAPTCHA vẫn kích hoạt hành vi cần operator can thiệp.

File test có khả năng phù hợp:

```text
tests/enrichment/test_data_gatherer.py
```

### 6. Quyết định chính sách runtime cho timeout tạm thời

Xem lại việc timeout có nên page operator ngay hay không.

Các lựa chọn:

- Giữ fail-fast, nhưng wording phải đúng với timeout.
- Mở một transient Grok circuit ngắn sau timeout, rồi skip/retry về sau mà không dùng wording refresh login.
- Cho phép skip suy giảm mà không báo lỗi Telegram khi auth vẫn bình thường.

Khuyến nghị triển khai đầu tiên:

- Giữ fail-fast để tránh thay đổi ngữ nghĩa rủi ro của trading.
- Chỉ đổi phân loại và diagnostics.
- Xem lại circuit policy sau khi thu thập được một hoặc hai payload diagnostics từ timeout.

### 7. Verify cục bộ

Chạy test tập trung:

```bash
pytest tests/enrichment/test_data_gatherer.py tests/live_trading/test_telegram_bridge.py
```

Nếu thời gian chạy test lớn, hãy chạy trước các test mới, rồi mới chạy toàn bộ file.

### 8. Verify trên EC2 trước khi deploy

Chạy tái hiện Grok trên EC2 Europe với market đã biết:

```text
Market: 2138755
Question: Game Handicap: T1.A (-1.5) vs Nongshim Esports Academy (+1.5)
Expected: Grok web trả về trong vòng 150s khi profile đang khỏe.
```

Cũng cần kiểm tra:

- Container production đang chạy.
- `USE_HEADLESS_GROK=true`.
- `USE_HEADLESS_GEMINI=false`.
- Không có log gần đây về `auth_failed`, `captcha_detected`, hoặc `cloudflare`.

### 9. Deploy toàn bộ pipeline

Dùng:

```text
src/live_trading/docs/runbook/agent-runbook-deploy.md
```

Các kiểm tra bắt buộc sau deploy:

- `docker ps` cho thấy `headless` đang up.
- Startup log có `live_headless_starting`.
- Grok web smoke pass.
- Gemini API smoke pass.
- Log không xuất hiện import errors, auth failures, CAPTCHA, hoặc regression mới trong phân loại timeout.

### 10. Giám sát sau deploy

Theo dõi Telegram và log EC2 để kiểm tra:

- Thông điệp timeout đã dùng wording riêng cho timeout.
- Thông điệp auth/CAPTCHA vẫn có hướng dẫn refresh qua noVNC.
- File diagnostic được ghi khi timeout xảy ra.
- Không có secret nào bị ghi vào log hoặc JSON diagnostics.

## Tiêu chí chấp nhận

- Các lỗi Grok web chỉ do timeout không còn yêu cầu operator refresh login nữa.
- Các lỗi auth/CAPTCHA/session-expired vẫn yêu cầu operator refresh Grok login qua noVNC.
- Một Grok web timeout sẽ tạo file diagnostic JSON và cố gắng chụp screenshot.
- Unit test bao phủ việc tách phân loại.
- Deploy trên EC2 pass các smoke check theo runbook.
