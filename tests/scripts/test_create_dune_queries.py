from __future__ import annotations

from pathlib import Path


def _script_text() -> str:
    path = Path(__file__).resolve().parents[2] / "scripts" / "create_dune_queries.py"
    return path.read_text(encoding="utf-8")


def _normalize_whitespace(text: str) -> str:
    return " ".join(text.split())


def test_top_traders_sql_contains_roi_30d_and_roi_7d_columns() -> None:
    text = _script_text()
    assert "AS roi_30d" in text
    assert "AS roi_7d" in text
    assert "invested_30d" in text
    assert "invested_7d" in text


def test_top_traders_sql_sorts_with_roi_30d_and_roi_7d() -> None:
    normalized = _normalize_whitespace(_script_text())
    assert "ORDER BY roi_90d DESC, roi_30d DESC, roi_7d DESC, win_rate DESC" in normalized


def test_top_traders_query_name_updated_to_90d_30d_7d() -> None:
    text = _script_text()
    assert '"name": "polymarket_top_traders_90d_30d_7d"' in text
