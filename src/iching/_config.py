"""Constants for the I Ching module (replaces legacy bare `config` module)."""
from pathlib import Path

# Hexagram generation
GROUP_SIZE: int = 3
HEXAGRAM_STRING_LENGTH: int = 18  # 6 lines × 3 chars
NUM_LINES: int = 6

# Image output directory (runtime output, written alongside the module)
IMAGES_DIR: Path = Path(__file__).parent / "images"

# Image dimensions (pixels)
IMAGE_WIDTH: int = 200
IMAGE_HEIGHT: int = 200
LINE_HEIGHT: int = 28
START_Y: int = 15
RECTANGLE_START_X: int = 20
RECTANGLE_END_X: int = 180
RECTANGLE_HEIGHT: int = 14
RECTANGLE_MIDDLE_START: int = 87
RECTANGLE_MIDDLE_END: int = 113

# Font
FONT_SIZE: int = 14
FONT_PATHS: dict[str, list[str]] = {
    "Windows": [
        "C:/Windows/Fonts/arialuni.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/msyh.ttc",
    ],
    "Darwin": [
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
    ],
    "Linux": [
        "/usr/share/fonts/truetype/arphic/uming.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    ],
}

# Web automation timing (seconds)
WAIT_TIMEOUT: int = 30
CLICK_DELAY: float = 0.3
SELECT_DELAY: float = 0.2
SUBMIT_DELAY: float = 2.0
SCROLL_DELAY_DEFAULT: float = 0.5
SCROLL_DELAY_LONG: float = 1.0

# Target website
ICHING_URL: str = "https://simkinhdich.com/boi-dich/luc-hao"

# RAG knowledge base
KNOWLEDGE_DIR: Path = Path(__file__).parent / "knowledge" / "luc-hao"
