# Tóm tắt Module `src/iching`

## Mục đích tổng quan

Module `src/iching` là hệ thống **tự động hóa bói Lục Hào** (I Ching / Kinh Dịch). Nó thực hiện toàn bộ quy trình từ sinh quẻ ngẫu nhiên → điền form web (Playwright) → phân tích kết quả từ DOM HTML → trả về dữ liệu có cấu trúc. Kết quả dùng làm tín hiệu bổ sung cho hệ thống betting trên Polymarket.

---

## Luồng xử lý chính (Pipeline)

```
1. Sinh chuỗi N/S ngẫu nhiên (18 ký tự)
        ↓
2. Nhóm thành 6 nhóm × 3 ký tự → phân tích từng vạch (liền/đứt/động)
        ↓
3. [Tuỳ chọn] Vẽ ảnh hexagram (Pillow) → lưu vào images/
        ↓
4. Mở Chromium headless (Playwright) → điền form web bói quẻ → submit "Lập quẻ"
        ↓
5. Chờ div.ketqualapque → lấy HTML trang
        ↓
6a. [Primary] IChingDomParser đọc table.tbl-lap-que → tạo IChingResult
        ↓  (nếu site render ảnh thay vì bảng HTML)
6b. [Fallback] Tải ảnh kết quả → gửi lên Gemini API → parse JSON → IChingResult
        ↓
7. In JSON ra stdout / lưu .json
```

> **Thay đổi quan trọng so với phiên bản cũ:**
>
> - Selenium → **Playwright** (async, headless Chromium)
> - Gemini AI **không còn là đường chính** — chỉ là fallback khi site render ảnh thay bảng HTML
> - Thêm `IChingDomParser` (BeautifulSoup) để parse trực tiếp từ DOM

---

## Cấu trúc module

| File | Vai trò |
|---|---|
| `_config.py` | Tất cả constants: URL, kích thước ảnh, timing, font paths |
| `_logging.py` | Logging helpers (`log_info`, `log_success`, `log_warn`, `log_error`) |
| `core/hexagram.py` | Sinh chuỗi N/S, phân tích vạch (liền/đứt/động) |
| `core/data_models.py` | Data models: `HaoInfo`, `IChingResult` (frozen dataclass + validation) |
| `core/playwright_automation.py` | **Client chính**: Playwright điền form, lấy HTML, gọi parser/fallback |
| `core/dom_parser.py` | **Parser chính**: BeautifulSoup parse `table.tbl-lap-que` từ HTML |
| `core/image_generator.py` | Vẽ ảnh hexagram bằng Pillow (tuỳ chọn) |
| `core/result_extractor.py` | Legacy: Gọi Gemini API, parse JSON từ screenshot (chỉ dùng khi fallback) |
| `core/web_automation.py` | Legacy: Selenium điền form (không còn dùng trong pipeline chính) |
| `predict/constants.py` | Âm/Dương, Ngũ hành, quan hệ Tương sinh/Tương khắc |
| `predict/dia_chi.py` | 12 Địa Chi + Lục hợp / Lục xung |
| `predict/thien_can.py` | 10 Thiên Can |
| `cli/main.py` | Entry point CLI (async, Playwright) |
| `utils/helpers.py` | UTF-8 stdout, font helper |

---

## Data Models

### `HaoInfo` — Thông tin một hào (1 trong 6 vạch)

| Field | Kiểu | Ý nghĩa |
|---|---|---|
| `hao` | `int` (1-6) | Số hào, đếm từ dưới lên |
| `luc_than` | `str` | Lục Thân: Thế, Ứng, Phụ Mẫu, Tử Tôn, Thê Tài, Quan Quỷ, Huynh Đệ |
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

`IChingResult` là `frozen=True` dataclass với `__post_init__` validate đầy đủ (range 1-6, không trùng lặp, string không rỗng). Có `to_dict()` / `from_dict()` để serialize/deserialize JSON.

---

## DOM Parser (`IChingDomParser`)

Parser chính dùng BeautifulSoup để đọc `div.ketqualapque > table.tbl-lap-que`:

- **Bảng trái** (`tables[0]`): hào số, marker (Thế/Ứng), Lục Thân, Can Chi, Phục Thần, T.K, hào động
- **Bảng phải** (`tables[1]`): Lục Thân, Can Chi, Lục thú
- **Đồng bộ hào động**: quẻ phải nhận `is_dong` từ quẻ trái theo số hào
- **Phát hiện site render ảnh**: nếu không có `table.tbl-lap-que` nhưng có `img[src*='/quedich/']` → raise `ValueError("image-only")` để trigger fallback

---

## Playwright Client (`PlaywrightIChingClient`)

```python
client = PlaywrightIChingClient(
    url=ICHING_URL,           # https://simkinhdich.com/boi-dich/luc-hao
    timeout_ms=20_000,
    enable_legacy_image_fallback=True,  # bật/tắt fallback Gemini
)
result = await client.fetch_result(line_info)  # line_info: List[{is_solid, is_red}]
```

Flow nội bộ:

1. `page.goto(url)` → tick `#IsTietKhi` nếu có
2. Loop 6 hào: `select_option(#HaoN, "1"/"0")` + `check(#HaoDongN)` nếu động
3. `click([name='submitsearch'])` → `wait_for_selector(div.ketqualapque)`
4. Lấy `page.content()` → `IChingDomParser.parse(html)`
5. Nếu lỗi "image-only" và fallback bật → tải ảnh, chạy `IChingResultExtractor`

---

## Fallback Gemini (`IChingResultExtractor`)

Chỉ kích hoạt khi site trả về ảnh thay vì bảng HTML. Yêu cầu env `GEMINI_TEXT_API_KEY`.

1. Lấy URL ảnh từ `div.ketqualapque img[src]`
2. Tải ảnh về temp file
3. Gửi lên Gemini API với prompt tiếng Việt → nhận JSON
4. Parse + validate → `IChingResult`

---

## Knowledge Base — Hệ thống Can Chi

### Ngũ hành (Five Elements)

- **5 hành**: Kim, Mộc, Thủy, Hỏa, Thổ
- **Tương sinh**: Thủy→Mộc→Hỏa→Thổ→Kim→Thủy (vòng tròn)
- **Tương khắc**: Thủy khắc Hỏa, Hỏa khắc Kim, Kim khắc Mộc, Mộc khắc Thổ, Thổ khắc Thủy

### 12 Địa Chi (`DiaChi`)

Tý, Sửu, Dần, Mão, Thìn, Tỵ, Ngọ, Mùi, Thân, Dậu, Tuất, Hợi — mỗi chi có:

- Âm/Dương và Ngũ hành
- **Lục hợp**: 6 cặp có lợi (Tý-Sửu, Dần-Hợi, Mão-Tuất, Thìn-Dậu, Tỵ-Thân, Ngọ-Mùi)
- **Lục xung**: 6 cặp xung khắc (Tý-Ngọ, Sửu-Mùi, Dần-Thân, Mão-Dậu, Thìn-Tuất, Tỵ-Hợi)
- Method `calculate_score(chi_list)`: +1/cặp hợp, -1/cặp xung

### 10 Thiên Can (`ThienCan`)

Giáp, Ất, Bính, Đinh, Mậu, Kỷ, Canh, Tân, Nhâm, Quý — mỗi can có Âm/Dương và Ngũ hành.

---

## CLI

```bash
# Chạy một lần bói, in JSON ra stdout
python -m src.iching.cli.main

# Tắt fallback Gemini
python -m src.iching.cli.main --no-fallback
```

---

## Các điểm kỹ thuật đáng chú ý

- **Sinh quẻ**: chuỗi N/S 18 ký tự → nhóm 3 → 4 pattern xác định loại vạch:
  - `SSS` → vạch liền + đỏ (hào động Dương)
  - `NNN` → vạch đứt + đỏ (hào động Âm)
  - `{NNS, SNN, NSN}` → vạch liền bình thường
  - `{NSS, SSN, SNS}` → vạch đứt bình thường
- **DOM parser** dùng inferred hao number (đếm ngược từ `len(rows)`) khi cột số hào bị thiếu
- **Hào động detection**: kiểm tra class (`haodong`, `dong`, `red`) và inline style `color: red` trên row và các cell con
- **`IChingResult` frozen** + `__post_init__` validate nghiêm ngặt — không dùng `object.__setattr__` workaround như phiên bản cũ
- **`_config.py`** tập trung tất cả constants thay vì rải rác trong code
- Playwright client nhận `_page` inject để test không cần launch browser thật
