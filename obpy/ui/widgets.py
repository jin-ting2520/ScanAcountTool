"""可复用的界面组件。"""

from __future__ import annotations

import html
import time
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .theme import COLORS


class Card(QFrame):
    def __init__(self, title: str = "", subtitle: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(16, 14, 16, 14)
        self.outer.setSpacing(10)
        if title:
            header = QHBoxLayout()
            header.setSpacing(8)
            label = QLabel(title)
            label.setObjectName("SectionTitle")
            header.addWidget(label)
            header.addStretch(1)
            if subtitle:
                sub = QLabel(subtitle)
                sub.setObjectName("Tiny")
                header.addWidget(sub)
            self.outer.addLayout(header)
        self.body = QVBoxLayout()
        self.body.setSpacing(9)
        self.outer.addLayout(self.body)

    def add(self, widget: QWidget, stretch: int = 0) -> None:
        self.body.addWidget(widget, stretch)

    def add_layout(self, layout) -> None:
        self.body.addLayout(layout)


class StatCard(QFrame):
    def __init__(self, title: str, accent: str = COLORS["accent"], parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("StatCard")
        self.setMinimumHeight(88)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(12)
        bar = QFrame()
        bar.setFixedWidth(3)
        bar.setStyleSheet(f"background: {accent}; border-radius: 2px;")
        layout.addWidget(bar)
        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("Muted")
        self.value_label = QLabel("0")
        self.value_label.setObjectName("Value")
        self.sub_label = QLabel("")
        self.sub_label.setObjectName("Tiny")
        text_layout.addWidget(self.title_label)
        text_layout.addWidget(self.value_label)
        text_layout.addWidget(self.sub_label)
        layout.addLayout(text_layout, 1)
        self._accent = accent

    def set_value(self, value: Any, sub: str = "") -> None:
        self.value_label.setText(str(value))
        self.sub_label.setText(sub)

    def set_accent(self, color: str) -> None:
        self._accent = color


class Badge(QLabel):
    _COLORS = {
        "paid": (COLORS["green"], "#123523"),
        "free": (COLORS["amber"], "#3a2a10"),
        "invalid": ("#8b94a7", "#222833"),
        "error": (COLORS["red"], "#3a1a1e"),
        "retry": (COLORS["purple"], "#2a2140"),
        "valid": (COLORS["cyan"], "#0e3038"),
        "info": (COLORS["accent"], "#172a4a"),
        "muted": ("#8b94a7", "#202631"),
    }

    def __init__(self, text: str = "", status: str = "muted", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_status(status, text)

    def set_status(self, status: str, text: str | None = None) -> None:
        fg, bg = self._COLORS.get(status, self._COLORS["muted"])
        if text is not None:
            self.setText(text)
        self.setStyleSheet(
            f"QLabel {{ color: {fg}; background: {bg}; border: 1px solid {fg}55; "
            f"border-radius: 6px; padding: 2px 8px; font-size: 11px; font-weight: 600; }}"
        )


class LogView(QPlainTextEdit):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("LogView")
        self.setReadOnly(True)
        self.setMaximumBlockCount(4000)
        self.setFont(QFont("Cascadia Mono", 9))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def log(self, message: str, level: str = "info") -> None:
        colors = {
            "info": "#9fb0c7",
            "ok": COLORS["green"],
            "warn": COLORS["amber"],
            "error": COLORS["red"],
            "accent": COLORS["accent"],
            "muted": "#6f7a90",
        }
        color = colors.get(level, colors["info"])
        timestamp = time.strftime("%H:%M:%S")
        safe = html.escape(str(message))
        self.appendHtml(
            f'<span style="color:#56617a">[{timestamp}]</span> '
            f'<span style="color:{color}">{safe}</span>'
        )
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())


class KeyValueRow(QWidget):
    def __init__(self, key: str, value: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        key_label = QLabel(key)
        key_label.setObjectName("Muted")
        key_label.setFixedWidth(84)
        value_label = QLabel(value)
        value_label.setObjectName("Tiny")
        value_label.setWordWrap(True)
        value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(key_label, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(value_label, 1)
        self.value_label = value_label

    def set_value(self, value: str) -> None:
        self.value_label.setText(value)
