"""可视化配置编辑器的弹窗：解码步骤、解析规则、断言、分类规则。"""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..core.config import VALID_RESULTS, _check_expr
from ..core.template import EvalError
from .highlighters import TemplateHighlighter


DECODE_TYPES = [
    ("Hex 解码 → bytes", "hex"),
    ("bytes → Hex", "hex_encode"),
    ("Base64 解码", "base64"),
    ("Base64 编码", "base64_encode"),
    ("URL 解码", "url"),
    ("URL 编码", "url_encode"),
    ("Unicode 转义编码", "unicode_encode"),
    ("Unicode 转义解码", "unicode_decode"),
    ("JSON 解析", "json"),
    ("DES 加/解密", "des"),
    ("3DES 加/解密", "3des"),
    ("AES 加/解密", "aes"),
    ("RC4", "rc4"),
    ("XOR", "xor"),
    ("RSA 解密", "rsa"),
    ("RSA 加密", "rsa_encrypt"),
    ("正则提取", "regex"),
    ("字符串替换", "replace"),
    ("截取", "substr"),
    ("去首尾空白", "trim"),
    ("Gzip 解压", "gzip"),
    ("Zlib 解压", "zlib"),
    ("JWT 解码", "jwt"),
]

_CRYPTO_TYPES = {"des", "3des", "aes", "rc4", "xor", "rsa", "rsa_encrypt"}
_DATA_TYPES = {"regex", "replace", "substr"}


def _combo(items: list[tuple[str, Any]]) -> QComboBox:
    combo = QComboBox()
    for label, value in items:
        combo.addItem(label, value)
    return combo


def _set_combo(combo: QComboBox, value: Any) -> None:
    index = combo.findData(value)
    if index >= 0:
        combo.setCurrentIndex(index)


class DecodeStepDialog(QDialog):
    def __init__(self, existing: dict[str, Any] | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("编辑解析步骤" if existing else "添加解析步骤")
        self.resize(700, 720)
        self.existing = dict(existing or {})
        self.result_step: dict[str, Any] = {}
        self._build()
        self._load()
        self._on_type_changed()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        common = QGroupBox("基本")
        form = QFormLayout(common)
        self.type_combo = _combo(DECODE_TYPES)
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        form.addRow("类型", self.type_combo)
        row = QHBoxLayout()
        self.input_combo = _combo([("auto", "auto"), ("hex", "hex"), ("base64", "base64"),
                                   ("raw", "raw"), ("text", "text")])
        self.output_combo = _combo([("text", "text"), ("hex", "hex"), ("base64", "base64"),
                                    ("raw", "raw")])
        row.addWidget(QLabel("输入"))
        row.addWidget(self.input_combo, 1)
        row.addWidget(QLabel("输出"))
        row.addWidget(self.output_combo, 1)
        form.addRow("编码", row)
        self.save_as_edit = QLineEdit()
        self.save_as_edit.setPlaceholderText("可选：把结果同时保存为变量名")
        form.addRow("保存为", self.save_as_edit)
        layout.addWidget(common)

        self.crypto_group = QGroupBox("加解密参数")
        cform = QFormLayout(self.crypto_group)
        row = QHBoxLayout()
        self.mode_combo = _combo([("解密", "decrypt"), ("加密", "encrypt")])
        self.cipher_combo = _combo([("ECB", "ecb"), ("CBC", "cbc"), ("CFB", "cfb"),
                                    ("OFB", "ofb"), ("CTR", "ctr"), ("GCM", "gcm")])
        row.addWidget(self.mode_combo)
        row.addWidget(self.cipher_combo)
        cform.addRow("方向 / 模式", row)
        self.key_edit = QLineEdit()
        self.key_edit.setPlaceholderText("DES: google.c；AES: 16/24/32 字节")
        cform.addRow("Key", self.key_edit)
        row = QHBoxLayout()
        self.iv_edit = QLineEdit()
        self.iv_edit.setPlaceholderText("CBC/CFB/OFB/CTR 的 IV")
        self.nonce_edit = QLineEdit()
        self.nonce_edit.setPlaceholderText("GCM nonce")
        row.addWidget(self.iv_edit)
        row.addWidget(self.nonce_edit)
        cform.addRow("IV / Nonce", row)
        row = QHBoxLayout()
        self.tag_edit = QLineEdit()
        self.tag_edit.setPlaceholderText("GCM tag")
        self.aad_edit = QLineEdit()
        self.aad_edit.setPlaceholderText("GCM AAD（可选）")
        row.addWidget(self.tag_edit)
        row.addWidget(self.aad_edit)
        cform.addRow("Tag / AAD", row)
        row = QHBoxLayout()
        self.padding_combo = _combo([("PKCS#5/7", "pkcs5"), ("Zero", "zero"),
                                     ("None", "none")])
        self.key_encoding_combo = _combo([("UTF-8", "utf8"), ("Hex", "hex")])
        row.addWidget(self.padding_combo)
        row.addWidget(self.key_encoding_combo)
        cform.addRow("填充 / Key 编码", row)
        row = QHBoxLayout()
        self.rsa_padding_combo = _combo([("PKCS#1 v1.5", "pkcs1"), ("OAEP", "oaep")])
        self.rsa_hash_combo = _combo([("SHA-1", "sha1"), ("SHA-256", "sha256"), ("SHA-512", "sha512")])
        row.addWidget(self.rsa_padding_combo)
        row.addWidget(self.rsa_hash_combo)
        cform.addRow("RSA 填充 / Hash", row)
        self.key_hex_check = QCheckBox("XOR key 按 hex 解释")
        self.offset_spin = QSpinBox()
        self.offset_spin.setRange(0, 65535)
        row = QHBoxLayout()
        row.addWidget(self.key_hex_check)
        row.addWidget(QLabel("XOR offset"))
        row.addWidget(self.offset_spin)
        cform.addRow("XOR 选项", row)
        self.rsa_key_edit = QPlainTextEdit()
        self.rsa_key_edit.setPlaceholderText("RSA PEM 密钥（-----BEGIN ...-----）")
        self.rsa_key_edit.setMaximumHeight(100)
        cform.addRow("RSA Key", self.rsa_key_edit)
        layout.addWidget(self.crypto_group)

        self.data_group = QGroupBox("数据提取 / 转换")
        dform = QFormLayout(self.data_group)
        self.regex_edit = QLineEdit()
        self.regex_edit.setPlaceholderText('例如 "token"\\s*:\\s*"([^"]+)"')
        dform.addRow("正则", self.regex_edit)
        row = QHBoxLayout()
        self.group_spin = QSpinBox()
        self.group_spin.setRange(0, 20)
        self.group_spin.setValue(1)
        self.default_edit = QLineEdit()
        self.default_edit.setPlaceholderText("匹配失败时的默认值")
        row.addWidget(QLabel("分组"))
        row.addWidget(self.group_spin)
        row.addWidget(self.default_edit, 1)
        dform.addRow("分组 / 默认值", row)
        row = QHBoxLayout()
        self.old_edit = QLineEdit()
        self.new_edit = QLineEdit()
        self.old_edit.setPlaceholderText("被替换文本")
        self.new_edit.setPlaceholderText("新文本")
        row.addWidget(self.old_edit)
        row.addWidget(self.new_edit)
        dform.addRow("替换 old / new", row)
        row = QHBoxLayout()
        self.start_spin = QSpinBox()
        self.start_spin.setRange(-100000, 100000)
        self.end_spin = QSpinBox()
        self.end_spin.setRange(-100000, 100000)
        self.end_spin.setSpecialValueText("结尾")
        self.end_spin.setValue(-1)
        row.addWidget(QLabel("start"))
        row.addWidget(self.start_spin)
        row.addWidget(QLabel("end"))
        row.addWidget(self.end_spin)
        dform.addRow("截取", row)
        layout.addWidget(self.data_group)

        extra_group = QGroupBox("高级参数（JSON，可覆盖/补充任意字段）")
        self.extra_edit = QPlainTextEdit()
        self.extra_edit.setPlaceholderText('例如 {"urlsafe": true}')
        self.extra_edit.setMaximumHeight(90)
        extra_layout = QVBoxLayout(extra_group)
        extra_layout.addWidget(self.extra_edit)
        layout.addWidget(extra_group)
        layout.addStretch(1)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _load(self) -> None:
        step = self.existing
        _set_combo(self.type_combo, str(step.get("type") or "json"))
        _set_combo(self.input_combo, str(step.get("input") or "auto"))
        _set_combo(self.output_combo, str(step.get("output") or "text"))
        self.save_as_edit.setText(str(step.get("save_as") or ""))
        _set_combo(self.mode_combo, str(step.get("mode") or "decrypt"))
        _set_combo(self.cipher_combo, str(step.get("cipher") or step.get("mode") or "ecb"))
        self.key_edit.setText(str(step.get("key") or ""))
        self.iv_edit.setText(str(step.get("iv") or ""))
        self.nonce_edit.setText(str(step.get("nonce") or ""))
        self.tag_edit.setText(str(step.get("tag") or ""))
        self.aad_edit.setText(str(step.get("aad") or ""))
        _set_combo(self.padding_combo, str(step.get("padding") or "pkcs5"))
        _set_combo(self.key_encoding_combo, str(step.get("key_encoding") or "utf8"))
        _set_combo(self.rsa_padding_combo, str(step.get("padding") or "pkcs1"))
        _set_combo(self.rsa_hash_combo, str(step.get("hash") or "sha1"))
        self.key_hex_check.setChecked(bool(step.get("key_hex")))
        self.offset_spin.setValue(int(step.get("offset") or 0))
        if step.get("key") and str(step.get("key")).startswith("-----"):
            self.rsa_key_edit.setPlainText(str(step.get("key")))
        self.regex_edit.setText(str(step.get("pattern") or ""))
        self.group_spin.setValue(int(step.get("group") or 1))
        self.default_edit.setText(str(step.get("default") or ""))
        self.old_edit.setText(str(step.get("old") or ""))
        self.new_edit.setText(str(step.get("new") or ""))
        self.start_spin.setValue(int(step.get("start") or 0))
        self.end_spin.setValue(int(step.get("end")) if step.get("end") is not None else -1)

    def _on_type_changed(self) -> None:
        kind = str(self.type_combo.currentData() or "json")
        self.crypto_group.setVisible(kind in _CRYPTO_TYPES)
        self.data_group.setVisible(kind in _DATA_TYPES)

    def accept(self) -> None:
        kind = str(self.type_combo.currentData() or "json")
        known = {
            "type", "input", "output", "save_as", "mode", "cipher", "key", "iv", "nonce",
            "tag", "aad", "padding", "key_encoding", "key_hex", "offset", "hash",
            "pattern", "group", "default", "old", "new", "start", "end",
        }
        step: dict[str, Any] = {key: value for key, value in self.existing.items() if key not in known}
        step["type"] = kind
        step["input"] = self.input_combo.currentData()
        step["output"] = self.output_combo.currentData()
        if self.save_as_edit.text().strip():
            step["save_as"] = self.save_as_edit.text().strip()
        if kind in _CRYPTO_TYPES:
            key = self.rsa_key_edit.toPlainText().strip() if kind.startswith("rsa") else self.key_edit.text().strip()
            if key:
                step["key"] = key
            if kind in ("des", "3des", "aes", "rc4"):
                step["mode"] = self.mode_combo.currentData()
                step["cipher"] = self.cipher_combo.currentData()
                step["padding"] = self.padding_combo.currentData()
                step["key_encoding"] = self.key_encoding_combo.currentData()
            for field, value in (("iv", self.iv_edit.text().strip()),
                                 ("nonce", self.nonce_edit.text().strip()),
                                 ("tag", self.tag_edit.text().strip()),
                                 ("aad", self.aad_edit.text().strip())):
                if value:
                    step[field] = value
            if kind == "xor":
                step["key_hex"] = self.key_hex_check.isChecked()
                step["offset"] = self.offset_spin.value()
            if kind.startswith("rsa"):
                step["padding"] = self.rsa_padding_combo.currentData()
                step["hash"] = self.rsa_hash_combo.currentData()
        elif kind in _DATA_TYPES:
            if kind == "regex":
                if self.regex_edit.text().strip():
                    step["pattern"] = self.regex_edit.text().strip()
                step["group"] = self.group_spin.value()
                if self.default_edit.text().strip():
                    step["default"] = self.default_edit.text().strip()
            elif kind == "replace":
                step["old"] = self.old_edit.text()
                step["new"] = self.new_edit.text()
            elif kind == "substr":
                step["start"] = self.start_spin.value()
                if self.end_spin.value() >= 0:
                    step["end"] = self.end_spin.value()
        extra_text = self.extra_edit.toPlainText().strip()
        if extra_text:
            try:
                extra = json.loads(extra_text)
            except json.JSONDecodeError as exc:
                QMessageBox.critical(self, "高级参数错误", f"JSON 解析失败：{exc}")
                return
            if not isinstance(extra, dict):
                QMessageBox.critical(self, "高级参数错误", "高级参数必须是 JSON 对象。")
                return
            step.update(extra)
        if kind in ("des", "3des", "aes") and not step.get("key"):
            QMessageBox.warning(self, "缺少 Key", "加解密步骤需要填写 Key。")
            return
        self.result_step = step
        super().accept()

    @staticmethod
    def _set_text(step: dict[str, Any], key: str, value: str) -> None:
        if value:
            step[key] = value
        else:
            step.pop(key, None)

    @staticmethod
    def _set_or_pop(step: dict[str, Any], key: str, value: Any, default: Any) -> None:
        if value in (None, "", default):
            if key in step and step[key] not in (None, "", default):
                return
            step.pop(key, None)
        else:
            step[key] = value


class ExtractRuleDialog(QDialog):
    def __init__(self, name: str = "", spec: Any = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("编辑解析规则" if name else "添加解析规则")
        self.resize(620, 480)
        self.existing_name = name
        self.existing_spec = spec
        self.result_name = ""
        self.result_spec: Any = ""
        self._build()
        self._load()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name_edit = QLineEdit(self.existing_name)
        self.name_edit.setPlaceholderText("变量名，例如 token / email")
        form.addRow("名称", self.name_edit)
        self.mode_combo = _combo([("JSON 路径", "json"), ("正则", "regex"),
                                  ("表达式", "expr"), ("固定值", "constant")])
        self.mode_combo.currentIndexChanged.connect(self._on_mode)
        form.addRow("方式", self.mode_combo)
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("例如 result.data.token 或 data[0].id")
        form.addRow("JSON 路径", self.path_edit)
        self.regex_edit = QLineEdit()
        self.regex_edit.setPlaceholderText('例如 "token"\\s*:\\s*"([^"]+)"')
        form.addRow("正则", self.regex_edit)
        row = QHBoxLayout()
        self.group_spin = QSpinBox()
        self.group_spin.setRange(0, 20)
        self.group_spin.setValue(1)
        self.source_edit = QLineEdit()
        self.source_edit.setPlaceholderText("可选：正则来源模板，默认用 decoded/body")
        row.addWidget(QLabel("分组"))
        row.addWidget(self.group_spin)
        row.addWidget(self.source_edit, 1)
        form.addRow("正则参数", row)
        self.expr_edit = QLineEdit()
        self.expr_edit.setPlaceholderText("表达式，例如 int(result.code) + 1")
        form.addRow("表达式", self.expr_edit)
        self.value_edit = QLineEdit()
        self.value_edit.setPlaceholderText("固定值")
        form.addRow("固定值", self.value_edit)
        self.default_edit = QLineEdit()
        self.default_edit.setPlaceholderText("可选：缺失时的默认值")
        form.addRow("默认值", self.default_edit)
        layout.addLayout(form)
        extra_label = QLabel("高级参数（JSON，可补充任意字段）")
        extra_label.setObjectName("Muted")
        layout.addWidget(extra_label)
        self.extra_edit = QPlainTextEdit()
        self.extra_edit.setMaximumHeight(100)
        layout.addWidget(self.extra_edit)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _load(self) -> None:
        spec = self.existing_spec
        if isinstance(spec, str):
            _set_combo(self.mode_combo, "json")
            self.path_edit.setText(spec)
        elif isinstance(spec, dict):
            if "regex" in spec:
                _set_combo(self.mode_combo, "regex")
                self.regex_edit.setText(str(spec.get("regex") or ""))
                self.group_spin.setValue(int(spec.get("group") or 1))
                self.source_edit.setText(str(spec.get("source") or ""))
            elif "expr" in spec:
                _set_combo(self.mode_combo, "expr")
                self.expr_edit.setText(str(spec.get("expr") or ""))
            elif "path" in spec or "json" in spec:
                _set_combo(self.mode_combo, "json")
                self.path_edit.setText(str(spec.get("path") or spec.get("json") or ""))
            else:
                _set_combo(self.mode_combo, "constant")
                self.value_edit.setText(str(spec.get("value") or ""))
            self.default_edit.setText(str(spec.get("default") or ""))
        self._on_mode()

    def _on_mode(self) -> None:
        mode = self.mode_combo.currentData()
        self.path_edit.setEnabled(mode == "json")
        self.regex_edit.setEnabled(mode == "regex")
        self.group_spin.setEnabled(mode == "regex")
        self.source_edit.setEnabled(mode == "regex")
        self.expr_edit.setEnabled(mode == "expr")
        self.value_edit.setEnabled(mode == "constant")

    def accept(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "缺少名称", "请填写变量名。")
            return
        mode = self.mode_combo.currentData()
        spec: Any
        if mode == "json":
            path = self.path_edit.text().strip()
            if not path:
                QMessageBox.warning(self, "缺少路径", "请填写 JSON 路径。")
                return
            spec = path if not self.default_edit.text().strip() else {
                "path": path, "default": self.default_edit.text().strip()
            }
        elif mode == "regex":
            pattern = self.regex_edit.text().strip()
            if not pattern:
                QMessageBox.warning(self, "缺少正则", "请填写正则表达式。")
                return
            spec = {"regex": pattern, "group": self.group_spin.value()}
            if self.source_edit.text().strip():
                spec["source"] = self.source_edit.text().strip()
            if self.default_edit.text().strip():
                spec["default"] = self.default_edit.text().strip()
        elif mode == "expr":
            expr = self.expr_edit.text().strip()
            if not expr:
                QMessageBox.warning(self, "缺少表达式", "请填写表达式。")
                return
            spec = {"expr": expr}
        else:
            spec = {"value": self.value_edit.text()}
        extra_text = self.extra_edit.toPlainText().strip()
        if extra_text:
            try:
                extra = json.loads(extra_text)
            except json.JSONDecodeError as exc:
                QMessageBox.critical(self, "高级参数错误", f"JSON 解析失败：{exc}")
                return
            if isinstance(extra, dict):
                if isinstance(spec, dict):
                    spec.update(extra)
                else:
                    spec = {"path": spec, **extra}
        self.result_name = name
        self.result_spec = spec
        super().accept()


class RuleDialog(QDialog):
    """断言 / 分类规则共用的编辑弹窗。"""

    def __init__(self, title: str, existing: dict[str, Any] | None = None,
                 *, allow_stop: bool = True, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(680, 560)
        self.existing = dict(existing or {})
        self.allow_stop = allow_stop
        self.result_rule: dict[str, Any] = {}
        self._build()
        self._load()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.if_edit = QPlainTextEdit()
        self.if_edit.setPlaceholderText("条件表达式；留空表示 else")
        self.if_edit.setMaximumHeight(80)
        self.if_highlighter = TemplateHighlighter(self.if_edit.document(), self)
        form.addRow("条件 if", self.if_edit)
        self.result_combo = _combo([
            ("invalid 无效", "invalid"), ("free 免费无效", "free"), ("paid 有效付费", "paid"),
            ("valid 有效", "valid"), ("error 错误", "error"), ("retry 重试", "retry"),
        ])
        form.addRow("结果", self.result_combo)
        self.label_edit = QLineEdit()
        self.label_edit.setPlaceholderText("展示标签，例如 有效付费 / 登录失败")
        form.addRow("标签", self.label_edit)
        self.reason_edit = QPlainTextEdit()
        self.reason_edit.setPlaceholderText("原因模板，可使用 ${...}")
        self.reason_edit.setMaximumHeight(80)
        self.reason_highlighter = TemplateHighlighter(self.reason_edit.document(), self)
        form.addRow("原因", self.reason_edit)
        self.stop_check = QCheckBox("命中后停止后续请求（断言）")
        if self.allow_stop:
            form.addRow("", self.stop_check)
        layout.addLayout(form)
        label = QLabel("详情（JSON 对象，可选）")
        label.setObjectName("Muted")
        layout.addWidget(label)
        self.details_edit = QPlainTextEdit()
        self.details_edit.setPlaceholderText('{"plan": "${abstract}"}')
        self.details_highlighter = TemplateHighlighter(self.details_edit.document(), self)
        layout.addWidget(self.details_edit, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _load(self) -> None:
        self.if_edit.setPlainText(str(self.existing.get("if") or ""))
        _set_combo(self.result_combo, str(self.existing.get("result") or "invalid"))
        self.label_edit.setText(str(self.existing.get("label") or ""))
        self.reason_edit.setPlainText(str(self.existing.get("reason") or ""))
        self.stop_check.setChecked(bool(self.existing.get("stop", True)))
        details = self.existing.get("details")
        if details:
            self.details_edit.setPlainText(json.dumps(details, ensure_ascii=False, indent=2))

    def accept(self) -> None:
        condition = self.if_edit.toPlainText().strip()
        try:
            _check_expr(condition or None, "if")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "条件表达式错误", str(exc))
            return
        rule: dict[str, Any] = dict(self.existing)
        if condition:
            rule["if"] = condition
        else:
            rule.pop("if", None)
        rule["result"] = self.result_combo.currentData()
        if self.label_edit.text().strip():
            rule["label"] = self.label_edit.text().strip()
        else:
            rule.pop("label", None)
        reason = self.reason_edit.toPlainText().strip()
        if reason:
            rule["reason"] = reason
        else:
            rule.pop("reason", None)
        if self.allow_stop:
            rule["stop"] = self.stop_check.isChecked()
        details_text = self.details_edit.toPlainText().strip()
        if details_text:
            try:
                details = json.loads(details_text)
            except json.JSONDecodeError as exc:
                QMessageBox.critical(self, "详情 JSON 错误", str(exc))
                return
            if not isinstance(details, dict):
                QMessageBox.warning(self, "详情格式错误", "详情必须是 JSON 对象。")
                return
            rule["details"] = details
        else:
            rule.pop("details", None)
        self.result_rule = rule
        super().accept()
