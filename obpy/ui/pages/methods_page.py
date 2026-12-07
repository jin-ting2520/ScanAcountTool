"""常用方法页面：内置表达式参考与自定义 Python 方法管理。"""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ..methods_palette import MethodsPalette
from ..state import AppState


class MethodsPage(QWidget):
    def __init__(self, state: AppState, parent=None):
        super().__init__(parent)
        self.state = state
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(12)
        title = QLabel("常用方法")
        title.setObjectName("PageTitle")
        subtitle = QLabel(
            "内置表达式参考与自定义 Python 方法管理；复制片段后在配置列表中使用。"
            "自定义方法保存到 data/custom_methods.json。"
        )
        subtitle.setObjectName("PageSub")
        subtitle.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(subtitle)
        self.palette = MethodsPalette(state.custom_methods, allow_insert=False)
        root.addWidget(self.palette, 1)
