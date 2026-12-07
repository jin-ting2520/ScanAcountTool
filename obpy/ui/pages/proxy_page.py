"""代理池页面。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ...core.proxies import load_proxies, parse_proxy_lines
from ...paths import DATA_DIR
from ..models import ProxyTableModel
from ..runner_thread import FetchTextThread, ProxyCheckThread
from ..state import AppState
from ..widgets import Card


class ProxyPage(QWidget):
    def __init__(self, state: AppState, parent=None):
        super().__init__(parent)
        self.state = state
        self.check_thread: ProxyCheckThread | None = None
        self._fetch_thread: FetchTextThread | None = None
        self._fallback_fetch: FetchTextThread | None = None
        self._build_ui()
        self.state.proxies_changed.connect(self.refresh)
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(12)
        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("代理池")
        title.setObjectName("PageTitle")
        sub = QLabel("支持 HTTP / HTTPS / SOCKS4 / SOCKS5 / SOCKS5H；可从文件、URL 或粘贴导入")
        sub.setObjectName("PageSub")
        titles.addWidget(title)
        titles.addWidget(sub)
        header.addLayout(titles)
        header.addStretch(1)
        import_btn = QPushButton("导入文件")
        import_btn.setObjectName("PrimaryButton")
        import_btn.clicked.connect(self._import_file)
        url_btn = QPushButton("URL 导入")
        url_btn.setObjectName("GhostButton")
        url_btn.clicked.connect(self._import_url)
        paste_btn = QPushButton("粘贴导入")
        paste_btn.setObjectName("GhostButton")
        paste_btn.clicked.connect(self._paste)
        header.addWidget(paste_btn)
        header.addWidget(url_btn)
        header.addWidget(import_btn)
        root.addLayout(header)

        info_card = Card()
        top = QHBoxLayout()
        self.count_label = QLabel("0")
        self.count_label.setObjectName("ValueSmall")
        self.count_hint = QLabel("个代理")
        self.count_hint.setObjectName("Muted")
        top.addWidget(self.count_label)
        top.addWidget(self.count_hint)
        top.addSpacing(24)
        self.alive_label = QLabel("可用 0 · 失败 0 · 未检测 0")
        self.alive_label.setObjectName("Tiny")
        top.addWidget(self.alive_label, 1)
        self.check_btn = QPushButton("检测全部")
        self.check_btn.setObjectName("GhostButton")
        self.check_btn.clicked.connect(self._check_all)
        self.export_btn = QPushButton("导出")
        self.export_btn.setObjectName("GhostButton")
        self.export_btn.clicked.connect(self._export)
        self.clear_btn = QPushButton("清空")
        self.clear_btn.setObjectName("DangerButton")
        self.clear_btn.clicked.connect(self._clear)
        top.addWidget(self.check_btn)
        top.addWidget(self.export_btn)
        top.addWidget(self.clear_btn)
        info_card.add_layout(top)
        self.check_hint = QLabel("检测会通过每个代理访问代理检测 URL，用于确认出口 IP；不会发送账号数据。")
        self.check_hint.setObjectName("Tiny")
        info_card.add(self.check_hint)
        root.addWidget(info_card)

        fallback_card = Card("兜底代理 URL", "运行控制台任务未单独配置代理 URL 时使用；运行时直接请求该地址获取代理")
        fallback_row = QHBoxLayout()
        self.default_url_edit = QLineEdit()
        self.default_url_edit.setPlaceholderText("例如 http://127.0.0.1:5010/get/ 或代理 API 地址")
        fallback_row.addWidget(self.default_url_edit, 1)
        save_default_btn = QPushButton("保存默认 URL")
        save_default_btn.setObjectName("PrimaryButton")
        save_default_btn.clicked.connect(self._save_default_url)
        test_default_btn = QPushButton("测试请求")
        test_default_btn.setObjectName("GhostButton")
        test_default_btn.clicked.connect(self._test_default_url)
        fallback_row.addWidget(save_default_btn)
        fallback_row.addWidget(test_default_btn)
        fallback_card.add_layout(fallback_row)
        self.default_url_status = QLabel("未设置；运行控制台选择「默认代理 URL」时会提示配置。")
        self.default_url_status.setObjectName("Tiny")
        self.default_url_status.setWordWrap(True)
        fallback_card.add(self.default_url_status)
        root.addWidget(fallback_card)

        table_card = Card("代理列表")
        self.model = ProxyTableModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header_view.resizeSection(0, 80)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header_view.resizeSection(2, 70)
        header_view.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header_view.resizeSection(3, 90)
        header_view.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        header_view.resizeSection(4, 90)
        header_view.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        header_view.resizeSection(5, 130)
        header_view.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        header_view.resizeSection(6, 110)
        table_card.add(self.table, 1)
        root.addWidget(table_card, 1)

        note = QLabel(
            "支持的格式：scheme://user:pass@host:port、user:pass@host:port、host:port、host:port:user:pass；"
            "也支持 JSON 数组。SOCKS5H 表示由代理解析域名（推荐，避免本地 DNS 泄露）。"
        )
        note.setObjectName("Tiny")
        note.setWordWrap(True)
        root.addWidget(note)

    def refresh(self) -> None:
        self.model.set_proxies(self.state.proxies)
        self.count_label.setText(str(len(self.state.proxies)))
        self._update_status_label()
        if hasattr(self, "default_url_edit"):
            self.default_url_edit.setText(self.state.settings.default_proxy_url)
            if self.state.settings.default_proxy_url:
                self.default_url_status.setText("运行控制台任务选择「默认代理 URL」且未填写 URL 时，将直接请求此地址。")
            else:
                self.default_url_status.setText("未设置；运行控制台选择「默认代理 URL」时会提示配置。")

    def _save_default_url(self) -> None:
        url = self.default_url_edit.text().strip()
        self.state.settings.default_proxy_url = url
        try:
            self.state.settings.save()
        except OSError as exc:
            QMessageBox.critical(self, "保存失败", str(exc))
            return
        self.default_url_status.setText(
            f"已保存兜底代理 URL：{url}" if url else "已清空兜底代理 URL。"
        )

    def _test_default_url(self) -> None:
        url = self.default_url_edit.text().strip()
        if not url:
            QMessageBox.information(self, "缺少 URL", "请先填写兜底代理 URL。")
            return
        self.default_url_status.setText("正在请求代理 URL…")
        thread = FetchTextThread(url, self)
        thread.fetched.connect(self._default_url_fetched)
        thread.failed.connect(lambda message: self.default_url_status.setText(f"请求失败：{message}"))
        thread.finished.connect(thread.deleteLater)
        self._fallback_fetch = thread
        thread.start()

    def _default_url_fetched(self, text: str) -> None:
        result = parse_proxy_lines(text)
        preview = ", ".join(proxy.masked for proxy in result.proxies[:3])
        self.default_url_status.setText(
            f"请求成功：解析到 {len(result.proxies)} 个代理"
            + (f"（{preview}…）" if preview else "（响应格式可能不兼容）")
            + f"；无法解析 {len(result.errors)} 项。"
        )

    def set_proxies(self, proxies, source: str) -> None:
        self.state.set_proxies(proxies, source=source)

    def _update_status_label(self) -> None:
        total = len(self.state.proxies)
        ok = sum(1 for value in self.model.status.values() if value.get("ok") is True)
        fail = sum(1 for value in self.model.status.values() if value.get("ok") is False)
        untested = max(0, total - ok - fail)
        self.alive_label.setText(f"可用 {ok} · 失败 {fail} · 未检测 {untested}")

    def _after_import(self, result, source: str) -> None:
        self.state.set_proxies(result.proxies, source=source)
        self.count_label.setText(str(len(result.proxies)))
        self._update_status_label()
        if result.errors:
            QMessageBox.warning(
                self, "部分代理未导入",
                f"成功导入 {len(result.proxies)} 个，{len(result.errors)} 行无法解析。\n\n"
                + "\n".join(result.errors[:10]),
            )

    def _import_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择代理文件", str(DATA_DIR),
                                              "文本/JSON (*.txt *.json *.csv);;所有文件 (*)")
        if not path:
            return
        try:
            result = load_proxies(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "读取失败", str(exc))
            return
        self._after_import(result, path)
        self.state.settings.last_proxy = path
        self.state.settings.save()

    def _import_url(self) -> None:
        url, ok = QInputDialog.getText(self, "从 URL 导入代理", "代理源地址：")
        if not ok or not url.strip():
            return
        self.check_hint.setText("正在拉取代理源…")
        thread = FetchTextThread(url.strip(), self)
        thread.fetched.connect(self._url_fetched)
        thread.failed.connect(lambda message: self.check_hint.setText(f"拉取失败：{message}"))
        thread.finished.connect(thread.deleteLater)
        self._fetch_thread = thread
        thread.start()

    def _url_fetched(self, text: str) -> None:
        result = parse_proxy_lines(text)
        self._after_import(result, "URL 导入")
        self.check_hint.setText(f"URL 导入完成：{len(result.proxies)} 个代理。")

    def _paste(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("粘贴代理")
        dialog.resize(600, 430)
        layout = QVBoxLayout(dialog)
        label = QLabel("每行一个代理，例如：\nsocks5://user:pass@1.2.3.4:1080\nhttp://5.6.7.8:8080\n9.9.9.9:3128:user:pass")
        label.setObjectName("Muted")
        layout.addWidget(label)
        editor = QPlainTextEdit()
        editor.setPlaceholderText("粘贴代理列表…")
        layout.addWidget(editor, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        result = parse_proxy_lines(editor.toPlainText())
        self._after_import(result, "粘贴导入")

    def _clear(self) -> None:
        if not self.state.proxies:
            return
        answer = QMessageBox.question(self, "清空代理", f"确定清空 {len(self.state.proxies)} 个代理？")
        if answer == QMessageBox.StandardButton.Yes:
            self.state.clear_proxies()
            self._update_status_label()

    def _check_all(self) -> None:
        if not self.state.proxies:
            QMessageBox.information(self, "没有代理", "请先导入代理。")
            return
        if self.check_thread is not None and self.check_thread.isRunning():
            self.check_thread.cancel()
            self.check_thread.wait(2000)
        for proxy in self.state.proxies:
            self.model.set_checking(proxy, True)
        self.check_btn.setEnabled(False)
        self.check_hint.setText("正在检测代理…")
        self._update_status_label()
        thread = ProxyCheckThread(
            self.state.proxies,
            self.state.settings.proxy_check_url,
            timeout=15.0,
            concurrency=min(30, max(1, len(self.state.proxies))),
            parent=self,
        )
        thread.checked.connect(self._proxy_checked)
        thread.check_finished.connect(self._check_finished)
        thread.check_failed.connect(self._check_failed)
        thread.finished.connect(thread.deleteLater)
        self.check_thread = thread
        thread.start()

    def _proxy_checked(self, proxy, result: dict) -> None:
        self.state.proxy_status[proxy.key] = result
        self.model.update_status(proxy, result)
        self._update_status_label()

    def _check_finished(self, ok: int, total: int) -> None:
        self.check_btn.setEnabled(True)
        self.check_hint.setText(f"检测完成：可用 {ok}/{total}。")
        self.check_thread = None

    def _check_failed(self, message: str) -> None:
        self.check_btn.setEnabled(True)
        self.check_hint.setText(f"检测失败：{message}")
        self.check_thread = None

    def _export(self) -> None:
        if not self.state.proxies:
            QMessageBox.information(self, "没有代理", "没有可导出的代理。")
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出代理", str(DATA_DIR / "proxies.txt"),
                                              "文本 (*.txt)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as handle:
                for proxy in self.state.proxies:
                    handle.write(proxy.url + "\n")
            self.check_hint.setText(f"已导出 {len(self.state.proxies)} 个代理到 {Path(path).name}")
        except OSError as exc:
            QMessageBox.critical(self, "导出失败", str(exc))
