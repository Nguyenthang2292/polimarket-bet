from __future__ import annotations

import os
from pathlib import Path


def _first_pdf(input_dir: Path) -> Path:
    files = sorted(input_dir.glob("*.pdf"))
    if not files:
        raise FileNotFoundError(f"No PDF file found in {input_dir}")
    return files[0]


def main() -> None:
    input_dir = Path(os.environ.get("SM_CHANNEL_INPUT", "/opt/ml/processing/input"))
    output_dir = Path(os.environ.get("SM_CHANNEL_OUTPUT", "/opt/ml/processing/output"))
    output_dir.mkdir(parents=True, exist_ok=True)

    input_pdf = _first_pdf(input_dir)

    from marker.converters.pdf import PdfConverter
    from marker.models import create_model_dict
    from marker.output import text_from_rendered

    converter = PdfConverter(artifact_dict=create_model_dict())
    rendered = converter(str(input_pdf))
    text, _metadata, _images = text_from_rendered(rendered)

    output_path = output_dir / f"{input_pdf.stem}.md"
    output_path.write_text(text or "", encoding="utf-8")


if __name__ == "__main__":
    main()
