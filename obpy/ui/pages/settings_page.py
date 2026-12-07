"""设置页面。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ... import APP_NAME, __version__
from ...paths import DATA_DIR
from ..state import AppState
from ..widgets import Card, KeyValueRow


class SettingsPage(QWidget):
    settings_saved = Signal()
    results_cleared = Signal()

    def __init__(self, state: AppState, parent=None):
        super().__init__(parent)
        self.state = state
        self._build_ui()
        self.load_from_state()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(12)
        title = QLabel("设置")
        title.setObjectName("PageTitle")
        sub = QLabel("数据存储、默认参数与代理检测配置")
        sub.setObjectName("PageSub")
        root.addWidget(title)
        root.addWidget(sub)

        storage_card = Card("结果库")
        form = QFormLayout()
        form.setSpacing(9)
        db_row = QHBoxLayout()
        self.db_edit = QLineEdit()
        db_row.addWidget(self.db_edit, 1)
        browse = QPushButton("选择…")
        browse.setObjectName("GhostButton")
        browse.clicked.connect(self._browse_db)
        db_row.addWidget(browse)
        form.addRow("SQLite 路径", db_row)
        self.db_stats = QLabel("—")
        self.db_stats.setObjectName("Tiny")
        form.addRow("", self.db_stats)
        storage_card.add_layout(form)
        storage_actions = QHBoxLayout()
        open_btn = QPushButton("打开数据目录")
        open_btn.setObjectName("GhostButton")
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(DATA_DIR))))
        clear_btn = QPushButton("清空全部结果")
        clear_btn.setObjectName("DangerButton")
        clear_btn.clicked.connect(self._clear_results)
        storage_actions.addWidget(open_btn)
        storage_actions.addStretch(1)
        storage_actions.addWidget(clear_btn)
        storage_card.add_layout(storage_actions)
        root.addWidget(storage_card)

        defaults_card = Card("默认参数")
        dform = QFormLayout()
        dform.setSpacing(9)
        self.concurrency_spin = QSpinBox()
        self.concurrency_spin.setRange(1, 2000)
        dform.addRow("默认并发数", self.concurrency_spin)
        self.check_url_edit = QLineEdit()
        self.check_url_edit.setPlaceholderText("代理检测 URL，例如 https://api.ipify.org?format=json")
        dform.addRow("代理检测 URL", self.check_url_edit)
        self.save_invalid_check = QCheckBox("默认保存无效/错误结果（会增加数据库体积）")
        dform.addRow("", self.save_invalid_check)
        defaults_card.add_layout(dform)
        save_btn = QPushButton("保存设置")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self.save)
        defaults_card.add(save_btn)
        root.addWidget(defaults_card)

        about_card = Card("关于")
        about = QLabel(
            f"<b>{APP_NAME}</b> v{__version__}<br><br>"
            "OpenBullet 风格的 Python 异步接口测试 / 账号检测工具。使用 libcurl(curl_cffi) 作为 HTTP 引擎，"
            "支持 HTTP/HTTPS/SOCKS4/SOCKS5 代理、并发调度、SQLite 结果库与可配置的加解密流水线。<br><br>"
            "<span style='color:#f59e0b'>仅用于测试你拥有或已获授权的账号与服务。请遵守目标服务条款和当地法律，"
            "不要用于未经授权的凭据填充、撞库或攻击行为。</span>"
        )
        about.setWordWrap(True)
        about.setObjectName("Muted")
        about_card.add(about)
        root.addWidget(about_card)
        root.addStretch(1)

    def load_from_state(self) -> None:
        s = self.state.settings
        self.db_edit.setText(str(s.db_path))
        self.concurrency_spin.setValue(max(1, s.concurrency))
        self.check_url_edit.setText(s.proxy_check_url)
        self.save_invalid_check.setChecked(s.save_invalid)
        self._refresh_db_stats()

    def _refresh_db_stats(self) -> None:
        try:
            counts = self.state.storage.status_counts()
            size = self.state.storage.db_size()
            total = counts.get("all", 0)
            self.db_stats.setText(
                f"{total} 条结果 · 付费 {counts.get('paid', 0)} · 免费 {counts.get('free', 0)} · "
                f"无效 {counts.get('invalid', 0)} · 文件 {_human_size(size)}"
            )
        except Exception as exc:  # noqa: BLE001
            self.db_stats.setText(f"读取数据库失败：{exc}")

    def _browse_db(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "选择 SQLite 结果库", self.db_edit.text(),
                                              "SQLite (*.db *.sqlite);;所有文件 (*)")
        if path:
            self.db_edit.setText(path)

    def save(self) -> None:
        s = self.state.settings
        new_db = self.db_edit.text().strip()
        if not new_db:
            QMessageBox.warning(self, "路径为空", "请填写 SQLite 结果库路径。")
            return
        db_changed = Path(new_db).resolve() != Path(s.db_path).resolve()
        s.db_path = new_db
        s.concurrency = self.concurrency_spin.value()
        s.proxy_check_url = self.check_url_edit.text().strip() or s.proxy_check_url
        s.save_invalid = self.save_invalid_check.isChecked()
        s.save()
        if db_changed:
            try:
                self.state.reload_storage(new_db)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.critical(self, "切换结果库失败", str(exc))
                return
        self._refresh_db_stats()
        self.settings_saved.emit()
        QMessageBox.information(self, "已保存", "设置已保存。")

    def _clear_results(self) -> None:
        answer = QMessageBox.question(self, "清空结果", "确定删除结果库中的全部记录？此操作不可撤销。")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.state.storage.clear_results()
        self._refresh_db_stats()
        self.results_cleared.emit()


def _human_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / 1024 / 1024:.1f} MB"
