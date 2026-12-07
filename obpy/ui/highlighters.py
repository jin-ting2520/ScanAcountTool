"""配置/请求编辑器的变量引用高亮。"""

from __future__ import annotations

import re

from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat, QTextDocument

_TEMPLATE_RE = re.compile(r"\$\{[^{}\n]*\}|(?<!\$)\{[A-Za-z_][A-Za-z0-9_]*\}")


class TemplateHighlighter(QSyntaxHighlighter):
    """高亮 `${host}`、`${md5(password)}` 以及简写 `{host}` 这类模板变量。"""

    def __init__(self, document: QTextDocument, parent=None):
        super().__init__(document)
        if parent is not None:
            self.setParent(parent)
        self._format = QTextCharFormat()
        self._format.setForeground(QColor("#67e8f9"))
        self._format.setBackground(QColor("#12313f"))
        self._format.setFontWeight(QFont.Weight.Bold)

    def highlightBlock(self, text: str) -> None:  # noqa: N802
        for match in _TEMPLATE_RE.finditer(text):
            self.setFormat(match.start(), match.end() - match.start(), self._format)
