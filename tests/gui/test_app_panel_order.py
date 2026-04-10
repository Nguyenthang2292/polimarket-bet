from __future__ import annotations

from pathlib import Path

from src.gui import app as gui_app


def test_app_panels_contains_iching_before_manual_signal() -> None:
    assert "iching" in gui_app.PANELS
    assert gui_app.PANELS.index("iching") < gui_app.PANELS.index("manual_signal")


def test_panel_labels_maps_iching_to_ique() -> None:
    assert gui_app.PANEL_LABELS["iching"] == "IQUE"


def test_main_registers_iching_panel() -> None:
    main_path = Path(__file__).resolve().parents[2] / "src" / "gui" / "__main__.py"
    source = main_path.read_text(encoding="utf-8")
    assert 'PANEL_REGISTRY["iching"]' in source
