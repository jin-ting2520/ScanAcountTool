"""新增/编辑自定义 Python 方法。"""

from __future__ import annotations

import ast
from typing import Any

from PySide6.QtGui import QFont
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

from ..core.custom_methods import (
    DEFAULT_METHOD_CODE,
    CustomMethod,
    CustomMethodError,
    CustomMethodStore,
    compile_method,
)

_EXAMPLE_NAME = "example_digest"


class CustomMethodDialog(QDialog):
    def __init__(self, store: CustomMethodStore, method: CustomMethod | None = None, parent=None):
        super().__init__(parent)
        self.store = store
        self.method = method
        self.result_method: CustomMethod | None = None
        self.setWindowTitle("编辑自定义方法" if method else "新增自定义方法")
        self.resize(860, 720)
        self._build()
        self._load()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        form = QFormLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("例如 upper_name；只能使用字母、数字、下划线")
        self.category_edit = QLineEdit()
        self.category_edit.setPlaceholderText("分类，例如 文本 / 加密 / 业务")
        self.description_edit = QLineEdit()
        self.description_edit.setPlaceholderText("说明这个方法的用途")
        self.snippet_edit = QLineEdit()
        self.snippet_edit.setPlaceholderText("插入到配置里的片段，例如 ${upper_name(username)}")
        form.addRow("名称", self.name_edit)
        form.addRow("分类", self.category_edit)
        form.addRow("说明", self.description_edit)
        row = QHBoxLayout()
        row.addWidget(self.snippet_edit, 1)
        self.default_snippet_btn = QPushButton("生成默认片段")
        self.default_snippet_btn.setObjectName("GhostButton")
        self.default_snippet_btn.clicked.connect(self._default_snippet)
        row.addWidget(self.default_snippet_btn)
        form.addRow("调用片段", row)
        root.addLayout(form)

        hint = QLabel(
            "Python 脚本必须定义 run(...)。支持 import 标准库/已安装第三方库，也可直接使用 "
            "re、json、base64、hashlib、hmac、math、random、string、time、datetime、"
            "secrets、urllib_parse、crypto。自定义脚本不是安全沙箱。"
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        root.addWidget(hint)

        code_label = QLabel("Python 脚本（新增时默认填入完整示例）")
        code_label.setObjectName("SectionTitle")
        root.addWidget(code_label)
        self.code_edit = QPlainTextEdit()
        self.code_edit.setFont(QFont("Cascadia Mono", 9))
        self.code_edit.setPlaceholderText(DEFAULT_METHOD_CODE)
        root.addWidget(self.code_edit, 1)

        test_group = QLabel("测试（可选）")
        test_group.setObjectName("SectionTitle")
        root.addWidget(test_group)
        test_row = QHBoxLayout()
        self.args_edit = QLineEdit()
        self.args_edit.setPlaceholderText('参数，按 Python 字面量，例如 "hello", 2')
        self.args_edit.setText('"hello"')
        test_btn = QPushButton("运行测试")
        test_btn.setObjectName("GhostButton")
        test_btn.clicked.connect(self._test)
        test_row.addWidget(self.args_edit, 1)
        test_row.addWidget(test_btn)
        root.addLayout(test_row)
        self.test_output = QPlainTextEdit()
        self.test_output.setReadOnly(True)
        self.test_output.setMaximumHeight(100)
        self.test_output.setFont(QFont("Cascadia Mono", 9))
        root.addWidget(self.test_output)

        warning = QLabel(
            "⚠ 支持 import；脚本可访问网络和文件系统，请只添加和运行你自己信任的代码。"
        )
        warning.setObjectName("Tiny")
        warning.setStyleSheet("color: #f59e0b;")
        warning.setWordWrap(True)
        root.addWidget(warning)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _load(self) -> None:
        if self.method is None:
            name = self._unique_example_name()
            self.name_edit.setText(name)
            self.category_edit.setText("示例")
            self.description_edit.setText("完整示例：import、SHA-256、Base64、JSON、参数和异常处理")
            self.snippet_edit.setText(f"${{{name}(username)}}")
            self.code_edit.setPlainText(DEFAULT_METHOD_CODE)
            return
        self.name_edit.setText(self.method.name)
        self.category_edit.setText(self.method.category)
        self.description_edit.setText(self.method.description)
        self.snippet_edit.setText(self.method.snippet)
        self.code_edit.setPlainText(self.method.code)

    def _unique_example_name(self) -> str:
        existing = {item.name for item in self.store.methods}
        name = _EXAMPLE_NAME
        index = 2
        while name in existing:
            name = f"{_EXAMPLE_NAME}_{index}"
            index += 1
        return name

    def _default_snippet(self) -> None:
        name = self.name_edit.text().strip() or "my_method"
        self.snippet_edit.setText(f"${{{name}()}}")

    def _parse_args(self) -> tuple[Any, ...]:
        text = self.args_edit.text().strip()
        if not text:
            return ()
        try:
            value = ast.literal_eval(f"({text},)")
        except (ValueError, SyntaxError) as exc:
            raise ValueError(f"参数不是合法的 Python 字面量: {exc}") from exc
        return value if isinstance(value, tuple) else (value,)

    def _test(self) -> None:
        try:
            temp = self._temp_method()
            function = compile_method(temp)
            args = self._parse_args()
            result = function(*args)
            self.test_output.setPlainText(f"{result!r}\n\nstr: {result}")
        except Exception as exc:  # noqa: BLE001
            self.test_output.setPlainText(f"错误: {exc}")

    def _temp_method(self) -> CustomMethod:
        name = self.name_edit.text().strip()
        if not name:
            raise CustomMethodError("请填写方法名称")
        return CustomMethod(
            id=self.method.id if self.method else "preview",
            name=name,
            category=self.category_edit.text().strip(),
            description=self.description_edit.text().strip(),
            code=self.code_edit.toPlainText(),
            snippet=self.snippet_edit.text().strip(),
        )

    def accept(self) -> None:
        name = self.name_edit.text().strip()
        category = self.category_edit.text().strip() or "自定义"
        description = self.description_edit.text().strip()
        snippet = self.snippet_edit.text().strip()
        code = self.code_edit.toPlainText()
        if not name:
            QMessageBox.warning(self, "缺少名称", "请填写方法名称。")
            return
        try:
            if self.method is None:
                self.result_method = self.store.add(name, category, description, code, snippet)
            else:
                self.result_method = self.store.update(
                    self.method.id, name, category, description, code, snippet
                )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "保存失败", str(exc))
            return
        super().accept()
