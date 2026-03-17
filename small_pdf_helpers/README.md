# Small PDF

Ứng dụng desktop Tkinter để xử lý PDF nhanh trên Windows.

## Chức năng

- Cắt PDF theo khoảng trang.
- Chuyển PDF sang Markdown thuần văn bản theo từng trang.
- Tự động OCR trang scan nếu máy đã cài Tesseract.

## Cài đặt

```powershell
pip install -e .[pdf]
```

Chạy lệnh trên tại thư mục gốc của project để dùng dependency tập trung từ `pyproject.toml` chính.

Để xử lý PDF scan, cần cài thêm Tesseract OCR và language data `vie` + `eng`, đồng thời bảo đảm lệnh `tesseract` chạy được trong `PATH`.

## Chạy ứng dụng

```powershell
python main.py
```
