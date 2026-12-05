"""Kaguya-inspired theme for the caption overlay.

Dark translucent caption bar (LiveCaptions-like) with rose-pink accents.
All colors live here so the look can be retuned without touching widgets.
"""

from __future__ import annotations

import sys
from pathlib import Path

# ── Palette ─────────────────────────────────────────────
BG_RGB: tuple[int, int, int] = (26, 12, 20)  # deep plum-black
BG_ALPHA: float = 0.90  # card opacity
ACCENT: str = "#e46b8a"  # Kaguya rose
ACCENT_SOFT: str = "#f4a7c0"
TEXT: str = "#f7f2f4"
TEXT_DIM: str = "#b9a8b1"
ERROR: str = "#ff9d9d"

RADIUS: int = 16  # corner rounding of the caption card

# Japanese-capable font stack (first installed font wins).
FONT_STACK: list[str] = [
    "Yu Gothic UI",  # Windows 10/11 built-in JP font
    "Meiryo",  # older Windows JP fallback
    "Noto Sans JP",
    "Segoe UI",
]

DEFAULT_WIDTH: int = 560
DEFAULT_FONT_SIZE: int = 26
MIN_WIDTH: int = 320
MIN_HEIGHT: int = 96


def font_family_css() -> str:
    """Font stack as CSS, quoted."""
    quoted = ", ".join(f"'{name}'" for name in FONT_STACK)
    return quoted


def bundled_font_path() -> Path | None:
    """Path to the bundled Noto Sans JP font, frozen (.exe) or dev checkout."""
    candidates = [
        Path(getattr(sys, "_MEIPASS", "")) / "assets" / "fonts" / "NotoSansJP.ttf"
        if getattr(sys, "_MEIPASS", None)
        else None,
        Path(__file__).parent / "assets" / "fonts" / "NotoSansJP.ttf",
    ]
    for candidate in candidates:
        if candidate is not None and candidate.exists():
            return candidate
    return None


def register_bundled_fonts() -> bool:
    """Load the bundled JP font into Qt. Returns True when registered.

    QFontDatabase requires a live QApplication — creates one (offscreen)
    if none exists yet, since addApplicationFont without an application
    instance segfaults.
    """
    from PySide6.QtWidgets import QApplication

    if QApplication.instance() is None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        QApplication(sys.argv if sys.argv else ["nihonsub"])

    from PySide6.QtGui import QFontDatabase

    font_file = bundled_font_path()
    if font_file is None:
        return False
    font_id = QFontDatabase.addApplicationFont(str(font_file))
    return font_id != -1


def caption_stylesheet() -> str:
    """Stylesheet for the caption labels and footer."""
    return f"""
        QLabel#current {{
            color: {TEXT};
            font-family: {font_family_css()};
        }}
        QLabel#previous {{
            color: {TEXT_DIM};
            font-family: {font_family_css()};
        }}
        QLabel#live_dot {{
            color: {ACCENT};
            font-family: {font_family_css()};
        }}
        QLabel#footer_text {{
            color: {TEXT_DIM};
            font-family: {font_family_css()};
        }}
        QPushButton#close {{
            color: {TEXT_DIM};
            background: transparent;
            border: none;
            font-family: {font_family_css()};
        }}
        QPushButton#close:hover {{
            color: {ERROR};
        }}
    """
