"""结果查询与导出页面。"""

from __future__ import annotations

import html
import json
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableView,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...core.util import json_dumps
from ...paths import EXPORT_DIR
from ..models import ResultTableModel
from ..state import AppState
from ..widgets import Badge, Card


class ResultsPage(QWidget):
    def __init__(self, state: AppState, parent=None):
        super().__init__(parent)
        self.state = state
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(12)
        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("结果库")
        title.setObjectName("PageTitle")
        sub = QLabel("检测结果持久化在本地 SQLite；成功账号默认自动保存")
        sub.setObjectName("PageSub")
        titles.addWidget(title)
        titles.addWidget(sub)
        header.addLayout(titles)
        header.addStretch(1)
        self.total_badge = Badge("0 条", "info")
        header.addWidget(self.total_badge)
        root.addLayout(header)

        filter_card = Card()
        filters = QHBoxLayout()
        filters.setSpacing(8)
        self.status_combo = QComboBox()
        for label, value in [("全部", "all"), ("有效付费", "paid"), ("免费无效", "free"),
                             ("无效", "invalid"), ("错误", "error"), ("重试", "retry"),
                             ("命中", "hit")]:
            self.status_combo.addItem(label, value)
        self.status_combo.currentIndexChanged.connect(self.refresh)
        filters.addWidget(QLabel("类型"))
        filters.addWidget(self.status_combo)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索账号 / 说明…")
        self.search_edit.returnPressed.connect(self.refresh)
        filters.addWidget(self.search_edit, 1)
        self.show_password_check = QCheckBox("显示密码")
        self.show_password_check.toggled.connect(self._toggle_password)
        filters.addWidget(self.show_password_check)
        refresh_btn = QPushButton("刷新")
        refresh_btn.setObjectName("GhostButton")
        refresh_btn.clicked.connect(self.refresh)
        filters.addWidget(refresh_btn)
        filter_card.add_layout(filters)
        root.addWidget(filter_card)

        action_row = QHBoxLayout()
        self.count_label = QLabel("0 条结果")
        self.count_label.setObjectName("Tiny")
        action_row.addWidget(self.count_label, 1)
        copy_btn = QPushButton("复制选中")
        copy_btn.setObjectName("GhostButton")
        copy_btn.clicked.connect(self._copy_selected)
        delete_btn = QPushButton("删除选中")
        delete_btn.setObjectName("GhostButton")
        delete_btn.clicked.connect(self._delete_selected)
        export_csv = QPushButton("导出 CSV")
        export_csv.setObjectName("GhostButton")
        export_csv.clicked.connect(self._export_csv)
        export_txt = QPushButton("导出付费 TXT")
        export_txt.setObjectName("PrimaryButton")
        export_txt.clicked.connect(self._export_txt)
        action_row.addWidget(copy_btn)
        action_row.addWidget(delete_btn)
        action_row.addWidget(export_csv)
        action_row.addWidget(export_txt)
        root.addLayout(action_row)

        table_card = Card("结果明细", "双击查看请求轨迹")
        self.model = ResultTableModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.table.doubleClicked.connect(self._show_detail)
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header_view.resizeSection(1, 110)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header_view.resizeSection(2, 100)
        header_view.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        header_view.resizeSection(4, 140)
        header_view.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        header_view.resizeSection(5, 80)
        header_view.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        header_view.resizeSection(6, 130)
        table_card.add(self.table, 1)
        root.addWidget(table_card, 1)

    def refresh(self) -> None:
        status = self.status_combo.currentData() or "all"
        search = self.search_edit.text().strip()
        try:
            rows = self.state.storage.query_results(status=status, search=search, limit=2000)
            total = self.state.storage.count_results(status=status, search=search)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "查询失败", str(exc))
            return
        self.model.set_rows(rows)
        self.model.set_show_password(self.show_password_check.isChecked())
        self.count_label.setText(f"显示 {len(rows)} 条 · 共 {total} 条")
        self.total_badge.set_status("info", f"{total} 条")

    def _toggle_password(self, checked: bool) -> None:
        self.model.set_show_password(checked)

    def _selected_rows(self) -> list[dict]:
        rows = []
        for index in self.table.selectionModel().selectedRows():
            item = self.model.row_at(index.row())
            if item:
                rows.append(item)
        return rows

    def _copy_selected(self) -> None:
        rows = self._selected_rows()
        if not rows:
            QMessageBox.information(self, "未选择", "请先选择结果行。")
            return
        from PySide6.QtWidgets import QApplication

        text = "\n".join(f"{row['username']}:{row['password']}" for row in rows)
        QApplication.clipboard().setText(text)
        self.count_label.setText(f"已复制 {len(rows)} 条到剪贴板")

    def _delete_selected(self) -> None:
        rows = self._selected_rows()
        if not rows:
            return
        answer = QMessageBox.question(self, "删除结果", f"确定删除选中的 {len(rows)} 条结果？")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.state.storage.delete_rows(row["id"] for row in rows)
        self.refresh()

    def _export_csv(self) -> None:
        default = EXPORT_DIR / time.strftime("results_%Y%m%d_%H%M%S.csv")
        path, _ = QFileDialog.getSaveFileName(self, "导出 CSV", str(default), "CSV (*.csv)")
        if not path:
            return
        count = self.state.storage.export_csv(
            path,
            status=self.status_combo.currentData() or "all",
            search=self.search_edit.text().strip(),
        )
        QMessageBox.information(self, "导出完成", f"已导出 {count} 条到：\n{path}")

    def _export_txt(self) -> None:
        default = EXPORT_DIR / time.strftime("paid_%Y%m%d_%H%M%S.txt")
        path, _ = QFileDialog.getSaveFileName(self, "导出付费账号", str(default), "文本 (*.txt)")
        if not path:
            return
        count = self.state.storage.export_txt(path, status="paid")
        QMessageBox.information(self, "导出完成", f"已导出 {count} 个有效付费账号到：\n{path}")

    def _show_detail(self, index) -> None:
        row = self.model.row_at(index.row())
        if row:
            ResultDetailDialog(row, self).exec()


class ResultDetailDialog(QDialog):
    def __init__(self, row: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"账号详情 · {row.get('username', '')}")
        self.resize(820, 620)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        tabs.addTab(self._overview(row), "概览")
        tabs.addTab(self._requests(row), "请求轨迹")
        tabs.addTab(self._raw(row), "原始 JSON")
        layout.addWidget(tabs, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

    @staticmethod
    def _browser() -> QTextBrowser:
        browser = QTextBrowser()
        browser.setOpenExternalLinks(False)
        return browser

    def _overview(self, row: dict) -> QWidget:
        browser = self._browser()
        status = row.get("status", "")
        details = row.get("details") or {}
        extracted = details.get("extracted") if isinstance(details, dict) else {}
        lines = [
            f"<h2 style='color:#f4f6fa'>{html.escape(str(row.get('username', '')))}</h2>",
            f"<p style='color:#8b94a7'>状态：{html.escape(str(row.get('label') or status))} · "
            f"{html.escape(str(row.get('created_at', '')))}</p>",
            f"<p style='color:#b8c2d2'>{html.escape(str(row.get('reason') or ''))}</p>",
            "<hr style='border-color:#262d39'>",
            "<table style='color:#c9d1de;border-collapse:collapse' cellpadding='5'>",
            f"<tr><td style='color:#8b94a7'>密码</td><td>{html.escape(str(row.get('password', '')))}</td></tr>",
            f"<tr><td style='color:#8b94a7'>代理</td><td>{html.escape(str(row.get('proxy') or '直连'))}</td></tr>",
            f"<tr><td style='color:#8b94a7'>耗时</td><td>{row.get('elapsed_ms', 0)} ms</td></tr>",
            f"<tr><td style='color:#8b94a7'>配置</td><td>{html.escape(str(row.get('config_name', '')))}</td></tr>",
            "</table>",
        ]
        if extracted:
            lines.append("<h3 style='color:#c8d0de'>提取字段</h3>")
            lines.append(f"<pre style='color:#9fb0c7;font-family:Consolas,monospace'>"
                         f"{html.escape(json_dumps(extracted, indent=2))}</pre>")
        output = details.get("output") if isinstance(details, dict) else None
        if output is not None:
            lines.append("<h3 style='color:#c8d0de'>自定义输出</h3>")
            rendered = output if isinstance(output, str) else json_dumps(output, indent=2)
            lines.append(f"<pre style='color:#c9d1de;font-family:Consolas,monospace;white-space:pre-wrap'>"
                         f"{html.escape(rendered)}</pre>")
        browser.setHtml("".join(lines))
        return browser

    def _requests(self, row: dict) -> QWidget:
        browser = self._browser()
        parts = []
        for index, trace in enumerate(row.get("requests") or [], start=1):
            parts.append(
                f"<h3 style='color:#f4f6fa'>#{index} {html.escape(str(trace.get('method', '')))} "
                f"{html.escape(str(trace.get('url', '')))}</h3>"
                f"<p style='color:#8b94a7'>HTTP {trace.get('status_code', 0)} · "
                f"{trace.get('elapsed_ms', 0)} ms</p>"
                f"<pre style='color:#9fb0c7;font-family:Consolas,monospace;white-space:pre-wrap'>"
                f"{html.escape(str(trace.get('decoded_preview') or trace.get('response_preview') or ''))}</pre>"
                "<hr style='border-color:#262d39'>"
            )
        browser.setHtml("".join(parts) or "<p style='color:#8b94a7'>没有请求轨迹</p>")
        return browser

    def _raw(self, row: dict) -> QWidget:
        browser = self._browser()
        browser.setPlainText(json.dumps(row, ensure_ascii=False, indent=2, default=str))
        return browser
