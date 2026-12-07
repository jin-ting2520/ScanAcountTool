"""可视化编辑器的模块选择弹窗。"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)


class ChoiceDialog(QDialog):
    def __init__(self, title: str, subtitle: str, options: list[dict[str, Any]], parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(520, 440)
        self.options = options
        self.selected: str = ""
        layout = QVBoxLayout(self)
        heading = QLabel(title)
        heading.setObjectName("PageTitle")
        layout.addWidget(heading)
        sub = QLabel(subtitle)
        sub.setObjectName("Muted")
        sub.setWordWrap(True)
        layout.addWidget(sub)
        self.list_widget = QListWidget()
        for option in options:
            entry = QListWidgetItem(f"{option.get('icon', '•')}  {option['title']}\n    {option['desc']}")
            entry.setData(Qt.ItemDataRole.UserRole, option["value"])
            size = entry.sizeHint()
            size.setHeight(max(46, size.height() + 18))
            entry.setSizeHint(size)
            self.list_widget.addItem(entry)
        self.list_widget.currentRowChanged.connect(self._on_row)
        self.list_widget.itemDoubleClicked.connect(lambda _: self.accept())
        layout.addWidget(self.list_widget, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("选择")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        if options:
            self.list_widget.setCurrentRow(0)
            self.selected = options[0]["value"]

    def _on_row(self, row: int) -> None:
        if 0 <= row < len(self.options):
            self.selected = self.options[row]["value"]
