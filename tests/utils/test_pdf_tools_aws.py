from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import MagicMock, patch

from src.utils.pdf_tools_aws import (
    AwsJobCancelledError,
    AwsPdfConfig,
    _repair_with_gemini,
    convert_pdf_to_markdown_aws,
    load_aws_pdf_config,
)


class _FakeS3Client:
    def __init__(self, markdown_text: str = "# ok") -> None:
        self.markdown_text = markdown_text
        self.deleted: list[tuple[str, str]] = []
        self.uploaded: list[tuple[str, str, str]] = []
        self.downloaded: list[tuple[str, str, str]] = []

    def upload_file(self, filename: str, bucket: str, key: str) -> None:
        self.uploaded.append((filename, bucket, key))

    def head_object(self, Bucket: str, Key: str) -> dict[str, str]:
        return {"Bucket": Bucket, "Key": Key}

    def download_file(self, bucket: str, key: str, target: str) -> None:
        self.downloaded.append((bucket, key, target))
        Path(target).write_text(self.markdown_text, encoding="utf-8")

    def delete_object(self, Bucket: str, Key: str) -> None:
        self.deleted.append((Bucket, Key))

    def get_paginator(self, _name: str) -> object:
        raise AssertionError("Paginator should not be called when head_object succeeds")


class _FakeSageMakerClient:
    def __init__(self, statuses: list[str]) -> None:
        self.statuses = statuses
        self._index = 0
        self.created_jobs: list[str] = []
        self.stopped_jobs: list[str] = []

    def create_processing_job(self, **kwargs: object) -> None:
        name = str(kwargs["ProcessingJobName"])
        self.created_jobs.append(name)

    def describe_processing_job(self, ProcessingJobName: str) -> dict[str, str]:
        if self._index >= len(self.statuses):
            status = self.statuses[-1]
        else:
            status = self.statuses[self._index]
            self._index += 1
        return {"ProcessingJobStatus": status, "FailureReason": "failed"}

    def stop_processing_job(self, ProcessingJobName: str) -> None:
        self.stopped_jobs.append(ProcessingJobName)


class LoadConfigTests(unittest.TestCase):
    def test_load_config_missing_file_raises(self) -> None:
        with self.assertRaises(FileNotFoundError):
            load_aws_pdf_config(config_path="C:/nonexistent/aws_config.json")

    def test_load_config_missing_required_keys_raises(self) -> None:
        with TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "aws_config.json"
            config_path.write_text(json.dumps({"aws_region": "ap-southeast-1"}), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "Thiếu cấu hình"):
                load_aws_pdf_config(config_path=str(config_path))


class ConvertAwsTests(unittest.TestCase):
    def _write_config(self, path: Path) -> None:
        payload = {
            "aws_region": "ap-southeast-1",
            "s3_bucket": "pdf-converter-jobs",
            "ecr_image_uri": "000000000000.dkr.ecr.ap-southeast-1.amazonaws.com/pdf-converter:latest",
            "sagemaker_role_arn": "arn:aws:iam::000000000000:role/SageMakerRole",
            "instance_type": "ml.g4dn.xlarge",
        }
        path.write_text(json.dumps(payload), encoding="utf-8")

    def test_convert_pdf_to_markdown_aws_success(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_pdf = root / "sample.pdf"
            output_dir = root / "out"
            config_path = root / "aws_config.json"

            input_pdf.write_bytes(b"%PDF-1.4\n")
            output_dir.mkdir(parents=True, exist_ok=True)
            self._write_config(config_path)

            s3 = _FakeS3Client(markdown_text="# Title\n\nAWS OK")
            sm = _FakeSageMakerClient(statuses=["InProgress", "Completed"])
            status_messages: list[str] = []

            with patch("src.utils.pdf_tools_aws.boto3.client", side_effect=[s3, sm, MagicMock()]), patch(
                "src.utils.pdf_tools_aws.time.sleep", return_value=None
            ), patch("src.utils.pdf_tools_aws._repair_with_gemini"):
                output_path = convert_pdf_to_markdown_aws(
                    input_pdf=str(input_pdf),
                    output_dir=str(output_dir),
                    progress_callback=status_messages.append,
                    config_path=str(config_path),
                )

            result = Path(output_path)
            self.assertTrue(result.exists())
            self.assertIn("AWS OK", result.read_text(encoding="utf-8"))
            self.assertTrue(any("Đang tải file lên S3" in message for message in status_messages))
            self.assertTrue(any("Đang tải kết quả về" in message for message in status_messages))
            self.assertEqual(len(sm.created_jobs), 1)

    def test_convert_pdf_to_markdown_aws_cancelled(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_pdf = root / "sample.pdf"
            output_dir = root / "out"
            config_path = root / "aws_config.json"

            input_pdf.write_bytes(b"%PDF-1.4\n")
            output_dir.mkdir(parents=True, exist_ok=True)
            self._write_config(config_path)

            s3 = _FakeS3Client(markdown_text="# Title")
            sm = _FakeSageMakerClient(statuses=["InProgress", "InProgress"])
            cancel_event = Event()
            cancel_event.set()

            with patch("src.utils.pdf_tools_aws.boto3.client", side_effect=[s3, sm, MagicMock()]), patch(
                "src.utils.pdf_tools_aws.time.sleep", return_value=None
            ):
                with self.assertRaises(AwsJobCancelledError):
                    convert_pdf_to_markdown_aws(
                        input_pdf=str(input_pdf),
                        output_dir=str(output_dir),
                        cancel_event=cancel_event,
                        config_path=str(config_path),
                    )

            self.assertEqual(len(sm.stopped_jobs), 1)

    def test_convert_pdf_to_markdown_aws_calls_repair_step_after_download(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_pdf = root / "sample.pdf"
            output_dir = root / "out"
            config_path = root / "aws_config.json"

            input_pdf.write_bytes(b"%PDF-1.4\n")
            output_dir.mkdir(parents=True, exist_ok=True)
            self._write_config(config_path)

            s3 = _FakeS3Client(markdown_text="# Title\n\nAWS OK")
            sm = _FakeSageMakerClient(statuses=["Completed"])

            with patch("src.utils.pdf_tools_aws.boto3.client", side_effect=[s3, sm, MagicMock()]), patch(
                "src.utils.pdf_tools_aws.time.sleep", return_value=None
            ), patch("src.utils.pdf_tools_aws._repair_with_gemini") as repair_mock:
                output_path = convert_pdf_to_markdown_aws(
                    input_pdf=str(input_pdf),
                    output_dir=str(output_dir),
                    config_path=str(config_path),
                )

            repair_mock.assert_called_once()
            called_input_pdf, called_md_path, _called_progress = repair_mock.call_args.args
            self.assertEqual(Path(called_input_pdf), input_pdf.resolve())
            self.assertEqual(Path(called_md_path), Path(output_path))

    def test_repair_with_gemini_skips_when_api_key_missing(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_path = root / "sample.pdf"
            md_path = root / "sample.md"
            pdf_path.write_bytes(b"%PDF-1.4\n")
            md_path.write_text("# markdown", encoding="utf-8")
            messages: list[str] = []

            config = AwsPdfConfig(
                aws_region="ap-southeast-1",
                s3_bucket="pdf-converter-jobs",
                ecr_image_uri="example/image:latest",
                sagemaker_role_arn="arn:aws:iam::000000000000:role/SageMakerRole",
                instance_type="ml.g4dn.xlarge",
            )

            with patch.dict("src.utils.pdf_gemini_repair_runner.os.environ", {}, clear=True):
                _repair_with_gemini(
                    input_pdf=str(pdf_path),
                    md_path=md_path,
                    progress_callback=messages.append,
                )

            self.assertTrue(any("GEMINI_API_KEY" in message for message in messages))


if __name__ == "__main__":
    unittest.main()

