from __future__ import annotations


class KeyboardBuilder:
    """Build inline keyboards for /agents help and callback navigation."""

    @staticmethod
    def main_menu() -> dict[str, list[list[dict[str, str]]]]:
        return {
            "inline_keyboard": [
                [
                    {"text": "🎛 Control", "callback_data": "ma:help:control"},
                    {"text": "📊 Monitor", "callback_data": "ma:help:monitor"},
                ],
                [
                    {"text": "📈 Signals", "callback_data": "ma:help:signals"},
                    {"text": "⚙️ Config", "callback_data": "ma:help:config"},
                ],
                [
                    {"text": "🏠 Quick status", "callback_data": "ma:status:quick"},
                ],
            ]
        }

    @staticmethod
    def back_button() -> dict[str, list[list[dict[str, str]]]]:
        return {
            "inline_keyboard": [
                [
                    {"text": "⬅ Back to menu", "callback_data": "ma:help:main"},
                ]
            ]
        }
