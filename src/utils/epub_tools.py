from __future__ import annotations

import base64
import mimetypes
import os
import posixpath
import re
import zipfile
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urlparse
from xml.etree import ElementTree

ProgressCallback = Callable[[int, int], None]

_CSS_URL_RE = re.compile(r"url\((?P<quote>['\"]?)(?P<url>.*?)(?P=quote)\)")
_DOCUMENT_MEDIA_TYPES = {
    "application/xhtml+xml",
    "text/html",
}


@dataclass(frozen=True)
class _ManifestItem:
    href: str
    path: str
    media_type: str


def _emit_progress(progress_callback: ProgressCallback | None, processed: int, total: int) -> None:
    if progress_callback is None:
        return
    try:
        progress_callback(processed, total)
    except Exception:
        return


def resolve_pdf_output_path(output_dir: str, input_epub: str) -> Path:
    input_path = Path(input_epub)
    output_directory = Path(output_dir).expanduser().resolve()
    candidate = output_directory / f"{input_path.stem}.pdf"
    counter = 1

    while candidate.exists():
        candidate = output_directory / f"{input_path.stem}_{counter}.pdf"
        counter += 1

    return candidate


def _read_text_from_zip(archive: zipfile.ZipFile, path: str) -> str:
    data = archive.read(path)
    for encoding in ("utf-8", "utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _local_name(element: ElementTree.Element) -> str:
    if "}" in element.tag:
        return element.tag.rsplit("}", 1)[1]
    return element.tag


def _find_first_by_local_name(element: ElementTree.Element, name: str) -> ElementTree.Element | None:
    for child in element.iter():
        if _local_name(child) == name:
            return child
    return None


def _normalize_zip_path(path: str) -> str:
    normalized = posixpath.normpath(unquote(path).replace("\\", "/"))
    if normalized.startswith("../"):
        raise ValueError("EPUB contains an unsafe relative path.")
    return normalized.lstrip("/")


def _resolve_zip_path(base_dir: str, href: str) -> str:
    parsed = urlparse(href)
    path = parsed.path
    if not path:
        return ""
    return _normalize_zip_path(posixpath.join(base_dir, path))


def _is_external_url(value: str) -> bool:
    parsed = urlparse(value)
    return bool(parsed.scheme and parsed.scheme not in {"file"}) or value.startswith(("data:", "#", "mailto:"))


def _guess_mime(path: str) -> str:
    guessed, _encoding = mimetypes.guess_type(path)
    return guessed or "application/octet-stream"


def _resource_as_data_uri(archive: zipfile.ZipFile, base_dir: str, href: str) -> str | None:
    if _is_external_url(href):
        return None

    resource_path = _resolve_zip_path(base_dir, href)
    if not resource_path:
        return None

    try:
        data = archive.read(resource_path)
    except KeyError:
        return None

    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{_guess_mime(resource_path)};base64,{encoded}"


def _inline_css_urls(archive: zipfile.ZipFile, css_path: str, css_text: str) -> str:
    base_dir = posixpath.dirname(css_path)

    def _replace(match: re.Match[str]) -> str:
        url = match.group("url").strip()
        data_uri = _resource_as_data_uri(archive, base_dir, url)
        if data_uri is None:
            return match.group(0)
        return f"url('{data_uri}')"

    return _CSS_URL_RE.sub(_replace, css_text)


def _load_package(archive: zipfile.ZipFile) -> tuple[str, ElementTree.Element]:
    try:
        container = ElementTree.fromstring(archive.read("META-INF/container.xml"))
    except KeyError as error:
        raise ValueError("EPUB is missing META-INF/container.xml.") from error
    except ElementTree.ParseError as error:
        raise ValueError("EPUB container.xml is invalid.") from error

    rootfile = _find_first_by_local_name(container, "rootfile")
    if rootfile is None:
        raise ValueError("EPUB container.xml does not define a rootfile.")

    opf_path = rootfile.attrib.get("full-path", "").strip()
    if not opf_path:
        raise ValueError("EPUB rootfile path is empty.")

    normalized_opf_path = _normalize_zip_path(opf_path)
    try:
        package = ElementTree.fromstring(archive.read(normalized_opf_path))
    except KeyError as error:
        raise ValueError(f"EPUB package file does not exist: {normalized_opf_path}") from error
    except ElementTree.ParseError as error:
        raise ValueError("EPUB package file is invalid.") from error

    return normalized_opf_path, package


def _read_manifest(opf_path: str, package: ElementTree.Element) -> dict[str, _ManifestItem]:
    opf_dir = posixpath.dirname(opf_path)
    manifest: dict[str, _ManifestItem] = {}

    for item in package.iter():
        if _local_name(item) != "item":
            continue
        item_id = item.attrib.get("id", "").strip()
        href = item.attrib.get("href", "").strip()
        media_type = item.attrib.get("media-type", "").strip()
        if not item_id or not href:
            continue
        path = _resolve_zip_path(opf_dir, href)
        manifest[item_id] = _ManifestItem(href=href, path=path, media_type=media_type)

    return manifest


def _read_spine(package: ElementTree.Element, manifest: dict[str, _ManifestItem]) -> list[_ManifestItem]:
    spine_items: list[_ManifestItem] = []
    for itemref in package.iter():
        if _local_name(itemref) != "itemref":
            continue
        idref = itemref.attrib.get("idref", "").strip()
        item = manifest.get(idref)
        if item is not None and item.media_type in _DOCUMENT_MEDIA_TYPES:
            spine_items.append(item)
    return spine_items


def _read_title(package: ElementTree.Element, fallback: str) -> str:
    title = _find_first_by_local_name(package, "title")
    if title is not None and title.text and title.text.strip():
        return title.text.strip()
    return fallback


def _chapter_html(archive: zipfile.ZipFile, item: _ManifestItem) -> str:
    try:
        from bs4 import BeautifulSoup  # noqa: PLC0415
    except ImportError as error:
        raise RuntimeError("beautifulsoup4 is required for EPUB conversion. Install with: pip install beautifulsoup4") from error

    chapter_text = _read_text_from_zip(archive, item.path)
    soup = BeautifulSoup(chapter_text, "html.parser")
    base_dir = posixpath.dirname(item.path)

    for tag in soup.find_all(["script", "iframe"]):
        tag.decompose()

    for link in soup.find_all("link"):
        rel = " ".join(link.get("rel", [])) if isinstance(link.get("rel"), list) else str(link.get("rel", ""))
        href = str(link.get("href", ""))
        if "stylesheet" not in rel.lower() or not href:
            continue

        css_path = _resolve_zip_path(base_dir, href)
        try:
            css_text = _read_text_from_zip(archive, css_path)
        except KeyError:
            link.decompose()
            continue

        style = soup.new_tag("style")
        style.string = _inline_css_urls(archive, css_path, css_text)
        link.replace_with(style)

    for tag in soup.find_all(src=True):
        source = str(tag.get("src", ""))
        data_uri = _resource_as_data_uri(archive, base_dir, source)
        if data_uri is not None:
            tag["src"] = data_uri

    styles = "\n".join(str(style) for style in soup.find_all("style"))
    body = soup.body or soup
    body_inner = "".join(str(child) for child in body.children)
    return f"<section class=\"epub-chapter\">{styles}{body_inner}</section>"


def _build_print_html(archive: zipfile.ZipFile, input_path: Path, progress_callback: ProgressCallback | None) -> str:
    opf_path, package = _load_package(archive)
    manifest = _read_manifest(opf_path, package)
    spine_items = _read_spine(package, manifest)
    if not spine_items:
        raise ValueError("EPUB does not contain readable spine documents.")

    title = _read_title(package, input_path.stem)
    total = len(spine_items)
    _emit_progress(progress_callback, 0, total)

    chapters: list[str] = []
    for index, item in enumerate(spine_items, start=1):
        chapters.append(_chapter_html(archive, item))
        _emit_progress(progress_callback, index, total)

    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>{escape(title)}</title>
<style>
@page {{ size: A4; margin: 18mm 16mm; }}
html {{ color: #111; font-family: Georgia, "Times New Roman", serif; font-size: 12pt; line-height: 1.55; }}
body {{ margin: 0; }}
.epub-chapter {{ break-before: page; }}
.epub-chapter:first-of-type {{ break-before: auto; }}
img, svg, video {{ max-width: 100%; height: auto; }}
table {{ border-collapse: collapse; max-width: 100%; }}
td, th {{ border: 1px solid #bbb; padding: 4px 6px; vertical-align: top; }}
a {{ color: inherit; text-decoration: none; }}
pre {{ white-space: pre-wrap; }}
</style>
</head>
<body>
{''.join(chapters)}
</body>
</html>"""


def _render_html_to_pdf(html: str, output_path: Path) -> None:
    try:
        from playwright.sync_api import Error as PlaywrightError  # noqa: PLC0415
        from playwright.sync_api import sync_playwright  # noqa: PLC0415
    except ImportError as error:
        raise RuntimeError("playwright is required for EPUB conversion. Install with: pip install playwright") from error

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page()
                page.set_content(html, wait_until="load")
                page.pdf(path=str(output_path), format="A4", print_background=True)
            finally:
                browser.close()
    except PlaywrightError as error:
        raise RuntimeError(
            "Playwright Chromium is not installed or cannot start. "
            "Run: python -m playwright install chromium"
        ) from error


def convert_epub_to_pdf(
    input_epub: str,
    output_dir: str,
    progress_callback: ProgressCallback | None = None,
) -> str:
    """Convert an EPUB file to PDF using the EPUB spine order and Playwright."""
    input_path = Path(input_epub).expanduser().resolve()
    output_directory = Path(output_dir).expanduser().resolve()

    if not input_path.is_file():
        raise ValueError("File EPUB nguon khong ton tai.")

    if input_path.suffix.lower() != ".epub":
        raise ValueError("File nguon phai co duoi .epub.")

    if not output_directory.is_dir():
        raise ValueError("Thu muc luu khong ton tai.")

    if not os.access(output_directory, os.W_OK):
        raise ValueError("Thu muc luu khong co quyen ghi.")

    output_path = resolve_pdf_output_path(str(output_directory), str(input_path))

    try:
        with zipfile.ZipFile(input_path) as archive:
            html = _build_print_html(archive, input_path, progress_callback)
    except zipfile.BadZipFile as error:
        raise ValueError("File EPUB khong hop le.") from error

    _render_html_to_pdf(html, output_path)
    return str(output_path)


__all__ = [
    "convert_epub_to_pdf",
    "resolve_pdf_output_path",
]
