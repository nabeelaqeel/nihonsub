"""Frameless, always-on-top, draggable and resizable caption overlay.

Behaves like Windows Live Captions: a clean floating bar that shows only the
subtitle text. Drag from anywhere on the card; resize from the bottom-right
grip. The footer (LIVE dot, model name, close button) appears only on hover
so the caption area stays clean while watching.
"""

from __future__ import annotations

import platform

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizeGrip,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.app import theme


class CaptionOverlay(QWidget):
    """Translucent caption card. Call `set_captions(prev, cur)` to update text."""

    def __init__(
        self,
        model_size: str = "small",
        font_size: int = theme.DEFAULT_FONT_SIZE,
        width: int = theme.DEFAULT_WIDTH,
    ) -> None:
        super().__init__()
        self._drag_offset: QPoint | None = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool  # no taskbar entry
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumSize(theme.MIN_WIDTH, theme.MIN_HEIGHT)
        self.resize(max(width, theme.MIN_WIDTH), theme.MIN_HEIGHT)
        self.setStyleSheet(theme.caption_stylesheet())
        theme.register_bundled_fonts()  # JP text renders even with no system JP font

        self._build_ui(model_size=model_size, font_size=font_size)

    # ── UI construction ──────────────────────────────────
    def _build_ui(self, model_size: str, font_size: int) -> None:
        card = QVBoxLayout(self)
        card.setContentsMargins(20, 14, 20, 10)
        card.setSpacing(4)

        self.previous_label = QLabel("")
        self.previous_label.setObjectName("previous")
        self.previous_label.setWordWrap(True)
        self.previous_label.setAlignment(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft)
        prev_size = max(round(font_size * 0.72), 12)
        self._apply_font(self.previous_label, prev_size)
        card.addWidget(self.previous_label)

        self.current_label = QLabel("Waiting for speech…")
        self.current_label.setObjectName("current")
        self.current_label.setWordWrap(True)
        self.current_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self.current_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._apply_font(self.current_label, font_size)
        card.addWidget(self.current_label)

        card.addStretch(1)

        # Footer: visible on hover only.
        self.footer = QWidget()
        footer_row = QHBoxLayout(self.footer)
        footer_row.setContentsMargins(0, 2, 0, 0)
        footer_row.setSpacing(8)

        self.live_dot = QLabel("●")
        self.live_dot.setObjectName("live_dot")
        footer_row.addWidget(self.live_dot)

        self.footer_text = QLabel(f"Listening · {model_size}")
        self.footer_text.setObjectName("footer_text")
        footer_row.addWidget(self.footer_text)
        footer_row.addStretch(1)

        close_btn = QPushButton("×")
        close_btn.setObjectName("close")
        close_btn.setFixedWidth(28)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.close)
        footer_row.addWidget(close_btn)

        grip = QSizeGrip(self.footer)
        grip.setFixedSize(14, 14)
        footer_row.addWidget(grip, 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)

        self.footer.setVisible(False)
        card.addWidget(self.footer)

    @staticmethod
    def _apply_font(label: QLabel, size: int) -> None:
        font = QFont()
        font.setFamilies(theme.FONT_STACK)
        font.setPointSizeF(max(size / 1.333, 8))  # px-ish -> pt
        label.setFont(font)

    # ── Caption updates ──────────────────────────────────
    def set_captions(self, current: str, previous: str = "") -> None:
        """Show the latest segment; the previous one stays dimmed above."""
        self.current_label.setText(current)
        self.previous_label.setText(previous)

    def set_status(self, text: str) -> None:
        """Update the hover footer status line."""
        self.footer_text.setText(text)

    def set_error_style(self, is_error: bool) -> None:
        color = theme.ERROR if is_error else theme.TEXT
        self.current_label.setStyleSheet(f"QLabel#current {{ color: {color}; }}")

    # ── Hover footer ─────────────────────────────────────
    def enterEvent(self, event: object) -> None:
        self.footer.setVisible(True)
        super().enterEvent(event)

    def leaveEvent(self, event: object) -> None:
        self.footer.setVisible(False)
        super().leaveEvent(event)

    # ── Drag anywhere on the card ────────────────────────
    def mousePressEvent(self, event: object) -> None:
        ev = event  # QMouseEvent
        if ev.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()
            ev.accept()

    def mouseMoveEvent(self, event: object) -> None:
        ev = event
        if self._drag_offset is not None and ev.buttons() & Qt.MouseButton.LeftButton:
            self.move(ev.globalPosition().toPoint() - self._drag_offset)
            ev.accept()

    def mouseReleaseEvent(self, event: object) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    # ── Rounded translucent card ─────────────────────────
    def paintEvent(self, event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(0.0, 0.0, float(self.width()), float(self.height()), theme.RADIUS, theme.RADIUS)
        bg = QColor(*theme.BG_RGB)
        bg.setAlphaF(theme.BG_ALPHA)
        painter.fillPath(path, bg)

    def _os_name(self) -> str:  # kept for future platform tweaks
        return platform.system()
