# Small PDF

Ứng dụng desktop Tkinter để xử lý PDF nhanh trên Windows.

## Chức năng

- Cắt PDF theo khoảng trang.
- Chuyển PDF sang Markdown bằng chế độ Local (marker trên máy).
- Chuyển PDF sang Markdown bằng chế độ AWS SageMaker (opt-in, zero idle cost).
- Chuyển EPUB sang PDF bằng Playwright Chromium.

## Cài đặt

```powershell
pip install -e .[pdf]
```

Chạy lệnh trên tại thư mục gốc của project để dùng dependency tập trung từ `pyproject.toml` chính.
Nếu chưa có Chromium cho Playwright, chạy thêm:

```powershell
python -m playwright install chromium
```

## Cấu hình AWS (tuỳ chọn)

Tạo file `small_pdf_helpers/aws/aws_config.json`:

```json
{
  "aws_region": "ap-southeast-1",
  "s3_bucket": "pdf-converter-jobs",
  "ecr_image_uri": "xxxx.dkr.ecr.ap-southeast-1.amazonaws.com/pdf-converter:latest",
  "sagemaker_role_arn": "arn:aws:iam::xxxx:role/SageMakerRole",
  "instance_type": "ml.g4dn.xlarge"
}
```

Cấu hình credentials local bằng:

```powershell
aws configure
```

## Chạy ứng dụng

```powershell
python main.py
```
