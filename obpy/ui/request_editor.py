"""单个请求的可视化编辑控件。"""

from __future__ import annotations

import copy
import json
from typing import Any
from urllib.parse import urlencode

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .config_dialogs import DecodeStepDialog, ExtractRuleDialog, RuleDialog
from .highlighters import TemplateHighlighter


def _small_button(text: str) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("GhostButton")
    button.setFixedHeight(28)
    return button


def _table(headers: list[str], editable: bool = False) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setEditTriggers(
        QTableWidget.EditTrigger.DoubleClicked
        if editable
        else QTableWidget.EditTrigger.NoEditTriggers
    )
    if len(headers) == 2:
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
    elif len(headers) >= 3:
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(len(headers) - 1, QHeaderView.ResizeMode.Stretch)
    return table


def _set_item(table: QTableWidget, row: int, column: int, value: Any) -> None:
    item = QTableWidgetItem("" if value is None else str(value))
    if column == 0:
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    table.setItem(row, column, item)


class RequestEditor(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._loading = False
        self.data: dict[str, Any] = {}
        self.decode_steps: list[dict[str, Any]] = []
        self.extract_rules: dict[str, Any] = {}
        self.checks: list[dict[str, Any]] = []
        self._build()
        self._connect_changes()

    # ------------------------------------------------------------------ UI

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        basic = QGroupBox("请求基本设置")
        grid = QGridLayout(basic)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(7)
        self.id_edit = QLineEdit()
        self.id_edit.setPlaceholderText("request_1")
        self.method_combo = QComboBox()
        self.method_combo.addItems(["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
        self.url_edit = QPlainTextEdit()
        self.url_edit.setPlaceholderText("https://api.example.com/login?x=${...}")
        self.url_edit.setMaximumHeight(58)
        self.url_highlighter = TemplateHighlighter(self.url_edit.document(), self)
        self.body_type_combo = QComboBox()
        for label, value in [("自动", "auto"), ("表单 form", "form"), ("JSON", "json"), ("原始 raw", "raw")]:
            self.body_type_combo.addItem(label, value)
        self.body_edit = QPlainTextEdit()
        self.body_edit.setPlaceholderText('表单：user=${username}&pass=${md5(password)}\nJSON：{"user": "${username}"}')
        self.body_edit.setMaximumHeight(100)
        self.body_highlighter = TemplateHighlighter(self.body_edit.document(), self)
        self.body_error = QLabel("")
        self.body_error.setObjectName("Tiny")
        self.body_error.setStyleSheet("color: #f59e0b;")
        self.body_error.setWordWrap(True)
        grid.addWidget(QLabel("ID"), 0, 0)
        grid.addWidget(self.id_edit, 0, 1)
        grid.addWidget(QLabel("方法"), 0, 2)
        grid.addWidget(self.method_combo, 0, 3)
        grid.addWidget(QLabel("URL"), 1, 0, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(self.url_edit, 1, 1, 1, 3)
        grid.addWidget(QLabel("Body"), 2, 0, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(self.body_type_combo, 2, 1)
        grid.addWidget(self.body_edit, 3, 1, 1, 3)
        grid.addWidget(self.body_error, 4, 1, 1, 3)
        root.addWidget(basic)
        combo_hint = QLabel(
            "固定变量：username / password 来自当前 combo，user / pass 是别名；"
            "解码后的响应可用 decoded / data，HTTP 状态可用 http_status。"
        )
        combo_hint.setObjectName("Tiny")
        combo_hint.setWordWrap(True)
        root.addWidget(combo_hint)

        advanced = QGroupBox("请求选项")
        agrid = QGridLayout(advanced)
        agrid.setHorizontalSpacing(8)
        agrid.setVerticalSpacing(7)
        self.timeout_spin = QDoubleSpinBox()
        self.timeout_spin.setRange(0, 600)
        self.timeout_spin.setDecimals(1)
        self.timeout_spin.setSpecialValueText("继承")
        self.retries_spin = QSpinBox()
        self.retries_spin.setRange(-1, 20)
        self.retries_spin.setSpecialValueText("继承")
        self.retries_spin.setValue(-1)
        self.retry_delay_spin = QDoubleSpinBox()
        self.retry_delay_spin.setRange(0, 60)
        self.retry_delay_spin.setDecimals(2)
        self.retry_delay_spin.setSpecialValueText("继承")
        self.verify_combo = QComboBox()
        for label, value in [("继承", None), ("校验证书", True), ("跳过校验", False)]:
            self.verify_combo.addItem(label, value)
        self.redirect_combo = QComboBox()
        for label, value in [("继承", None), ("跟随", True), ("不跟随", False)]:
            self.redirect_combo.addItem(label, value)
        self.impersonate_combo = QComboBox()
        self.impersonate_combo.setEditable(True)
        for value in ["", "chrome", "chrome110", "firefox", "safari", "edge101"]:
            self.impersonate_combo.addItem(value or "不启用", value)
        self.http_version_combo = QComboBox()
        for label, value in [("自动", ""), ("HTTP/1.1", "v1.1"), ("HTTP/2", "v2"), ("HTTP/3", "v3")]:
            self.http_version_combo.addItem(label, value)
        self.on_decode_error_combo = QComboBox()
        for label, value in [("error", "error"), ("retry", "retry"), ("invalid", "invalid")]:
            self.on_decode_error_combo.addItem(label, value)
        self.save_response_check = QCheckBox("保存原始响应到上下文")
        agrid.addWidget(QLabel("超时"), 0, 0)
        agrid.addWidget(self.timeout_spin, 0, 1)
        agrid.addWidget(QLabel("重试"), 0, 2)
        agrid.addWidget(self.retries_spin, 0, 3)
        agrid.addWidget(QLabel("重试间隔"), 0, 4)
        agrid.addWidget(self.retry_delay_spin, 0, 5)
        agrid.addWidget(QLabel("TLS"), 1, 0)
        agrid.addWidget(self.verify_combo, 1, 1)
        agrid.addWidget(QLabel("重定向"), 1, 2)
        agrid.addWidget(self.redirect_combo, 1, 3)
        agrid.addWidget(QLabel("TLS 指纹"), 1, 4)
        agrid.addWidget(self.impersonate_combo, 1, 5)
        agrid.addWidget(QLabel("HTTP 版本"), 2, 0)
        agrid.addWidget(self.http_version_combo, 2, 1)
        agrid.addWidget(QLabel("解码失败"), 2, 2)
        agrid.addWidget(self.on_decode_error_combo, 2, 3)
        agrid.addWidget(self.save_response_check, 2, 4, 1, 2)
        root.addWidget(advanced)

        pairs = QHBoxLayout()
        pairs.setSpacing(10)
        headers_group = QGroupBox("请求头 Headers")
        headers_layout = QVBoxLayout(headers_group)
        self.headers_table = _table(["键", "值"], editable=True)
        self.headers_table.setMinimumHeight(110)
        headers_layout.addWidget(self.headers_table)
        row = QHBoxLayout()
        add_header = _small_button("+ 添加")
        add_header.clicked.connect(lambda: self._add_pair(self.headers_table))
        del_header = _small_button("删除")
        del_header.clicked.connect(lambda: self._remove_rows(self.headers_table))
        row.addWidget(add_header)
        row.addWidget(del_header)
        row.addStretch(1)
        headers_layout.addLayout(row)
        pairs.addWidget(headers_group, 1)

        params_group = QGroupBox("Query 参数")
        params_layout = QVBoxLayout(params_group)
        self.params_table = _table(["键", "值"], editable=True)
        self.params_table.setMinimumHeight(110)
        params_layout.addWidget(self.params_table)
        row = QHBoxLayout()
        add_param = _small_button("+ 添加")
        add_param.clicked.connect(lambda: self._add_pair(self.params_table))
        del_param = _small_button("删除")
        del_param.clicked.connect(lambda: self._remove_rows(self.params_table))
        row.addWidget(add_param)
        row.addWidget(del_param)
        row.addStretch(1)
        params_layout.addLayout(row)
        pairs.addWidget(params_group, 1)
        root.addLayout(pairs)

        decode_group = QGroupBox("解析 / 解码流水线 Decode")
        decode_layout = QVBoxLayout(decode_group)
        self.decode_table = _table(["类型", "方向/模式", "参数", "保存为"])
        self.decode_table.setMinimumHeight(120)
        self.decode_table.doubleClicked.connect(self._edit_decode)
        decode_layout.addWidget(self.decode_table)
        row = QHBoxLayout()
        for label, slot in [("+ 添加", self._add_decode), ("编辑", self._edit_decode),
                            ("删除", self._remove_decode), ("上移", lambda: self._move_decode(-1)),
                            ("下移", lambda: self._move_decode(1))]:
            button = _small_button(label)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch(1)
        decode_layout.addLayout(row)
        root.addWidget(decode_group)

        extract_group = QGroupBox("解析提取 Extract")
        extract_layout = QVBoxLayout(extract_group)
        self.extract_table = _table(["名称", "方式", "表达式"])
        self.extract_table.setMinimumHeight(110)
        self.extract_table.doubleClicked.connect(self._edit_extract)
        extract_layout.addWidget(self.extract_table)
        row = QHBoxLayout()
        for label, slot in [("+ 添加", self._add_extract), ("编辑", self._edit_extract),
                            ("删除", self._remove_extract)]:
            button = _small_button(label)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch(1)
        extract_layout.addLayout(row)
        root.addWidget(extract_group)

        checks_group = QGroupBox("断言 Assertions")
        checks_layout = QVBoxLayout(checks_group)
        self.checks_table = _table(["条件", "结果", "标签", "停止", "原因"])
        self.checks_table.setMinimumHeight(130)
        self.checks_table.doubleClicked.connect(self._edit_check)
        checks_layout.addWidget(self.checks_table)
        row = QHBoxLayout()
        for label, slot in [("+ 添加", self._add_check), ("编辑", self._edit_check),
                            ("删除", self._remove_check), ("上移", lambda: self._move_check(-1)),
                            ("下移", lambda: self._move_check(1))]:
            button = _small_button(label)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch(1)
        checks_layout.addLayout(row)
        root.addWidget(checks_group)

    def _connect_changes(self) -> None:
        for widget in (self.id_edit, self.body_edit, self.url_edit, self.body_error):
            if isinstance(widget, QPlainTextEdit):
                widget.textChanged.connect(self._emit_changed)
            elif isinstance(widget, QLineEdit):
                widget.textChanged.connect(self._emit_changed)
        for widget in (self.method_combo, self.body_type_combo, self.verify_combo,
                       self.redirect_combo, self.http_version_combo, self.on_decode_error_combo):
            widget.currentIndexChanged.connect(self._emit_changed)
        self.impersonate_combo.currentTextChanged.connect(self._emit_changed)
        for widget in (self.timeout_spin, self.retries_spin, self.retry_delay_spin):
            widget.valueChanged.connect(self._emit_changed)
        self.save_response_check.toggled.connect(self._emit_changed)
        self.headers_table.itemChanged.connect(self._table_changed)
        self.params_table.itemChanged.connect(self._table_changed)
        self.body_edit.textChanged.connect(self._update_body_hint)
        self.body_type_combo.currentIndexChanged.connect(self._update_body_hint)

    def _emit_changed(self, *_args) -> None:
        if not self._loading:
            self.changed.emit()

    def _table_changed(self, _item) -> None:
        self._emit_changed()

    # ------------------------------------------------------------------ load

    def load(self, data: dict[str, Any]) -> None:
        self._loading = True
        try:
            self.data = copy.deepcopy(data)
            self.decode_steps = [dict(item) for item in (self.data.get("decode") or [])]
            self.extract_rules = dict(self.data.get("extract") or {})
            self.checks = [dict(item) for item in (self.data.get("checks") or [])]
            self.id_edit.setText(str(self.data.get("id") or ""))
            self.id_edit.setCursorPosition(0)
            method = str(self.data.get("method") or "GET").upper()
            index = self.method_combo.findText(method)
            self.method_combo.setCurrentIndex(max(0, index))
            self.url_edit.setPlainText(str(self.data.get("url") or ""))
            body_type = str(self.data.get("body_type") or "auto").lower()
            index = self.body_type_combo.findData(body_type)
            self.body_type_combo.setCurrentIndex(max(0, index))
            body = self.data.get("body")
            if isinstance(body, (dict, list)):
                if body_type == "form":
                    body_text = urlencode(body, doseq=True)
                else:
                    body_text = json.dumps(body, ensure_ascii=False, indent=2)
            else:
                body_text = "" if body is None else str(body)
            self.body_edit.setPlainText(body_text)
            self.timeout_spin.setValue(float(self.data.get("timeout") or 0))
            self.retries_spin.setValue(int(self.data["retries"]) if self.data.get("retries") is not None else -1)
            self.retry_delay_spin.setValue(float(self.data.get("retry_delay") or 0))
            self._set_optional_combo(self.verify_combo, self.data.get("verify_tls"))
            self._set_optional_combo(self.redirect_combo, self.data.get("follow_redirects"))
            self._set_combo_value(self.impersonate_combo, str(self.data.get("impersonate") or ""))
            self._set_combo_value(self.http_version_combo, str(self.data.get("http_version") or ""))
            self._set_combo_value(self.on_decode_error_combo, str(self.data.get("on_decode_error") or "error"))
            self.save_response_check.setChecked(bool(self.data.get("save_response")))
            self._fill_pairs(self.headers_table, self.data.get("headers") or {})
            self._fill_pairs(self.params_table, self.data.get("params") or {})
            self._refresh_decode_table()
            self._refresh_extract_table()
            self._refresh_checks_table()
            self._update_body_hint()
        finally:
            self._loading = False

    @staticmethod
    def _set_optional_combo(combo: QComboBox, value: Any) -> None:
        index = combo.findData(value)
        if index < 0:
            index = 0
        combo.setCurrentIndex(index)

    @staticmethod
    def _set_combo_value(combo: QComboBox, value: str) -> None:
        index = combo.findData(value)
        if index < 0 and combo.isEditable():
            combo.setEditText(value)
        else:
            combo.setCurrentIndex(max(0, index))

    # ------------------------------------------------------------------ collect

    def collect(self) -> dict[str, Any]:
        data = copy.deepcopy(self.data)
        data["id"] = self.id_edit.text().strip() or "request"
        data["method"] = str(self.method_combo.currentText()).upper()
        data["url"] = self.url_edit.toPlainText().strip()
        data["body_type"] = str(self.body_type_combo.currentData() or "auto")
        body_text = self.body_edit.toPlainText()
        if body_text.strip():
            if data["body_type"] == "json":
                try:
                    data["body"] = json.loads(body_text)
                except json.JSONDecodeError:
                    data["body"] = body_text
            else:
                data["body"] = body_text
        else:
            data.pop("body", None)
        headers = self._read_pairs(self.headers_table)
        params = self._read_pairs(self.params_table)
        data["headers"] = headers
        data["params"] = params
        optional = {
            "timeout": self.timeout_spin.value(),
            "retries": self.retries_spin.value(),
            "retry_delay": self.retry_delay_spin.value(),
        }
        if optional["timeout"] > 0:
            data["timeout"] = optional["timeout"]
        else:
            data.pop("timeout", None)
        if optional["retries"] >= 0:
            data["retries"] = optional["retries"]
        else:
            data.pop("retries", None)
        if optional["retry_delay"] > 0:
            data["retry_delay"] = optional["retry_delay"]
        else:
            data.pop("retry_delay", None)
        for key, combo in (("verify_tls", self.verify_combo),
                           ("follow_redirects", self.redirect_combo)):
            value = combo.currentData()
            if value is None:
                data.pop(key, None)
            else:
                data[key] = bool(value)
        impersonate = self.impersonate_combo.currentData()
        text = self.impersonate_combo.currentText().strip()
        if impersonate:
            data["impersonate"] = impersonate
        elif text and text != "不启用":
            data["impersonate"] = text
        else:
            data.pop("impersonate", None)
        http_version = self.http_version_combo.currentData()
        if http_version:
            data["http_version"] = http_version
        else:
            data.pop("http_version", None)
        on_decode_error = self.on_decode_error_combo.currentData()
        if on_decode_error and on_decode_error != "error":
            data["on_decode_error"] = on_decode_error
        else:
            data.pop("on_decode_error", None)
        if self.save_response_check.isChecked():
            data["save_response"] = True
        else:
            data.pop("save_response", None)
        data["decode"] = copy.deepcopy(self.decode_steps)
        data["extract"] = copy.deepcopy(self.extract_rules)
        data["checks"] = copy.deepcopy(self.checks)
        self.data = copy.deepcopy(data)
        return data

    def _update_body_hint(self, *_args) -> None:
        if self.body_type_combo.currentData() != "json":
            self.body_error.setText("")
            return
        text = self.body_edit.toPlainText().strip()
        if not text:
            self.body_error.setText("")
            return
        try:
            json.loads(text)
            self.body_error.setText("")
        except json.JSONDecodeError as exc:
            self.body_error.setText(f"JSON 语法错误：{exc.msg}（第 {exc.lineno} 行）")

    # ------------------------------------------------------------------ pairs

    @staticmethod
    def _fill_pairs(table: QTableWidget, data: dict[str, Any]) -> None:
        table.setRowCount(0)
        for key, value in (data or {}).items():
            row = table.rowCount()
            table.insertRow(row)
            table.setItem(row, 0, QTableWidgetItem(str(key)))
            table.setItem(row, 1, QTableWidgetItem("" if value is None else str(value)))

    @staticmethod
    def _read_pairs(table: QTableWidget) -> dict[str, str]:
        result: dict[str, str] = {}
        for row in range(table.rowCount()):
            key_item = table.item(row, 0)
            value_item = table.item(row, 1)
            key = key_item.text().strip() if key_item else ""
            if not key:
                continue
            result[key] = value_item.text() if value_item else ""
        return result

    @staticmethod
    def _add_pair(table: QTableWidget) -> None:
        row = table.rowCount()
        table.insertRow(row)
        table.setItem(row, 0, QTableWidgetItem(""))
        table.setItem(row, 1, QTableWidgetItem(""))
        table.editItem(table.item(row, 0))

    @staticmethod
    def _remove_rows(table: QTableWidget) -> None:
        rows = sorted({index.row() for index in table.selectedIndexes()}, reverse=True)
        for row in rows:
            table.removeRow(row)

    # ------------------------------------------------------------------ decode

    def _refresh_decode_table(self) -> None:
        was_loading = self._loading
        self._loading = True
        try:
            self.decode_table.setRowCount(0)
            for step in self.decode_steps:
                row = self.decode_table.rowCount()
                self.decode_table.insertRow(row)
                kind = str(step.get("type") or "")
                mode = str(step.get("mode") or step.get("cipher") or "")
                params = self._decode_summary(step)
                for column, value in enumerate((kind, mode, params, step.get("save_as", ""))):
                    self.decode_table.setItem(row, column, QTableWidgetItem(str(value)))
        finally:
            self._loading = was_loading

    @staticmethod
    def _decode_summary(step: dict[str, Any]) -> str:
        parts = []
        for key in ("key", "iv", "nonce", "pattern", "old", "input", "output", "padding", "group"):
            value = step.get(key)
            if value not in (None, ""):
                text = str(value)
                if len(text) > 40:
                    text = text[:38] + "…"
                parts.append(f"{key}={text}")
        return ", ".join(parts)

    def _add_decode(self) -> None:
        dialog = DecodeStepDialog(parent=self)
        if dialog.exec():
            self.decode_steps.append(dialog.result_step)
            self._refresh_decode_table()
            self._emit_changed()

    def _edit_decode(self, index=None) -> None:
        row = index.row() if hasattr(index, "row") else self.decode_table.currentRow()
        if not (0 <= row < len(self.decode_steps)):
            return
        dialog = DecodeStepDialog(self.decode_steps[row], parent=self)
        if dialog.exec():
            self.decode_steps[row] = dialog.result_step
            self._refresh_decode_table()
            self._emit_changed()

    def _remove_decode(self) -> None:
        row = self.decode_table.currentRow()
        if 0 <= row < len(self.decode_steps):
            self.decode_steps.pop(row)
            self._refresh_decode_table()
            self._emit_changed()

    def _move_decode(self, offset: int) -> None:
        row = self.decode_table.currentRow()
        target = row + offset
        if 0 <= row < len(self.decode_steps) and 0 <= target < len(self.decode_steps):
            self.decode_steps[row], self.decode_steps[target] = self.decode_steps[target], self.decode_steps[row]
            self._refresh_decode_table()
            self.decode_table.selectRow(target)
            self._emit_changed()

    # ------------------------------------------------------------------ extract

    def _refresh_extract_table(self) -> None:
        was_loading = self._loading
        self._loading = True
        try:
            self.extract_table.setRowCount(0)
            for name, spec in self.extract_rules.items():
                row = self.extract_table.rowCount()
                self.extract_table.insertRow(row)
                mode, text = self._extract_summary(spec)
                for column, value in enumerate((name, mode, text)):
                    self.extract_table.setItem(row, column, QTableWidgetItem(str(value)))
        finally:
            self._loading = was_loading

    @staticmethod
    def _extract_summary(spec: Any) -> tuple[str, str]:
        if isinstance(spec, str):
            return "JSON 路径", spec
        if isinstance(spec, dict):
            if "regex" in spec:
                return "正则", str(spec.get("regex"))
            if "expr" in spec:
                return "表达式", str(spec.get("expr"))
            if "path" in spec:
                return "JSON 路径", str(spec.get("path"))
            if "json" in spec:
                return "JSON 路径", str(spec.get("json"))
            if "value" in spec:
                return "固定值", str(spec.get("value"))
        return "自定义", json.dumps(spec, ensure_ascii=False)[:80] if not isinstance(spec, str) else str(spec)

    def _add_extract(self) -> None:
        dialog = ExtractRuleDialog(parent=self)
        if dialog.exec():
            name = dialog.result_name
            if name in self.extract_rules:
                QMessageBox.warning(self, "名称重复", f"提取字段 {name} 已存在。")
                return
            self.extract_rules[name] = dialog.result_spec
            self._refresh_extract_table()
            self._emit_changed()

    def _edit_extract(self, index=None) -> None:
        row = index.row() if hasattr(index, "row") else self.extract_table.currentRow()
        names = list(self.extract_rules.keys())
        if not (0 <= row < len(names)):
            return
        old_name = names[row]
        dialog = ExtractRuleDialog(old_name, self.extract_rules[old_name], parent=self)
        if dialog.exec():
            new_name = dialog.result_name
            if new_name != old_name and new_name in self.extract_rules:
                QMessageBox.warning(self, "名称重复", f"提取字段 {new_name} 已存在。")
                return
            items = list(self.extract_rules.items())
            items[row] = (new_name, dialog.result_spec)
            self.extract_rules = dict(items)
            self._refresh_extract_table()
            self._emit_changed()

    def _remove_extract(self) -> None:
        names = list(self.extract_rules.keys())
        row = self.extract_table.currentRow()
        if 0 <= row < len(names):
            self.extract_rules.pop(names[row], None)
            self._refresh_extract_table()
            self._emit_changed()

    # ------------------------------------------------------------------ checks

    def _refresh_checks_table(self) -> None:
        was_loading = self._loading
        self._loading = True
        try:
            self.checks_table.setRowCount(0)
            for check in self.checks:
                row = self.checks_table.rowCount()
                self.checks_table.insertRow(row)
                values = [
                    check.get("if", "（else）"),
                    check.get("result", "invalid"),
                    check.get("label", ""),
                    "是" if check.get("stop", True) else "否",
                    check.get("reason", ""),
                ]
                for column, value in enumerate(values):
                    self.checks_table.setItem(row, column, QTableWidgetItem(str(value)))
        finally:
            self._loading = was_loading

    def _add_check(self) -> None:
        dialog = RuleDialog("添加断言", allow_stop=True, parent=self)
        if dialog.exec():
            self.checks.append(dialog.result_rule)
            self._refresh_checks_table()
            self._emit_changed()

    def _edit_check(self, index=None) -> None:
        row = index.row() if hasattr(index, "row") else self.checks_table.currentRow()
        if not (0 <= row < len(self.checks)):
            return
        dialog = RuleDialog("编辑断言", self.checks[row], allow_stop=True, parent=self)
        if dialog.exec():
            self.checks[row] = dialog.result_rule
            self._refresh_checks_table()
            self._emit_changed()

    def _remove_check(self) -> None:
        row = self.checks_table.currentRow()
        if 0 <= row < len(self.checks):
            self.checks.pop(row)
            self._refresh_checks_table()
            self._emit_changed()

    def _move_check(self, offset: int) -> None:
        row = self.checks_table.currentRow()
        target = row + offset
        if 0 <= row < len(self.checks) and 0 <= target < len(self.checks):
            self.checks[row], self.checks[target] = self.checks[target], self.checks[row]
            self._refresh_checks_table()
            self.checks_table.selectRow(target)
            self._emit_changed()
