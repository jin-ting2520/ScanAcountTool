"""配置管理页面。"""

from __future__ import annotations

import html
import shutil
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...core.config import ConfigError, load_config
from ...core.util import read_text, safe_filename
from ...paths import CONFIG_DIR
from ..state import AppState
from ..widgets import Card


class ConfigPage(QWidget):
    use_config = Signal(str)

    def __init__(self, state: AppState, parent=None):
        super().__init__(parent)
        self.state = state
        self._build_ui()
        self.state.configs_changed.connect(self.refresh)
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(12)
        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("检测配置")
        title.setObjectName("PageTitle")
        sub = QLabel("查看、校验和导入 OpenBullet 风格的请求脚本（YAML / JSON）")
        sub.setObjectName("PageSub")
        titles.addWidget(title)
        titles.addWidget(sub)
        header.addLayout(titles)
        header.addStretch(1)
        import_btn = QPushButton("导入配置")
        import_btn.setObjectName("PrimaryButton")
        import_btn.clicked.connect(self._import)
        header.addWidget(import_btn)
        root.addLayout(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        left_card = Card("配置列表")
        self.list_widget = QListWidget()
        self.list_widget.currentItemChanged.connect(self._preview)
        self.list_widget.itemDoubleClicked.connect(lambda _: self._use_selected())
        left_card.add(self.list_widget, 1)
        buttons = QHBoxLayout()
        refresh_btn = QPushButton("刷新")
        refresh_btn.setObjectName("GhostButton")
        refresh_btn.clicked.connect(self.state.refresh_configs)
        use_btn = QPushButton("使用此配置")
        use_btn.setObjectName("PrimaryButton")
        use_btn.clicked.connect(self._use_selected)
        folder_btn = QPushButton("打开目录")
        folder_btn.setObjectName("GhostButton")
        folder_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(CONFIG_DIR)))
        )
        buttons.addWidget(refresh_btn)
        buttons.addStretch(1)
        buttons.addWidget(folder_btn)
        buttons.addWidget(use_btn)
        left_card.add_layout(buttons)
        splitter.addWidget(left_card)

        right_card = Card("配置预览")
        self.preview = QTextBrowser()
        self.preview.setOpenExternalLinks(False)
        right_card.add(self.preview, 1)
        splitter.addWidget(right_card)
        splitter.setSizes([330, 800])
        root.addWidget(splitter, 1)

    def refresh(self) -> None:
        selected = self._selected_path()
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for item in self.state.configs:
            label = item["name"] + ("" if item.get("ok") else "  ⚠")
            entry = QListWidgetItem(label)
            entry.setData(Qt.ItemDataRole.UserRole, str(item["path"]))
            entry.setToolTip(item.get("error") or item.get("description") or str(item["path"]))
            self.list_widget.addItem(entry)
        self.list_widget.blockSignals(False)
        target_row = 0
        if selected:
            for row in range(self.list_widget.count()):
                if self.list_widget.item(row).data(Qt.ItemDataRole.UserRole) == selected:
                    target_row = row
                    break
        if self.list_widget.count():
            self.list_widget.setCurrentRow(target_row)
        else:
            self.preview.setHtml('<p style="color:#8b94a7">还没有配置。点击右上角「导入配置」添加。</p>')

    def _selected_path(self) -> str:
        item = self.list_widget.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item else ""

    def _preview(self, current: QListWidgetItem | None, previous=None) -> None:
        if current is None:
            return
        path = Path(str(current.data(Qt.ItemDataRole.UserRole)))
        try:
            config = load_config(path)
        except ConfigError as exc:
            text = (f"<h2 style='color:#ef4444'>配置错误</h2>"
                    f"<p style='color:#8b94a7'>{html.escape(str(path))}</p>"
                    f"<pre style='color:#ffb4b4'>{html.escape(str(exc))}</pre>")
            self.preview.setHtml(text)
            return
        source = read_text(path)
        if len(source) > 30000:
            source = source[:30000] + "\n... [预览截断]"
        tags = " ".join(
            f"<span style='color:#4f8cff;background:#172a4a;padding:1px 6px;border-radius:4px'>{html.escape(tag)}</span>"
            for tag in config.tags
        )
        info = f"""
        <h2 style="color:#f4f6fa;margin-bottom:2px">{html.escape(config.name)}</h2>
        <p style="color:#8b94a7;margin-top:0">v{html.escape(config.version)} · {html.escape(config.author or '未知作者')}
        · {len(config.requests)} 个请求 · SHA256 {config.sha256[:12]}…</p>
        <p>{tags}</p>
        <p style="color:#b8c2d2">{html.escape(config.description or '无描述')}</p>
        <hr style="border-color:#262d39">
        <pre style="color:#c9d1de;font-family:Consolas,monospace;font-size:12px">{html.escape(source)}</pre>
        """
        self.preview.setHtml(info)

    def _use_selected(self) -> None:
        path = self._selected_path()
        if path:
            self.use_config.emit(path)

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入检测配置", str(CONFIG_DIR),
                                              "配置 (*.yaml *.yml *.json);;所有文件 (*)")
        if not path:
            return
        try:
            config = load_config(path)
        except ConfigError as exc:
            QMessageBox.critical(self, "配置无效", str(exc))
            return
        target = CONFIG_DIR / f"{safe_filename(config.name, Path(path).stem)}.yaml"
        try:
            if Path(path).resolve() != target.resolve():
                shutil.copyfile(path, target)
        except OSError as exc:
            QMessageBox.critical(self, "导入失败", str(exc))
            return
        self.state.refresh_configs()
        self.state.settings.last_config = str(target)
        self.state.settings.save()
        for row in range(self.list_widget.count()):
            if self.list_widget.item(row).data(Qt.ItemDataRole.UserRole) == str(target):
                self.list_widget.setCurrentRow(row)
                break
