# Design: Gemini Vision — Tự động fix bảng quẻ trong Markdown

## Task Checklist (Execution Status)

✅ Task 1 - Create/complete GeminiVisionClient module
✅ Task 2 - Add pdf_hexagram_repair.py module with detection/replacement/repair logic
✅ Task 3 - Integrate Gemini repair into convert_pdf_to_markdown_aws in pdf_tools_aws.py
✅ Task 4 - Add dependency pdf2image>=1.17 in pyproject.toml

## Understanding Summary

- **Cái gì:** Post-processing bằng Gemini Vision, tích hợp vào `convert_pdf_to_markdown_aws()`, tự động chạy sau khi file `.md` được download từ S3
- **Tại sao:** Marker (SageMaker) không OCR được bảng quẻ Lục Hào — hexagram symbols bị tách thành ảnh, dữ liệu bảng bị vỡ ký tự
- **Cho ai:** User chạy tab "PDF → MD (AWS)" trong `SmallPdfApp`
- **Constraints:** `google-genai` đã có sẵn; `pdf2image` cần thêm dep + poppler binary trên Windows; GEMINI_API_KEY đã có trong `.env`
- **Non-goals:** Không xử lý ảnh minh họa thông thường; không thêm UI mới; không ảnh hưởng luồng Local (marker)

## Assumptions

1. `pdf2image` + `poppler` sẽ được cài thêm vào `pyproject.toml` và máy Windows
2. Một file PDF có ~10–20 trang chứa bảng quẻ
3. Sẽ tạo `GeminiVisionClient` mới kế thừa pattern của `GeminiTextClient` hiện có
4. Key Gemini dùng lại `GEMINI_API_KEY` trong `.env`, không thêm key mới
5. Marker đánh số trang 0-indexed trong tên ảnh (`_page_0_` = trang 1 PDF); `pdf2image` dùng 1-indexed

---

## Architecture

### Files mới / sửa

```
src/utils/
├── pdf_tools_aws.py          ← sửa: thêm bước repair sau download_file()
├── gemini_vision_client.py   ← mới: GeminiVisionClient (image → Gemini → str)
└── pdf_hexagram_repair.py    ← mới: detection + replacement logic
```

### Luồng tổng thể trong `convert_pdf_to_markdown_aws()`

```
download .md từ S3
    ↓
validate md không rỗng
    ↓
_repair_with_gemini(input_pdf, md_path, config, progress_callback)   ← THÊM MỚI
    ↓
return md_path
```

---

## Chi tiết từng module

### 1. `gemini_vision_client.py`

```python
class GeminiVisionClient:
    def __init__(self, api_key: str, model: str = "gemini-3.1-pro-preview"):
        self._client = genai.Client(api_key=api_key)
        self.model = model

    def extract_hexagram_table(self, image: PIL.Image.Image) -> str:
        """Gửi ảnh trang PDF → trả Markdown block đã fix.
        Trả 'NO_HEXAGRAM_TABLE' nếu trang không có bảng quẻ."""
```

**Prompt:**
```
Ảnh này là một trang sách tiếng Việt về Lục Hào (kinh dịch).
Nếu trang có bảng quẻ, hãy trích xuất và trả về Markdown theo format sau:

1. Tên quẻ chính và biến quẻ dạng heading
2. Hexagram symbols: mỗi vạch dương = ━━━━━━, vạch âm = ━━  ━━ (6 vạch, từ trên xuống)
3. Bảng dữ liệu đầy đủ với các cột:
   Hào | T/Ư | Lục Thân | Chi | Phục | TK | Lục Thân | Chi | TK | Lục Thủ | Hào
4. Dòng TUẦN KHÔNG nếu có

Nếu trang KHÔNG có bảng quẻ, trả về chuỗi: NO_HEXAGRAM_TABLE
Chỉ trả về Markdown, không giải thích thêm.
```

---

### 2. `pdf_hexagram_repair.py`

#### Detection — `detect_pages_to_repair(md_text) -> set[int]`

Hai signal:

**Signal 1 — Image reference:**
```python
IMAGE_REF_RE = re.compile(r"!\[.*?\]\(_page_(\d+)_Picture_\d+\.\w+\)")
# Trả về page_idx (0-indexed từ marker)
```

**Signal 2 — Broken table:**
```python
BROKEN_TABLE_RE = re.compile(r"\|[^\n]*\*{4,}[^\n]*\|")
# Tìm bảng có chuỗi **** → lấy image ref gần nhất phía trên
```

Output: `set[int]` page numbers (0-indexed, từ marker).

#### Replacement — `replace_page_block(md_text, page_idx, gemini_md) -> str`

```
1. Anchor bắt đầu: image ref đầu tiên của page_idx
   → fallback: broken table gần nhất sau heading quẻ
2. Anchor kết thúc: image ref của trang tiếp theo HOẶC blank line đôi
   → lấy vị trí nào đến trước
3. Thay đoạn [start:end] bằng gemini_md
4. Nếu gemini_md == "NO_HEXAGRAM_TABLE" → bỏ qua
```

#### Entry point — `repair_hexagram_tables(md_path, pdf_path, client, progress_cb)`

```python
pages_0idx = detect_pages_to_repair(md_text)   # 0-indexed
pages_1idx = {p + 1 for p in pages_0idx}       # convert cho pdf2image

images = pdf2image.convert_from_path(
    pdf_path,
    dpi=200,
    first_page=min(pages_1idx),
    last_page=max(pages_1idx),
)

for page_1idx in sorted(pages_1idx):
    page_0idx = page_1idx - 1
    image = images[page_1idx - min(pages_1idx)]
    try:
        gemini_md = client.extract_hexagram_table(image)
        md_text = replace_page_block(md_text, page_0idx, gemini_md)
    except Exception:
        md_text = insert_fail_comment(md_text, page_0idx, page_1idx)

md_path.write_text(md_text, encoding="utf-8")
```

---

### 3. `pdf_tools_aws.py` — thêm `_repair_with_gemini()`

```python
def _repair_with_gemini(
    input_pdf: str,
    md_path: Path,
    config: AwsPdfConfig,
    progress_callback: AwsProgressCallback | None,
) -> None:
    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        _emit_status(progress_callback, "Bỏ qua Gemini fix: thiếu GEMINI_API_KEY.")
        return
    try:
        from src.utils.gemini_vision_client import GeminiVisionClient
        from src.utils.pdf_hexagram_repair import repair_hexagram_tables
        client = GeminiVisionClient(api_key=api_key)
        repair_hexagram_tables(
            md_path=md_path,
            pdf_path=Path(input_pdf),
            client=client,
            progress_cb=lambda msg: _emit_status(progress_callback, msg),
        )
    except Exception as error:
        _emit_status(progress_callback, f"Gemini fix thất bại (bỏ qua): {error}")
```

**Gọi trong `convert_pdf_to_markdown_aws()` sau khi validate MD:**
```python
if not output_path.read_text(encoding="utf-8").strip():
    raise RuntimeError("Không trích xuất được text từ PDF.")

_emit_status(progress_callback, "Đang fix bảng quẻ bằng Gemini...")
_repair_with_gemini(str(input_path), output_path, config, progress_callback)
```

---

### 4. `pyproject.toml`

```toml
dependencies = [
    ...
    "pdf2image>=1.17",
]
```

> **Windows:** Cần download `poppler` binary và thêm vào PATH,
> hoặc pass `poppler_path=` vào `convert_from_path()`.

---

## Error Handling

| Tình huống | Hành vi |
|---|---|
| `GEMINI_API_KEY` không có | Log + bỏ qua toàn bộ repair step |
| Gemini fail trên một trang | Giữ nguyên MD gốc + chèn `<!-- GEMINI_FIX_FAILED: page X -->` |
| Gemini fail toàn bộ module | Log + trả về MD gốc từ marker (không throw) |
| Không detect được trang nào | Trả về MD gốc không thay đổi |
| `NO_HEXAGRAM_TABLE` từ Gemini | Bỏ qua trang đó, không thay thế |

---

## Decision Log

| # | Quyết định | Alternatives | Lý do chọn |
|---|---|---|---|
| 1 | Hexagram → Unicode `━━━━━━` / `━━  ━━` | Ảnh, text mô tả, bỏ qua | Searchable, copy-paste được, không phụ thuộc ảnh |
| 2 | Tích hợp vào luồng AWS | Tab riêng, post-process độc lập | UX liền mạch, user không cần thao tác thêm |
| 3 | Double-signal detection (ảnh + bảng vỡ) | Page-level only, full scan | Bắt được cả ảnh lẫn bảng vỡ không có image ref |
| 4 | `pdf2image` | `pymupdf`, `pypdfium2` | User preference |
| 5 | `GEMINI_API_KEY` từ `.env` | `aws_config.json`, UI input | Đã có sẵn trong project |
| 6 | Fail per-page → `<!-- GEMINI_FIX_FAILED -->` | Throw exception, im lặng | Dễ debug, không mất output marker |
| 7 | Gemini repair là best-effort (wrap try/except) | Fail hard | Bảo vệ flow chính |
| 8 | Ưu tiên `gemini-3.1-pro-preview`, fallback `gemini-3.1-flash-image-preview` | `gemini-pro`, `gemini-1.5-pro` | Dùng model đọc ảnh mới nhất đã verify gọi được qua API với key hiện tại |
