"""SVG icon helpers for UI rendering.

This module keeps the original icon registry while adapting helpers to the
current codebase stack:
1. Optional compatibility for ``CustomTkinter`` (returns ``CTkImage``).
2. Native output helper for ``DearPyGUI`` (returns texture data tuple).

Rendering is done via ``cairosvg`` + ``Pillow`` and cached in memory to avoid
repeated conversion costs.
"""

from __future__ import annotations

import io
from typing import Any, Tuple, cast

import structlog
from PIL import Image

logger = structlog.get_logger()

# ---------------------------------------------------------------------------
# SVG source strings (Lucide icon set — MIT licence)
# Each string is the *inner* SVG markup; the wrapper <svg> tag is added by
# get_icon() so we can control width/height/viewBox freely.
# ---------------------------------------------------------------------------

_SVG_DEFS: dict[str, str] = {
    # floppy-disk / save
    "save": (
        '<path d="M15.2 3a2 2 0 0 1 1.4.6l3.8 3.8a2 2 0 0 1 .6 1.4V19a2 2 0 0 1-2 2H5'
        'a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/>'
        '<path d="M17 21v-7a1 1 0 0 0-1-1H8a1 1 0 0 0-1 1v7"/>'
        '<path d="M7 3v4a1 1 0 0 0 1 1h7"/>'
    ),
    # refresh / run migrations
    "refresh": (
        '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/>'
        '<path d="M21 3v5h-5"/>'
        '<path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/>'
        '<path d="M8 16H3v5"/>'
    ),
    # git-compare / reconcile
    "git_compare": (
        '<circle cx="18" cy="18" r="3"/>'
        '<circle cx="6" cy="6" r="3"/>'
        '<path d="M13 6h3a2 2 0 0 1 2 2v7"/>'
        '<path d="M11 18H8a2 2 0 0 1-2-2V9"/>'
        '<path d="m8 3-2 3 2 3"/>'
        '<path d="m16 21 2-3-2-3"/>'
    ),
    # trash-2 / remove orders
    "trash": (
        '<path d="M3 6h18"/>'
        '<path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/>'
        '<path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/>'
        '<line x1="10" x2="10" y1="11" y2="17"/>'
        '<line x1="14" x2="14" y1="11" y2="17"/>'
    ),
    # sparkles / cleanup
    "sparkles": (
        '<path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5'
        " 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0"
        " 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437"
        'l-1.582 6.135a.5.5 0 0 1-.963 0z"/>'
        '<path d="M20 3v4"/>'
        '<path d="M22 5h-4"/>'
        '<path d="M4 17v2"/>'
        '<path d="M5 18H3"/>'
    ),
    # file-up / export csv
    "file_up": (
        '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/>'
        '<path d="M14 2v4a2 2 0 0 0 2 2h4"/>'
        '<path d="M12 12v6"/>'
        '<path d="m15 15-3-3-3 3"/>'
    ),
    # scroll-text / audit log
    "scroll_text": (
        '<path d="M15 12h-5"/>'
        '<path d="M15 8h-5"/>'
        '<path d="M19 17V5a2 2 0 0 0-2-2H4"/>'
        '<path d="M8 21h12a2 2 0 0 0 2-2v-1a1 1 0 0 0-1-1H11a1 1 0 0 0-1 1v1a2 2 0 0 1'
        '-2 2h0a2 2 0 0 1-2-2v-6.5"/>'  # noqa: ISC001
    ),
    # shield-check / integrity
    "shield_check": (
        '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6'
        "a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5"
        ' 19 5a1 1 0 0 1 1 1z"/>'
        '<path d="m9 12 2 2 4-4"/>'
    ),
    "folder_open": (
        '<path d="m6 14 1.5-2.9A2 2 0 0 1 9.24 10H20a2 2 0 0 1 1.94 2.5l-1.54 6a2 2 0 0 1-1.95 1.5H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.67.9H18a2 2 0 0 1 2 2v2"/>'
    ),
    "database": (
        '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5V19A9 3 0 0 0 21 19V5"/><path d="M3 12A9 3 0 0 0 21 12"/>'
    ),
    "bar_chart_2": (
        '<line x1="18" x2="18" y1="20" y2="10"/>'
        '<line x1="12" x2="12" y1="20" y2="4"/>'
        '<line x1="6" x2="6" y1="20" y2="14"/>'
    ),
    "play": ('<polygon points="6 3 20 12 6 21 6 3"/>'),
    "clipboard_list": (
        '<rect width="8" height="4" x="8" y="2" rx="1" ry="1"/>'
        '<path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/>'
        '<path d="M12 11h4"/><path d="M12 16h4"/><path d="M8 11h.01"/><path d="M8 16h.01"/>'
    ),
    "target": ('<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>'),
    "repeat": (
        '<path d="m17 2 4 4-4 4"/>'
        '<path d="M3 11v-1a4 4 0 0 1 4-4h14"/>'
        '<path d="m7 22-4-4 4-4"/>'
        '<path d="M21 13v1a4 4 0 0 1-4 4H3"/>'
    ),
    "link": (
        '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/>'
        '<path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>'
    ),
    "chevron_left": ('<path d="m15 18-6-6 6-6"/>'),
    "chevron_right": ('<path d="m9 18 6-6-6-6"/>'),
    "calendar": (
        '<rect width="18" height="18" x="3" y="4" rx="2" ry="2"/>'
        '<line x1="16" x2="16" y1="2" y2="6"/>'
        '<line x1="8" x2="8" y1="2" y2="6"/>'
        '<line x1="3" x2="21" y1="10" y2="10"/>'
    ),
    "alert_triangle": (
        '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/>'
        '<path d="M12 9v4"/>'
        '<path d="M12 17h.01"/>'
    ),
    "pencil": ('<path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/><path d="m15 5 4 4"/>'),
    "x": ('<path d="M18 6 6 18"/><path d="m6 6 12 12"/>'),
    "app_window": (
        '<rect x="2" y="4" width="20" height="16" rx="2" /><path d="M10 4v4" /><path d="M2 8h20" /><path d="M6 4v4" />'
    ),
    "file_text": (
        '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" />'
        '<path d="M14 2v4a2 2 0 0 0 2 2h4" />'
        '<path d="M10 9H8" />'
        '<path d="M16 13H8" />'
        '<path d="M16 17H8" />'
    ),
    "rocket": (
        '<path d="M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09z"/>'
        '<path d="m12 15-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2z"/>'
        '<path d="M9 12H4s.55-3.03 2-4c1.62-1.08 5-4 5-4"/>'
        '<path d="M12 15v5s3.03-.55 4-2c1.08-1.62 4-5 4-5"/>'
    ),
    "zoom_in": (
        '<circle cx="11" cy="11" r="8"/>'
        '<line x1="21" x2="16.65" y1="21" y2="16.65"/>'
        '<line x1="11" x2="11" y1="8" y2="14"/>'
        '<line x1="8" x2="14" y1="11" y2="11"/>'
    ),
    "satellite_dish": (
        '<path d="M4 10a7.31 7.31 0 0 0 10 10Z"/>'
        '<path d="m9 15 3-3"/>'
        '<path d="M17 13a6 6 0 0 0-6-6"/>'
        '<path d="M21 17a10 10 0 0 0-10-10"/>'
    ),
    "bot": (
        '<path d="M12 8V4H8"/><rect width="16" height="12" x="4" y="8" rx="2"/><path d="M2 14h2"/><path d="M20 14h2"/><path d="M15 13v2"/><path d="M9 13v2"/>'
    ),
    "settings": (
        '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>'
    ),
    "crosshair": (
        '<circle cx="12" cy="12" r="10"/><line x1="22" x2="18" y1="12" y2="12"/><line x1="6" x2="2" y1="12" y2="12"/><line x1="12" x2="12" y1="6" y2="2"/><line x1="12" x2="12" y1="22" y2="18"/>'
    ),
    "calculator": (
        '<rect width="16" height="20" x="4" y="2" rx="2"/><line x1="8" x2="16" y1="6" y2="6"/><line x1="16" x2="16" y1="14" y2="18"/><path d="M16 10h.01"/><path d="M12 10h.01"/><path d="M8 10h.01"/><path d="M12 14h.01"/><path d="M8 14h.01"/><path d="M12 18h.01"/><path d="M8 18h.01"/>'
    ),
    "shield": ('<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>'),
    "keyboard": (
        '<path d="M10 8h.01"/><path d="M12 12h.01"/><path d="M14 8h.01"/><path d="M16 12h.01"/><path d="M18 8h.01"/><path d="M6 8h.01"/><path d="M7 16h10"/><path d="M8 12h.01"/><rect width="20" height="16" x="2" y="4" rx="2"/>'
    ),
    "square": ('<rect width="18" height="18" x="3" y="3" rx="2" ry="2"/>'),
    # logs / journal / server log lines
    "logs": (
        '<path d="M13 12h8"/>'
        '<path d="M13 18h8"/>'
        '<path d="M13 6h8"/>'
        '<path d="M3 12h1"/>'
        '<path d="M3 18h1"/>'
        '<path d="M3 6h1"/>'
    ),
}

# Public alias — human-readable names used in actions_section
ICONS = _SVG_DEFS  # same dict, just re-exported

# ---------------------------------------------------------------------------
# Rendering helpers
# ---------------------------------------------------------------------------

# Cache buckets
_pil_cache: dict[tuple[str, tuple[int, int], str, str], tuple[Image.Image, Image.Image]] = {}
_ctk_cache: dict[tuple[str, tuple[int, int], str, str], Any] = {}
_dpg_cache: dict[tuple[str, tuple[int, int], str], tuple[int, int, list[float]]] = {}

DEFAULT_ICON_COLOR = "#f72585"
_WHITE = "#ffffff"

# Button icon colors are unified to white for all variants.
_BUTTON_VARIANT_ICON_COLOR: dict[str, str] = {
    "primary": _WHITE,
    "success": _WHITE,
    "warning": _WHITE,
    "danger": _WHITE,
    "danger_alt": _WHITE,
    "neutral": _WHITE,
}


def _build_svg(inner: str, size: Tuple[int, int], color: str) -> str:
    """Wrap inner SVG paths in a complete <svg> element."""
    w, h = size
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
        f'viewBox="0 0 24 24" fill="none" stroke="{color}" '
        f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        f"{inner}</svg>"
    )


def _svg_to_pil(svg_str: str, size: Tuple[int, int]) -> Image.Image:
    """Render an SVG string to a PIL Image using cairosvg."""
    try:
        import cairosvg  # type: ignore

        cairosvg_any = cast(Any, cairosvg)
        png_bytes = cast(bytes, cairosvg_any.svg2png(
            bytestring=svg_str.encode("utf-8"),
            output_width=size[0],
            output_height=size[1],
        ))

        png_buffer = bytes(png_bytes)
        return Image.open(io.BytesIO(png_buffer)).convert("RGBA")
    except ImportError as exc:
        raise ImportError("cairosvg is required for SVG icon rendering. Install it with: pip install cairosvg") from exc


def _get_icon_images(
    key: str,
    size: Tuple[int, int],
    light_color: str,
    dark_color: str,
) -> tuple[Image.Image, Image.Image] | None:
    """Return rendered light/dark PIL images for an icon key."""
    cache_key = (key, size, light_color, dark_color)
    if cache_key in _pil_cache:
        return _pil_cache[cache_key]

    inner = _SVG_DEFS.get(key)
    if inner is None:
        return None

    try:
        light_img = _svg_to_pil(_build_svg(inner, size, light_color), size)
        dark_img = _svg_to_pil(_build_svg(inner, size, dark_color), size)
    except Exception as exc:  # noqa: BLE001
        logger.warning("svg_icons.render_failed", key=key, error=str(exc))
        return None

    _pil_cache[cache_key] = (light_img, dark_img)
    return light_img, dark_img


def _import_customtkinter() -> Any | None:
    """Import customtkinter lazily so this module works without CTk installed."""
    try:
        import customtkinter as ctk  # type: ignore

        return ctk
    except Exception:  # noqa: BLE001
        return None


def get_icon(
    key: str,
    size: Tuple[int, int] = (18, 18),
    light_color: str = DEFAULT_ICON_COLOR,
    dark_color: str = DEFAULT_ICON_COLOR,
) -> Any | None:
    """Return a ``CTkImage`` for the named icon (if CustomTkinter is available).

    Parameters
    ----------
    key:
        Icon identifier matching a key in :data:`ICONS` / ``_SVG_DEFS``.
    size:
        Pixel dimensions (width, height) for the rendered image.
    light_color:
        Stroke colour used when CustomTkinter is in *light* mode.
    dark_color:
        Stroke colour used when CustomTkinter is in *dark* mode.

    Returns
    -------
    ``ctk.CTkImage`` or ``None`` if the key is unknown or rendering fails.
    """
    ctk = _import_customtkinter()
    if ctk is None:
        logger.warning("svg_icons.customtkinter_not_available")
        return None

    cache_key = (key, size, light_color, dark_color)
    if cache_key in _ctk_cache:
        return _ctk_cache[cache_key]

    images = _get_icon_images(
        key=key,
        size=size,
        light_color=light_color,
        dark_color=dark_color,
    )
    if images is None:
        return None

    light_img, dark_img = images
    try:
        icon = ctk.CTkImage(light_image=light_img, dark_image=dark_img, size=size)
        _ctk_cache[cache_key] = icon
        return icon
    except Exception as exc:  # noqa: BLE001
        logger.warning("svg_icons.ctk_image_failed", key=key, error=str(exc))
        return None


def get_button_icon(
    key: str,
    size: Tuple[int, int] = (18, 18),
    variant: str = "neutral",
) -> Any | None:
    """Return an icon with contrast color tuned for a button variant."""
    color = _BUTTON_VARIANT_ICON_COLOR.get(variant, DEFAULT_ICON_COLOR)
    img = get_icon(key, size=size, light_color=color, dark_color=color)
    if img:
        # Pre-generate hover variant for the monkey-patch to pick up
        hover_img = get_icon(key, size=size, light_color="#1a1a1a", dark_color="#1a1a1a")
        setattr(img, "_hover_variant", hover_img)
    return img


def get_dpg_texture_data(
    key: str,
    size: Tuple[int, int] = (18, 18),
    color: str = DEFAULT_ICON_COLOR,
) -> tuple[int, int, list[float]] | None:
    """Return DearPyGUI texture data as ``(width, height, rgba_floats)``.

    The returned list is ready for ``dpg.add_static_texture``.
    """
    cache_key = (key, size, color)
    if cache_key in _dpg_cache:
        return _dpg_cache[cache_key]

    images = _get_icon_images(
        key=key,
        size=size,
        light_color=color,
        dark_color=color,
    )
    if images is None:
        return None

    image = images[0].convert("RGBA")
    width, height = size
    raw_rgba = image.tobytes()
    rgba_data = [value / 255.0 for value in raw_rgba]

    texture_payload = (width, height, rgba_data)
    _dpg_cache[cache_key] = texture_payload
    return texture_payload


def get_button_icon_texture_data(
    key: str,
    size: Tuple[int, int] = (18, 18),
    variant: str = "neutral",
    hover: bool = False,
) -> tuple[int, int, list[float]] | None:
    """Return DearPyGUI texture payload for a button icon variant."""
    color = "#1a1a1a" if hover else _BUTTON_VARIANT_ICON_COLOR.get(variant, DEFAULT_ICON_COLOR)
    return get_dpg_texture_data(key=key, size=size, color=color)


def clear_cache() -> None:
    """Clear the in-memory icon cache (useful in tests)."""
    _pil_cache.clear()
    _ctk_cache.clear()
    _dpg_cache.clear()
