"""可视化配置调试：用一组 combo 真实执行当前配置并显示结果。"""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from ..core.config import Config
from ..core.models import Combo
from .runner_thread import ConfigDebugThread


class ConfigDebugDialog(QDialog):
    def __init__(self, config: Config, parent=None):
        super().__init__(parent)
        self.config = config
        self.thread: ConfigDebugThread | None = None
        self.setWindowTitle(f"调试配置 · {config.name}")
        self.resize(980, 760)
        self._build()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        hint = QLabel(
            "用一组账号真实执行当前配置。username / password 固定来自 combo；"
            "user / pass 是它们的别名。调试不会写入结果库。"
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        root.addWidget(hint)

        form = QFormLayout()
        self.username_edit = QLineEdit("test@example.com")
        self.username_edit.setPlaceholderText("combo 的 username")
        self.password_edit = QLineEdit("test-password")
        self.password_edit.setPlaceholderText("combo 的 password")
        form.addRow("username（combo）", self.username_edit)
        form.addRow("password（combo）", self.password_edit)
        self.extra_edit = QPlainTextEdit()
        self.extra_edit.setPlaceholderText('额外 shared 变量 JSON，可选，例如 {"device_id": "abc"}')
        self.extra_edit.setMaximumHeight(70)
        form.addRow("额外变量", self.extra_edit)
        root.addLayout(form)

        row = QHBoxLayout()
        self.run_btn = QPushButton("开始调试")
        self.run_btn.setObjectName("PrimaryButton")
        self.run_btn.clicked.connect(self._run)
        row.addWidget(self.run_btn)
        self.status_label = QLabel("尚未运行")
        self.status_label.setObjectName("Tiny")
        row.addWidget(self.status_label, 1)
        root.addLayout(row)

        warning = QLabel("调试会真实发送 HTTP 请求；请确认目标 URL 和参数无误。")
        warning.setObjectName("Tiny")
        warning.setStyleSheet("color: #f59e0b;")
        root.addWidget(warning)

        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("调试结果、提取字段、请求轨迹和解码预览会显示在这里")
        root.addWidget(self.output, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _run(self) -> None:
        if self.thread is not None and self.thread.isRunning():
            return
        username = self.username_edit.text().strip()
        if not username:
            QMessageBox.warning(self, "缺少账号", "请填写 username。")
            return
        extra: dict[str, Any] = {}
        text = self.extra_edit.toPlainText().strip()
        if text:
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                QMessageBox.critical(self, "额外变量错误", f"不是合法 JSON：{exc}")
                return
            if not isinstance(data, dict):
                QMessageBox.critical(self, "额外变量错误", "额外变量必须是 JSON 对象。")
                return
            extra = data
        self.output.setPlainText("正在发送请求…")
        self.status_label.setText("运行中…")
        self.run_btn.setEnabled(False)
        thread = ConfigDebugThread(
            self.config,
            Combo(username, self.password_edit.text()),
            extra,
            self,
        )
        thread.debug_finished.connect(self._finished)
        thread.debug_failed.connect(self._failed)
        thread.finished.connect(self._thread_done)
        self.thread = thread
        thread.start()

    def _finished(self, result: Any) -> None:
        details = getattr(result, "details", {}) or {}
        lines = [
            f"状态: {getattr(result, 'status', '')}  /  {getattr(result, 'label', '')}",
            f"原因: {getattr(result, 'reason', '')}",
            f"耗时: {getattr(result, 'elapsed_ms', 0)} ms",
        ]
        error = getattr(result, "error", "")
        if error:
            lines.extend(["", f"错误: {error}"])
        lines.extend([
            "",
            "提取字段:",
            json.dumps(details.get("extracted") or {}, ensure_ascii=False, indent=2),
            "",
            "请求:",
        ])
        for item in details.get("requests") or []:
            lines.append(
                f"[{item.get('id')}] {item.get('method')} {item.get('url')} "
                f"-> {item.get('status_code')}  {item.get('elapsed_ms')} ms"
            )
        traces = getattr(result, "requests", []) or []
        if traces:
            lines.extend(["", "响应/解码预览:"])
            for trace in traces:
                lines.append(
                    f"[{trace.method}] {trace.url} -> {trace.status_code}\n"
                    f"decoded: {trace.decoded_preview[:800]}\n"
                    f"response: {trace.response_preview[:800]}"
                )
        self.output.setPlainText("\n".join(lines))
        self.status_label.setText("完成")

    def _failed(self, message: str) -> None:
        self.output.setPlainText(f"调试失败:\n{message}")
        self.status_label.setText("失败")

    def _thread_done(self) -> None:
        thread = self.thread
        self.thread = None
        if thread is not None:
            thread.deleteLater()
        self.run_btn.setEnabled(True)

    def reject(self) -> None:
        if self.thread is not None and self.thread.isRunning():
            QMessageBox.information(self, "调试进行中", "请等待当前调试完成后再关闭。")
            return
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.thread is not None and self.thread.isRunning():
            QMessageBox.information(self, "调试进行中", "请等待当前调试完成后再关闭。")
            event.ignore()
            return
        event.accept()
