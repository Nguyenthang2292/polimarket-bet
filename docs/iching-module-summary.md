# Tóm tắt Module `iching`

## Mục đích tổng quan

Module `iching` là hệ thống **tự động hóa bói Lục Hào** (I Ching / Kinh Dịch). Nó thực hiện toàn bộ quy trình từ sinh quẻ ngẫu nhiên → điền form web → chụp ảnh kết quả → trích xuất dữ liệu có cấu trúc bằng AI. Kết quả dự định được dùng làm tín hiệu bổ sung cho hệ thống betting trên Polymarket.

---

## Luồng xử lý chính (Pipeline)

```
1. Sinh chuỗi N/S ngẫu nhiên (18 ký tự)
        ↓
2. Nhóm thành 6 nhóm × 3 ký tự → phân tích từng vạch (liền/đứt/động)
        ↓
3. Vẽ ảnh hexagram (Pillow) → lưu vào images/
        ↓
4. Mở Chrome (Selenium) → điền form web bói quẻ → submit "Lập quẻ"
        ↓
5. Chờ trang load → chụp full-page screenshot
        ↓
6. Gửi ảnh lên Google Gemini API → prompt chuyên biệt → trả về JSON
        ↓
7. Parse + validate JSON → tạo IChingResult object → lưu .json
```

---

## Cấu trúc module

| Thư mục/File | Vai trò |
|---|---|
| `core/hexagram.py` | Sinh chuỗi N/S, phân tích vạch (liền/đứt/động) |
| `core/image_generator.py` | Vẽ ảnh hexagram bằng Pillow |
| `core/web_automation.py` | Selenium điền form, chụp screenshot, gọi extractor |
| `core/result_extractor.py` | Gọi Gemini API, parse JSON, đồng bộ hào động |
| `core/data_models.py` | Data models: `HaoInfo`, `IChingResult` |
| `predict/constants.py` | Âm/Dương, Ngũ hành, quan hệ Tương sinh/Tương khắc |
| `predict/dia_chi.py` | 12 Địa Chi + Lục hợp / Lục xung |
| `predict/thien_can.py` | 10 Thiên Can |
| `cli/main.py` | Entry point CLI |
| `utils/helpers.py` | UTF-8 stdout, font helper |

---

## Data Models

### `HaoInfo` — Thông tin một hào (1 trong 6 vạch)

| Field | Kiểu | Ý nghĩa |
|---|---|---|
| `hao` | `int` (1-6) | Số hào, đếm từ dưới lên |
| `luc_than` | `str` | Lục thân: Thế, Ứng, Phụ Mẫu, Tử Tôn, Thê Tài, Quan Quỷ, Huynh Đệ |
| `can_chi` | `str` | Can Chi (ví dụ: "Tý-Thủy") |
| `luc_thu` | `str?` | Lục thú (chỉ quẻ phải): Thanh Long, Chu Tước, ... |
| `is_dong` | `bool` | Hào động (vạch màu đỏ) |
| `phuc_than` | `str?` | Phục Thần (chỉ quẻ trái) |

### `IChingResult` — Kết quả một lần bói

| Field | Kiểu | Ý nghĩa |
|---|---|---|
| `nhat_than` | `str` | Nhật thần (ví dụ: "Sửu-Thổ") |
| `nguyet_lenh` | `str` | Nguyệt lệnh (ví dụ: "Tý-Thủy") |
| `que_trai` | `List[HaoInfo]` | Quẻ bản quái (trái), 6 hào |
| `que_phai` | `List[HaoInfo]` | Quẻ chi quái (phải), 6 hào |
| `the_vi_tri` | `int?` (1-6) | Vị trí hào Thế |
| `ung_vi_tri` | `int?` (1-6) | Vị trí hào Ứng |
| `tk_vi_tri` | `List[int]?` | Vị trí các hào T.K |

---

## Knowledge Base — Hệ thống Can Chi

### Ngũ hành (Five Elements)
- **5 hành**: Kim, Mộc, Thủy, Hỏa, Thổ
- **Tương sinh**: Thủy→Mộc→Hỏa→Thổ→Kim→Thủy (vòng tròn)
- **Tương khắc**: Thủy khắc Hỏa, Hỏa khắc Kim, Kim khắc Mộc, Mộc khắc Thổ, Thổ khắc Thủy
- Mỗi hành có `WU_HANG_TUONG_SINH` (sinh ra gì) và `WU_HANG_BI_KHAC` (bị gì khắc)

### 12 Địa Chi (`DiaChi`)
Tý, Sửu, Dần, Mão, Thìn, Tỵ, Ngọ, Mùi, Thân, Dậu, Tuất, Hợi — mỗi chi có:
- Âm/Dương và Ngũ hành
- **Lục hợp**: 6 cặp có lợi (ví dụ: Tý-Sửu, Dần-Hợi, ...)
- **Lục xung**: 6 cặp xung khắc (ví dụ: Tý-Ngọ, Sửu-Mùi, ...)
- Method `calculate_score(chi_list)`: tính điểm tổng hợp (+1/cặp hợp, -1/cặp xung)

### 10 Thiên Can (`ThienCan`)
Giáp, Ất, Bính, Đinh, Mậu, Kỷ, Canh, Tân, Nhâm, Quý — mỗi can có Âm/Dương và Ngũ hành.

---

## Logic trích xuất kết quả (Gemini AI)

`IChingResultExtractor` gửi prompt tiếng Việt chi tiết đến Gemini để đọc bảng từ screenshot:
1. Xác định Nhật thần, Nguyệt lệnh
2. Đọc quẻ trái (Lục thân, Can Chi, Phục Thần, hào động)
3. Đọc quẻ phải (Lục thú)
4. **Đồng bộ hào động**: nếu Gemini trả về không nhất quán giữa quẻ trái/phải, tự động sync lấy quẻ trái làm chuẩn
5. Validate toàn bộ: số hào hợp lệ 1-6, không trùng lặp, Thế ≠ Ứng

---

## Các điểm kỹ thuật đáng chú ý

- **Sinh quẻ**: chuỗi N/S 18 ký tự → nhóm 3 → 4 pattern xác định loại vạch:
  - `SSS` → vạch liền + đỏ (hào động Dương)
  - `NNN` → vạch đứt + đỏ (hào động Âm)
  - `{NNS, SNN, NSN}` → vạch liền bình thường
  - `{NSS, SSN, SNS}` → vạch đứt bình thường
- **Selenium**: hỗ trợ cả `webdriver-manager` và Chrome mặc định; có fallback JavaScript click
- **IChingResult** dùng `frozen=True` dataclass nhưng `_sync_hao_dong` dùng `object.__setattr__` để bypass (đây là workaround có chủ ý)
- Kết quả lưu cả `.png` (screenshot) và `.json` (dữ liệu trích xuất) có timestamp
