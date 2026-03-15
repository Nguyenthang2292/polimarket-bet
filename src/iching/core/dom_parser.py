"""Parse I Ching result from HTML DOM.

Task-2 inspection findings (2026-03-15, live page capture):
- `div.ketqualapque` currently renders an image download block (`/quedich/<uuid>.png`).
- No `table.tbl-lap-que` is present in the rendered result section.
- Therefore, pure DOM parsing is only possible when table-based markup exists.

This parser supports table-based markup (legacy/alternate render) and raises a clear
error when the page is rendered as image-only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

from src.iching.core.data_models import HaoInfo, IChingResult

_DONG_COLOR_PATTERN = re.compile(r"color\s*:\s*red", re.IGNORECASE)
_DONG_CLASS_CANDIDATES = {"haodong", "dong", "red"}
_INFO_PATTERN = re.compile(
    r"(nhat\s*than|nhật\s*thần|nguyet\s*lenh|nguyệt\s*lệnh)\s*[:\-]\s*([^\n\r|]+)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class _LeftRow:
    hao: int
    marker: str
    luc_than: str
    can_chi: str
    phuc_than: str | None
    tk_text: str
    is_dong: bool


class IChingDomParser:
    """Parse `IChingResult` from a `div.ketqualapque` HTML snippet or full page HTML."""

    def parse(self, html: str) -> IChingResult:
        soup = BeautifulSoup(html, "html.parser")
        result_div = soup.select_one("div.ketqualapque")  # pyright: ignore[reportUnknownMemberType]
        if result_div is None:
            raise ValueError("ketqualapque div not found")

        tables = result_div.select("table.tbl-lap-que")  # pyright: ignore[reportUnknownMemberType]
        if len(tables) < 2:
            if result_div.select_one("img[src*='/quedich/'], a.btn-download") is not None:  # pyright: ignore[reportUnknownMemberType]
                raise ValueError("ketqualapque rendered as image-only; table.tbl-lap-que not found")
            raise ValueError(f"Expected 2 table.tbl-lap-que tables, found {len(tables)}")

        nhat_than, nguyet_lenh = self._extract_info_fields(result_div)

        left_rows = self._parse_left_table(tables[0])
        right_rows = self._parse_right_table(tables[1])

        left_rows.sort(key=lambda r: r.hao)
        right_rows.sort(key=lambda r: r.hao)

        que_trai = [
            HaoInfo(
                hao=r.hao,
                luc_than=r.luc_than,
                can_chi=r.can_chi,
                is_dong=r.is_dong,
                phuc_than=r.phuc_than,
            )
            for r in left_rows
        ]

        # Sync right-side is_dong from left side by hao number.
        left_dong = {r.hao for r in left_rows if r.is_dong}
        que_phai = [
            HaoInfo(
                hao=r.hao,
                luc_than=r.luc_than,
                can_chi=r.can_chi,
                luc_thu=r.luc_thu,
                is_dong=r.hao in left_dong,
            )
            for r in right_rows
        ]

        the_vi_tri = next((r.hao for r in left_rows if self._contains_token(r.marker, {"the", "thế"})), None)
        if the_vi_tri is None:
            the_vi_tri = next((r.hao for r in left_rows if self._contains_token(r.luc_than, {"the", "thế"})), None)

        ung_vi_tri = next((r.hao for r in left_rows if self._contains_token(r.marker, {"ung", "ứng"})), None)
        if ung_vi_tri is None:
            ung_vi_tri = next((r.hao for r in left_rows if self._contains_token(r.luc_than, {"ung", "ứng"})), None)

        tk_vi_tri = [r.hao for r in left_rows if self._contains_token(r.tk_text, {"k"})]

        return IChingResult(
            nhat_than=nhat_than,
            nguyet_lenh=nguyet_lenh,
            que_trai=que_trai,
            que_phai=que_phai,
            the_vi_tri=the_vi_tri,
            ung_vi_tri=ung_vi_tri,
            tk_vi_tri=tk_vi_tri or None,
        )

    def _extract_info_fields(self, root: Tag) -> tuple[str, str]:
        text = root.get_text("\n", strip=True)
        nhat_than = ""
        nguyet_lenh = ""

        for key, value in _INFO_PATTERN.findall(text):
            norm_key = key.lower().replace(" ", "")
            cleaned = value.strip()
            if "nhat" in norm_key or "nhật" in norm_key:
                nhat_than = cleaned
            if "nguyet" in norm_key or "nguyệt" in norm_key:
                nguyet_lenh = cleaned

        # Fallback to non-empty placeholders to satisfy strict model requirements.
        if not nhat_than:
            nhat_than = "unknown"
        if not nguyet_lenh:
            nguyet_lenh = "unknown"

        return nhat_than, nguyet_lenh

    def _parse_left_table(self, table: Tag) -> list[_LeftRow]:
        rows = self._data_rows(table)
        parsed: list[_LeftRow] = []

        inferred_hao = len(rows)
        for row in rows:
            cells = row.find_all("td")
            if len(cells) < 4:
                continue

            hao = self._parse_int(self._cell_text(cells, 0))
            if hao is None:
                hao = inferred_hao
            inferred_hao -= 1

            marker = self._cell_text(cells, 1)
            luc_than = self._cell_text(cells, 2)
            can_chi = self._cell_text(cells, 3)
            phuc_than_raw = self._cell_text(cells, 4) if len(cells) >= 5 else ""
            phuc_than = phuc_than_raw if phuc_than_raw not in {"", "-"} else None
            tk_text = self._cell_text(cells, 5) if len(cells) >= 6 else ""

            parsed.append(
                _LeftRow(
                    hao=hao,
                    marker=marker,
                    luc_than=luc_than,
                    can_chi=can_chi,
                    phuc_than=phuc_than,
                    tk_text=tk_text,
                    is_dong=self._is_dong_row(row),
                )
            )

        return parsed

    @dataclass(frozen=True)
    class _RightRow:
        hao: int
        luc_than: str
        can_chi: str
        luc_thu: str | None

    def _parse_right_table(self, table: Tag) -> list[_RightRow]:
        rows = self._data_rows(table)
        parsed: list[IChingDomParser._RightRow] = []

        inferred_hao = len(rows)
        for row in rows:
            cells = row.find_all("td")
            if len(cells) < 3:
                continue

            luc_than = self._cell_text(cells, 0)
            can_chi = self._cell_text(cells, 1)
            luc_thu_raw = self._cell_text(cells, 2)
            luc_thu = luc_thu_raw or None

            hao_candidates = [self._parse_int(self._cell_text(cells, idx)) for idx in range(len(cells) - 1, -1, -1)]
            hao = next((h for h in hao_candidates if h is not None and 1 <= h <= 6), None)
            if hao is None:
                hao = inferred_hao
            inferred_hao -= 1

            parsed.append(self._RightRow(hao=hao, luc_than=luc_than, can_chi=can_chi, luc_thu=luc_thu))

        return parsed

    def _data_rows(self, table: Tag) -> list[Tag]:
        rows = table.find_all("tr")
        if not rows:
            return []
        if rows[0].find("th") is not None:
            return rows[1:]
        return rows

    def _is_dong_row(self, row: Tag) -> bool:
        row_classes = self._class_tokens(row)
        if row_classes & _DONG_CLASS_CANDIDATES:
            return True

        if _DONG_COLOR_PATTERN.search(str(row.get("style", ""))):
            return True

        for node in row.find_all(["td", "span", "div", "font"]):
            classes = self._class_tokens(node)
            if classes & _DONG_CLASS_CANDIDATES:
                return True
            if _DONG_COLOR_PATTERN.search(str(node.get("style", ""))):
                return True
        return False

    @staticmethod
    def _class_tokens(tag: Tag) -> set[str]:
        raw = tag.get("class")
        if raw is None:
            return set()
        if isinstance(raw, str):
            return {raw.lower()}
        return {str(value).lower() for value in raw}

    @staticmethod
    def _cell_text(cells: list[Tag], index: int) -> str:
        if index >= len(cells):
            return ""
        return cells[index].get_text(" ", strip=True)

    @staticmethod
    def _parse_int(text: str) -> int | None:
        m = re.search(r"\d+", text or "")
        if not m:
            return None
        try:
            return int(m.group())
        except ValueError:
            return None

    @staticmethod
    def _contains_token(text: str, tokens: set[str]) -> bool:
        compact = re.sub(r"\s+", "", (text or "").lower())
        return any(token in compact for token in tokens)
