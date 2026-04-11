from __future__ import annotations

from pathlib import Path

from src.gui import app as gui_app


def test_app_panels_no_manual_signal() -> None:
    assert "manual_signal" not in gui_app.PANELS
    assert "iching" in gui_app.PANELS


def test_panel_labels_maps_iching_to_ique() -> None:
    assert gui_app.PANEL_LABELS["iching"] == "IQUE"
    assert "manual_signal" not in gui_app.PANEL_LABELS


def test_app_panel_labels_no_sig() -> None:
    assert "SIG" not in gui_app.PANEL_LABELS.values()
    assert "manual_signal" not in gui_app.PANEL_LABELS


def test_main_registers_iching_panel() -> None:
    main_path = Path(__file__).resolve().parents[2] / "src" / "gui" / "__main__.py"
    source = main_path.read_text(encoding="utf-8")
    assert 'PANEL_REGISTRY["iching"]' in source
    assert "wa_runner=wa_runner" in source


def test_iching_panel_receives_wa_runner() -> None:
    main_path = Path(__file__).resolve().parents[2] / "src" / "gui" / "__main__.py"
    source = main_path.read_text(encoding="utf-8")
    assert "wa_runner=wa_runner" in source
