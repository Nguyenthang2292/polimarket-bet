from __future__ import annotations

from src.multi_agent.keyboard_builder import KeyboardBuilder


def test_main_menu_schema_contains_expected_callbacks() -> None:
    payload = KeyboardBuilder.main_menu()
    keyboard = payload.get("inline_keyboard")
    assert isinstance(keyboard, list)
    callback_values = [
        button.get("callback_data")
        for row in keyboard
        for button in row
        if isinstance(button, dict)
    ]
    assert "ma:help:control" in callback_values
    assert "ma:help:monitor" in callback_values
    assert "ma:help:signals" in callback_values
    assert "ma:help:config" in callback_values
    assert "ma:status:quick" in callback_values


def test_back_button_schema() -> None:
    payload = KeyboardBuilder.back_button()
    keyboard = payload.get("inline_keyboard")
    assert isinstance(keyboard, list)
    assert keyboard
    first_row = keyboard[0]
    assert isinstance(first_row, list)
    assert first_row[0]["callback_data"] == "ma:help:main"
