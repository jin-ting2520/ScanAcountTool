"""从配置编辑器打开的方法选择器：插入内置/自定义片段。"""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QVBoxLayout

from ..core.custom_methods import CustomMethodStore
from .methods_palette import MethodsPalette


class MethodPickerDialog(QDialog):
    def __init__(self, store: CustomMethodStore, parent=None):
        super().__init__(parent)
        self.setWindowTitle("常用方法")
        self.resize(940, 640)
        self.snippet = ""
        layout = QVBoxLayout(self)
        self.palette = MethodsPalette(store, self, allow_insert=True)
        self.palette.insert_requested.connect(self._selected)
        layout.addWidget(self.palette, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _selected(self, snippet: str) -> None:
        self.snippet = snippet
        self.accept()
