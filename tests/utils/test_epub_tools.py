from __future__ import annotations

import sys
import types
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
import unittest
from unittest.mock import patch

from src.utils.epub_tools import convert_epub_to_pdf, resolve_pdf_output_path


def _write_minimal_epub(path: Path, chapters: list[str]) -> None:
    manifest_items = []
    spine_items = []
    for index, _chapter in enumerate(chapters, start=1):
        manifest_items.append(
            f'<item id="chapter{index}" href="chapter{index}.xhtml" media-type="application/xhtml+xml"/>'
        )
        spine_items.append(f'<itemref idref="chapter{index}"/>')

    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr(
            "META-INF/container.xml",
            """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>""",
        )
        archive.writestr(
            "OEBPS/content.opf",
            f"""<?xml version="1.0"?>
<package version="3.0" xmlns="http://www.idpf.org/2007/opf">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>Sample Book</dc:title>
  </metadata>
  <manifest>
    <item id="style" href="style.css" media-type="text/css"/>
    {' '.join(manifest_items)}
  </manifest>
  <spine>
    {' '.join(spine_items)}
  </spine>
</package>""",
        )
        archive.writestr("OEBPS/style.css", "body { font-size: 13pt; }")
        for index, chapter in enumerate(chapters, start=1):
            archive.writestr(
                f"OEBPS/chapter{index}.xhtml",
                f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
  <head><link rel="stylesheet" href="style.css"/></head>
  <body><h1>Chapter {index}</h1><p>{chapter}</p></body>
</html>""",
            )


class _FakePage:
    def __init__(self, state: dict[str, Any]) -> None:
        self._state = state

    def set_content(self, html: str, wait_until: str) -> None:
        self._state["html"] = html
        self._state["wait_until"] = wait_until

    def pdf(self, path: str, format: str, print_background: bool) -> None:
        self._state["format"] = format
        self._state["print_background"] = print_background
        Path(path).write_bytes(b"%PDF-1.4\n% fake pdf\n")


class _FakeBrowser:
    def __init__(self, state: dict[str, Any]) -> None:
        self._state = state

    def new_page(self) -> _FakePage:
        return _FakePage(self._state)

    def close(self) -> None:
        self._state["closed"] = True


class _FakeChromium:
    def __init__(self, state: dict[str, Any]) -> None:
        self._state = state

    def launch(self) -> _FakeBrowser:
        self._state["launched"] = True
        return _FakeBrowser(self._state)


class _FakePlaywright:
    def __init__(self, state: dict[str, Any]) -> None:
        self.chromium = _FakeChromium(state)


class _FakeSyncPlaywright:
    def __init__(self, state: dict[str, Any]) -> None:
        self._state = state

    def __enter__(self) -> _FakePlaywright:
        return _FakePlaywright(self._state)

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        return None


def _fake_playwright_module(state: dict[str, Any]) -> types.ModuleType:
    module = types.ModuleType("playwright.sync_api")

    class FakePlaywrightError(Exception):
        pass

    module.Error = FakePlaywrightError  # type: ignore[attr-defined]
    module.sync_playwright = lambda: _FakeSyncPlaywright(state)  # type: ignore[attr-defined]
    return module


class ConvertEpubToPdfTests(unittest.TestCase):
    def test_convert_epub_to_pdf_writes_pdf_from_spine_order(self) -> None:
        state: dict[str, Any] = {}
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_epub = workspace / "book.epub"
            _write_minimal_epub(input_epub, ["First", "Second"])
            events: list[tuple[int, int]] = []

            with patch.dict(sys.modules, {"playwright.sync_api": _fake_playwright_module(state)}):
                output_path = Path(
                    convert_epub_to_pdf(
                        str(input_epub),
                        str(workspace),
                        progress_callback=lambda processed, total: events.append((processed, total)),
                    )
                )

            self.assertTrue(output_path.exists())
            self.assertEqual(output_path.suffix, ".pdf")
            self.assertEqual(events, [(0, 2), (1, 2), (2, 2)])
            self.assertIn("First", state["html"])
            self.assertIn("Second", state["html"])
            self.assertTrue(state["closed"])

    def test_resolve_pdf_output_path_avoids_overwrite(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_epub = workspace / "book.epub"
            input_epub.write_bytes(b"placeholder")
            (workspace / "book.pdf").write_bytes(b"existing")

            output_path = resolve_pdf_output_path(str(workspace), str(input_epub))

            self.assertEqual(output_path, workspace / "book_1.pdf")

    def test_convert_rejects_non_epub_suffix(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_file = workspace / "book.txt"
            input_file.write_text("not an epub", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, ".epub"):
                convert_epub_to_pdf(str(input_file), str(workspace))


if __name__ == "__main__":
    unittest.main()
