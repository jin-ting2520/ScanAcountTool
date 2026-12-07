"""配置列表：全部配置 + 可视化编辑 + 源码。"""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.config import (
    ConfigDocument,
    ConfigError,
    config_from_dict,
    default_config_path,
    new_config_data,
    normalize_config_data,
)
from ...core.util import safe_filename
from ...paths import CONFIG_DIR
from ..config_debug_dialog import ConfigDebugDialog
from ..config_dialogs import RuleDialog
from ..highlighters import TemplateHighlighter
from ..methods_picker import MethodPickerDialog
from ..module_picker import ChoiceDialog
from ..request_editor import RequestEditor
from ..state import AppState
from ..widgets import Badge, Card


def _ghost(text: str) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("GhostButton")
    return button


def _new_request(index: int = 1) -> dict[str, Any]:
    return {
        "id": f"request_{index}",
        "method": "GET",
        "url": "https://example.com/api",
        "headers": {"User-Agent": "ScanAccountTool/1.0"},
        "params": {},
        "body_type": "auto",
        "decode": [],
        "extract": {},
        "checks": [],
    }


class ConfigStudioPage(QWidget):
    use_config = Signal(str)

    def __init__(self, state: AppState, parent=None):
        super().__init__(parent)
        self.state = state
        self.doc: ConfigDocument | None = None
        self.working: dict[str, Any] = {}
        self.classify_rules: list[dict[str, Any]] = []
        self.current_request_index = -1
        self._loading = False
        self._suppress_list = False
        self._last_editor: QWidget | None = None
        self._build_ui()
        self.state.configs_changed.connect(self._on_configs_changed)
        app = QApplication.instance()
        if app is not None:
            app.focusChanged.connect(self._on_focus_changed)
        self.refresh_list()
        self._update_status()

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(12)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("配置列表")
        title.setObjectName("PageTitle")
        self.status_label = QLabel("选择左侧配置开始编辑")
        self.status_label.setObjectName("PageSub")
        titles.addWidget(title)
        titles.addWidget(self.status_label)
        header.addLayout(titles, 1)
        self.dirty_badge = Badge("已保存", "muted")
        header.addWidget(self.dirty_badge)
        self.new_btn = QPushButton("新建")
        self.new_btn.setObjectName("PrimaryButton")
        self.new_btn.clicked.connect(self.new_config)
        self.import_btn = _ghost("导入")
        self.import_btn.clicked.connect(self.import_config)
        self.save_btn = _ghost("保存")
        self.save_btn.clicked.connect(self.save)
        self.save_as_btn = _ghost("另存为")
        self.save_as_btn.clicked.connect(self.save_as)
        self.cancel_btn = _ghost("取消编辑")
        self.cancel_btn.clicked.connect(self.cancel_edit)
        self.validate_btn = _ghost("校验")
        self.validate_btn.clicked.connect(self.validate)
        self.debug_btn = _ghost("调试")
        self.debug_btn.clicked.connect(self.debug_config)
        self.use_btn = _ghost("使用此配置")
        self.use_btn.clicked.connect(self._use_config)
        self.delete_btn = QPushButton("删除")
        self.delete_btn.setObjectName("DangerButton")
        self.delete_btn.clicked.connect(self.delete_config)
        for button in (self.import_btn, self.save_btn, self.save_as_btn, self.cancel_btn,
                       self.validate_btn, self.debug_btn, self.use_btn, self.delete_btn):
            header.addWidget(button)
        header.addWidget(self.new_btn)
        root.addLayout(header)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        left = Card("全部配置")
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索配置名称 / 文件…")
        self.search_edit.textChanged.connect(self.refresh_list)
        left.add(self.search_edit)
        self.config_list = QListWidget()
        self.config_list.currentRowChanged.connect(self._on_config_selected)
        left.add(self.config_list, 1)
        self.list_count = QLabel("0 个配置")
        self.list_count.setObjectName("Tiny")
        left.add(self.list_count)
        row = QHBoxLayout()
        refresh = _ghost("刷新")
        refresh.clicked.connect(self.state.refresh_configs)
        row.addWidget(refresh)
        row.addStretch(1)
        left.add_layout(row)
        self.splitter.addWidget(left)
        self.left_card = left

        self.tabs = QTabWidget()
        self.visual_tab = self._build_visual_tab()
        self.source_tab = self._build_source_tab()
        self.tabs.addTab(self.visual_tab, "可视化编辑")
        self.tabs.addTab(self.source_tab, "YAML / JSON 源码")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.splitter.addWidget(self.tabs)
        self.splitter.setSizes([280, 1060])
        root.addWidget(self.splitter, 1)

    def _build_visual_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(10)

        # 基础信息
        meta_card = Card("基础信息")
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(7)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("配置名称")
        self.author_edit = QLineEdit()
        self.version_edit = QLineEdit()
        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText("英文逗号分隔，例如 vpn, des")
        self.hit_edit = QLineEdit()
        self.hit_edit.setPlaceholderText("命中状态，例如 paid")
        self.default_result_combo = QComboBox()
        for label, value in [("valid 有效", "valid"), ("paid 有效付费", "paid"),
                             ("free 免费无效", "free"), ("invalid 无效", "invalid")]:
            self.default_result_combo.addItem(label, value)
        self.default_label_edit = QLineEdit()
        self.description_edit = QPlainTextEdit()
        self.description_edit.setMaximumHeight(72)
        self.description_edit.setPlaceholderText("配置说明")
        grid.addWidget(QLabel("名称"), 0, 0)
        grid.addWidget(self.name_edit, 0, 1, 1, 2)
        grid.addWidget(QLabel("作者"), 0, 3)
        grid.addWidget(self.author_edit, 0, 4)
        grid.addWidget(QLabel("版本"), 0, 5)
        grid.addWidget(self.version_edit, 0, 6)
        grid.addWidget(QLabel("标签"), 1, 0)
        grid.addWidget(self.tags_edit, 1, 1, 1, 2)
        grid.addWidget(QLabel("命中状态"), 1, 3)
        grid.addWidget(self.hit_edit, 1, 4)
        grid.addWidget(QLabel("默认结果"), 1, 5)
        grid.addWidget(self.default_result_combo, 1, 6)
        grid.addWidget(QLabel("默认标签"), 2, 0)
        grid.addWidget(self.default_label_edit, 2, 1, 1, 2)
        grid.addWidget(QLabel("描述"), 3, 0, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(self.description_edit, 3, 1, 1, 6)
        meta_card.add_layout(grid)
        layout.addWidget(meta_card)

        # 默认参数
        defaults_card = Card("默认参数 defaults", "请求未单独覆盖时使用")
        dgrid = QGridLayout()
        dgrid.setHorizontalSpacing(8)
        dgrid.setVerticalSpacing(7)
        self.default_timeout_spin = QDoubleSpinBox()
        self.default_timeout_spin.setRange(0, 600)
        self.default_timeout_spin.setDecimals(1)
        self.default_timeout_spin.setValue(20)
        self.default_retries_spin = QSpinBox()
        self.default_retries_spin.setRange(0, 20)
        self.default_retry_delay_spin = QDoubleSpinBox()
        self.default_retry_delay_spin.setRange(0, 60)
        self.default_retry_delay_spin.setDecimals(2)
        self.default_verify_combo = QComboBox()
        for label, value in [("校验证书", True), ("跳过校验", False)]:
            self.default_verify_combo.addItem(label, value)
        self.default_redirect_combo = QComboBox()
        for label, value in [("跟随", True), ("不跟随", False)]:
            self.default_redirect_combo.addItem(label, value)
        self.default_impersonate_combo = QComboBox()
        self.default_impersonate_combo.setEditable(True)
        for value in ["", "chrome", "chrome110", "firefox", "safari", "edge101"]:
            self.default_impersonate_combo.addItem(value or "不启用", value)
        self.default_http_combo = QComboBox()
        for label, value in [("自动", ""), ("HTTP/1.1", "v1.1"), ("HTTP/2", "v2"), ("HTTP/3", "v3")]:
            self.default_http_combo.addItem(label, value)
        self.default_body_type_combo = QComboBox()
        for label, value in [("auto", "auto"), ("form", "form"), ("json", "json"), ("raw", "raw")]:
            self.default_body_type_combo.addItem(label, value)
        dgrid.addWidget(QLabel("超时"), 0, 0)
        dgrid.addWidget(self.default_timeout_spin, 0, 1)
        dgrid.addWidget(QLabel("重试"), 0, 2)
        dgrid.addWidget(self.default_retries_spin, 0, 3)
        dgrid.addWidget(QLabel("重试间隔"), 0, 4)
        dgrid.addWidget(self.default_retry_delay_spin, 0, 5)
        dgrid.addWidget(QLabel("TLS"), 1, 0)
        dgrid.addWidget(self.default_verify_combo, 1, 1)
        dgrid.addWidget(QLabel("重定向"), 1, 2)
        dgrid.addWidget(self.default_redirect_combo, 1, 3)
        dgrid.addWidget(QLabel("TLS 指纹"), 1, 4)
        dgrid.addWidget(self.default_impersonate_combo, 1, 5)
        dgrid.addWidget(QLabel("HTTP 版本"), 2, 0)
        dgrid.addWidget(self.default_http_combo, 2, 1)
        dgrid.addWidget(QLabel("Body 类型"), 2, 2)
        dgrid.addWidget(self.default_body_type_combo, 2, 3)
        defaults_card.add_layout(dgrid)
        layout.addWidget(defaults_card)

        # 变量
        vars_card = Card("变量", "shared_variables 每批次计算一次；variables 每个账号计算一次")
        vars_row = QHBoxLayout()
        vars_row.setSpacing(10)
        shared_group = QGroupBox("共享变量 shared_variables")
        shared_layout = QVBoxLayout(shared_group)
        self.shared_table = self._var_table()
        shared_layout.addWidget(self.shared_table)
        shared_buttons = QHBoxLayout()
        for label, slot in [("+ 添加", lambda: self._add_var(self.shared_table)),
                            ("删除", lambda: self._remove_var(self.shared_table))]:
            button = _ghost(label)
            button.clicked.connect(slot)
            shared_buttons.addWidget(button)
        shared_buttons.addStretch(1)
        shared_layout.addLayout(shared_buttons)
        vars_row.addWidget(shared_group, 1)
        vars_group = QGroupBox("账号变量 variables")
        vars_layout = QVBoxLayout(vars_group)
        self.variables_table = self._var_table()
        vars_layout.addWidget(self.variables_table)
        vars_buttons = QHBoxLayout()
        for label, slot in [("+ 添加", lambda: self._add_var(self.variables_table)),
                            ("删除", lambda: self._remove_var(self.variables_table))]:
            button = _ghost(label)
            button.clicked.connect(slot)
            vars_buttons.addWidget(button)
        vars_buttons.addStretch(1)
        vars_layout.addLayout(vars_buttons)
        vars_row.addWidget(vars_group, 1)
        vars_card.add_layout(vars_row)
        vars_hint = QLabel(
            "固定字段：username / password 来自 combo，user / pass 是它们的别名；"
            "variables 每个账号计算一次，shared_variables 每批次计算一次。"
        )
        vars_hint.setObjectName("Tiny")
        vars_hint.setWordWrap(True)
        vars_card.add(vars_hint)
        layout.addWidget(vars_card)

        # 结果输出：把选定字段组装成 JSON 或字符串，写入 details_json
        output_card = Card("结果输出", "把提取字段组装为 JSON 或文本，保存到结果 details_json 的 output 字段")
        output_grid = QGridLayout()
        output_grid.setHorizontalSpacing(8)
        output_grid.setVerticalSpacing(7)
        self.output_format_combo = QComboBox()
        for label, value in [("不输出", ""), ("JSON 对象", "json"), ("文本", "text")]:
            self.output_format_combo.addItem(label, value)
        self.output_format_combo.currentIndexChanged.connect(self._on_output_format_changed)
        self.output_fields_edit = QLineEdit()
        self.output_fields_edit.setPlaceholderText("字段名，逗号分隔；留空表示全部提取字段")
        self.output_template_edit = QLineEdit()
        self.output_template_edit.setPlaceholderText("文本模板，例如 ${email} | ${nickname}")
        output_grid.addWidget(QLabel("格式"), 0, 0)
        output_grid.addWidget(self.output_format_combo, 0, 1)
        output_grid.addWidget(QLabel("字段"), 1, 0)
        output_grid.addWidget(self.output_fields_edit, 1, 1)
        output_grid.addWidget(QLabel("模板"), 2, 0)
        output_grid.addWidget(self.output_template_edit, 2, 1)
        output_card.add_layout(output_grid)
        output_hint = QLabel(
            "JSON：按字段名生成对象；文本：优先使用模板，否则输出 key=value 多行。"
            "结果表格列不变，输出可在结果详情和原始 JSON 中查看。"
        )
        output_hint.setObjectName("Tiny")
        output_hint.setWordWrap(True)
        output_card.add(output_hint)
        layout.addWidget(output_card)

        # 请求编辑（请求列表固定在左侧，避免长表单滚动后找不到切换入口）
        requests_card = Card("请求编辑", "每个请求可以有自己的解码、解析和断言")
        self.request_editor = RequestEditor()
        self.request_editor.changed.connect(self._editor_changed)
        requests_card.add(self.request_editor, 1)
        layout.addWidget(requests_card)

        # 分类
        classify_card = Card("分类规则 Classify", "按顺序匹配，命中即返回；便于可视化调整付费/免费/无效")
        self.classify_table = QTableWidget(0, 4)
        self.classify_table.setHorizontalHeaderLabels(["条件 if", "结果", "标签", "原因"])
        self.classify_table.verticalHeader().setVisible(False)
        self.classify_table.setAlternatingRowColors(True)
        self.classify_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.classify_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.classify_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.classify_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.classify_table.setMinimumHeight(130)
        self.classify_table.doubleClicked.connect(self._edit_classify)
        classify_card.add(self.classify_table)
        row = QHBoxLayout()
        for label, slot in [("+ 添加", self._add_classify), ("编辑", self._edit_classify),
                            ("删除", self._remove_classify), ("上移", lambda: self._move_classify(-1)),
                            ("下移", lambda: self._move_classify(1))]:
            button = _ghost(label)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch(1)
        classify_card.add_layout(row)
        layout.addWidget(classify_card)
        layout.addStretch(1)
        scroll.setWidget(content)

        request_list_card = Card("请求列表", "切换 / 增删请求")
        request_list_card.setFixedWidth(228)
        self.request_list = QListWidget()
        self.request_list.currentRowChanged.connect(self._on_request_selected)
        request_list_card.add(self.request_list, 1)
        for label, slot in [("＋ 新增模块", self.open_module_picker), ("复制", self._duplicate_request),
                            ("删除", self._remove_request), ("上移", lambda: self._move_request(-1)),
                            ("下移", lambda: self._move_request(1))]:
            button = _ghost(label)
            button.clicked.connect(slot)
            request_list_card.add(button)

        outer = QWidget()
        outer_layout = QHBoxLayout(outer)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(10)
        outer_layout.addWidget(request_list_card)
        outer_layout.addWidget(scroll, 1)

        for widget in (self.name_edit, self.author_edit, self.version_edit,
                       self.tags_edit, self.hit_edit, self.default_label_edit):
            widget.textChanged.connect(self._mark_dirty)
        self.description_edit.textChanged.connect(self._mark_dirty)
        self.default_result_combo.currentIndexChanged.connect(self._mark_dirty)
        self.shared_table.itemChanged.connect(self._mark_dirty)
        self.variables_table.itemChanged.connect(self._mark_dirty)
        self.output_fields_edit.textChanged.connect(self._mark_dirty)
        self.output_template_edit.textChanged.connect(self._mark_dirty)
        self.classify_table.itemChanged.connect(self._mark_dirty)
        for widget in (self.default_timeout_spin, self.default_retries_spin,
                       self.default_retry_delay_spin, self.default_verify_combo,
                       self.default_redirect_combo, self.default_http_combo,
                       self.default_body_type_combo):
            if isinstance(widget, (QDoubleSpinBox, QSpinBox)):
                widget.valueChanged.connect(self._mark_dirty)
            else:
                widget.currentIndexChanged.connect(self._mark_dirty)
        self.default_impersonate_combo.currentTextChanged.connect(self._mark_dirty)
        return outer

    def _build_source_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        hint = QLabel(
            "源码是最终权威格式。可视化编辑会尽量保留未知字段；修改源码后点击「应用源码到可视化」。"
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.source_edit = QPlainTextEdit()
        self.source_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.source_edit.textChanged.connect(self._mark_dirty)
        self.source_highlighter = TemplateHighlighter(self.source_edit.document(), self)
        layout.addWidget(self.source_edit, 1)
        row = QHBoxLayout()
        apply_btn = QPushButton("应用源码到可视化")
        apply_btn.setObjectName("PrimaryButton")
        apply_btn.clicked.connect(self.apply_source)
        refresh_btn = _ghost("从可视化刷新")
        refresh_btn.clicked.connect(self.refresh_source)
        validate_btn = _ghost("仅校验源码")
        validate_btn.clicked.connect(self.validate_source)
        row.addWidget(apply_btn)
        row.addWidget(refresh_btn)
        row.addWidget(validate_btn)
        row.addStretch(1)
        layout.addLayout(row)
        return page

    @staticmethod
    def _var_table() -> QTableWidget:
        table = QTableWidget(0, 2)
        table.setHorizontalHeaderLabels(["名称", "值"])
        table.verticalHeader().setVisible(False)
        table.setAlternatingRowColors(True)
        table.setMinimumHeight(100)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        return table

    # ------------------------------------------------------------------ 列表

    def refresh_list(self, *_args) -> None:
        needle = self.search_edit.text().strip().lower()
        current_path = str(self.doc.path) if self.doc else ""
        self.config_list.blockSignals(True)
        self.config_list.clear()
        count = 0
        for item in self.state.configs:
            path = str(item["path"])
            name = str(item.get("name") or Path(path).stem)
            if needle and needle not in name.lower() and needle not in Path(path).name.lower():
                continue
            text = f"{name}  ·  {item.get('requests', 0)} 请求" if item.get("ok") else f"⚠ {name}"
            entry = QListWidgetItem(text)
            entry.setData(Qt.ItemDataRole.UserRole, path)
            entry.setToolTip(path if not item.get("error") else item["error"])
            self.config_list.addItem(entry)
            count += 1
            if path == current_path:
                self.config_list.setCurrentRow(self.config_list.count() - 1)
        self.config_list.blockSignals(False)
        self.list_count.setText(f"{count} 个配置")
        if self.doc is None and count:
            row = 0
            preferred = str(self.state.settings.last_config or "")
            if preferred:
                for index in range(self.config_list.count()):
                    if self.config_list.item(index).data(Qt.ItemDataRole.UserRole) == preferred:
                        row = index
                        break
            self.config_list.setCurrentRow(row)

    def _on_configs_changed(self) -> None:
        self.refresh_list()

    def _on_config_selected(self, row: int) -> None:
        if self._loading or self._suppress_list or row < 0:
            return
        item = self.config_list.item(row)
        if item is None:
            return
        path = str(item.data(Qt.ItemDataRole.UserRole))
        if self.doc is not None and str(self.doc.path) == path:
            return
        if not self.confirm_discard():
            self._select_path(str(self.doc.path) if self.doc else "")
            return
        self.load_path(path)

    def _select_path(self, path: str) -> None:
        self.config_list.blockSignals(True)
        for row in range(self.config_list.count()):
            if self.config_list.item(row).data(Qt.ItemDataRole.UserRole) == path:
                self.config_list.setCurrentRow(row)
                break
        self.config_list.blockSignals(False)

    # ------------------------------------------------------------------ 加载/保存

    def load_path(self, path: str) -> None:
        try:
            document = ConfigDocument.load(path)
            document.normalize()
        except (ConfigError, OSError) as exc:
            QMessageBox.critical(self, "配置加载失败", str(exc))
            return
        self.doc = document
        self.working = document.data
        self.state.settings.last_config = str(document.path)
        self._populate()
        self._update_status()
        self.source_edit.blockSignals(True)
        self.source_edit.setPlainText(document.to_yaml())
        self.source_edit.blockSignals(False)
        self.doc.dirty = False

    def _populate(self) -> None:
        self._loading = True
        try:
            data = self.working
            self._set_line(self.name_edit, str(data.get("name") or ""))
            self._set_line(self.author_edit, str(data.get("author") or ""))
            self._set_line(self.version_edit, str(data.get("version") or "1.0"))
            self._set_line(self.tags_edit, ", ".join(str(item) for item in (data.get("tags") or [])))
            self._set_line(self.hit_edit, ", ".join(str(item) for item in (data.get("hit_statuses") or ["paid"])))
            index = self.default_result_combo.findData(str(data.get("default_result") or "valid"))
            self.default_result_combo.setCurrentIndex(max(0, index))
            self._set_line(self.default_label_edit, str(data.get("default_label") or "有效"))
            self.description_edit.setPlainText(str(data.get("description") or ""))
            defaults = data.get("defaults") or {}
            self.default_timeout_spin.setValue(float(defaults.get("timeout", 20) or 20))
            self.default_retries_spin.setValue(int(defaults.get("retries", 1) or 0))
            self.default_retry_delay_spin.setValue(float(defaults.get("retry_delay", 1.0) or 0))
            self._set_combo_value_by_data(self.default_verify_combo, defaults.get("verify_tls", True))
            self._set_combo_value_by_data(self.default_redirect_combo, defaults.get("follow_redirects", True))
            self._set_combo_text(self.default_impersonate_combo, str(defaults.get("impersonate") or ""))
            self._set_combo_text(self.default_http_combo, str(defaults.get("http_version") or ""))
            self._set_combo_text(self.default_body_type_combo, str(defaults.get("body_type") or "auto"))
            self._fill_vars(self.shared_table, data.get("shared_variables") or {})
            self._fill_vars(self.variables_table, data.get("variables") or {})
            output = data.get("output") or {}
            self.output_format_combo.setCurrentIndex(
                max(0, self.output_format_combo.findData(str(output.get("format") or "")))
            )
            self.output_fields_edit.setText(", ".join(str(item) for item in (output.get("fields") or [])))
            self.output_template_edit.setText(str(output.get("template") or ""))
            self._on_output_format_changed()
            self.classify_rules = [
                dict(rule) for rule in (data.get("classify") or []) if isinstance(rule, dict)
            ]
            self._refresh_classify_table()
            self.request_list.blockSignals(True)
            self.request_list.clear()
            for index, request in enumerate(data.get("requests") or []):
                self.request_list.addItem(
                    f"{index + 1}. {request.get('id', 'request')}  [{str(request.get('method', 'GET')).upper()}]"
                )
            self.request_list.blockSignals(False)
            self.current_request_index = -1
            if data.get("requests"):
                self.request_list.setCurrentRow(0)
                self._select_request(0)
            else:
                self.request_editor.load(_new_request(1))
                self.current_request_index = -1
        finally:
            self._loading = False
            if self.doc is not None:
                self.doc.dirty = False
            self._update_status()

    def _collect_all(self) -> bool:
        self._collect_current_request()
        data = copy.deepcopy(self.working)
        data["schema"] = str(data.get("schema") or "obpy/v1")
        data["name"] = self.name_edit.text().strip()
        data["author"] = self.author_edit.text().strip()
        data["version"] = self.version_edit.text().strip() or "1.0"
        data["tags"] = [item.strip() for item in self.tags_edit.text().split(",") if item.strip()]
        data["hit_statuses"] = [item.strip() for item in self.hit_edit.text().split(",") if item.strip()]
        data["default_result"] = self.default_result_combo.currentData() or "valid"
        data["default_label"] = self.default_label_edit.text().strip() or "有效"
        data["description"] = self.description_edit.toPlainText().strip()
        defaults = dict(data.get("defaults") or {})
        defaults["timeout"] = self.default_timeout_spin.value()
        defaults["retries"] = self.default_retries_spin.value()
        defaults["retry_delay"] = self.default_retry_delay_spin.value()
        defaults["verify_tls"] = bool(self.default_verify_combo.currentData())
        defaults["follow_redirects"] = bool(self.default_redirect_combo.currentData())
        defaults["body_type"] = self.default_body_type_combo.currentData() or "auto"
        impersonate = self.default_impersonate_combo.currentData()
        text = self.default_impersonate_combo.currentText().strip()
        if impersonate:
            defaults["impersonate"] = impersonate
        elif text and text != "不启用":
            defaults["impersonate"] = text
        else:
            defaults.pop("impersonate", None)
        http_version = self.default_http_combo.currentData()
        if http_version:
            defaults["http_version"] = http_version
        else:
            defaults.pop("http_version", None)
        data["defaults"] = defaults
        data["shared_variables"] = self._read_vars(self.shared_table)
        data["variables"] = self._read_vars(self.variables_table)
        output_format = self.output_format_combo.currentData()
        if output_format:
            output: dict[str, Any] = {"format": output_format}
            fields = [item.strip() for item in self.output_fields_edit.text().split(",") if item.strip()]
            if fields:
                output["fields"] = fields
            template = self.output_template_edit.text().strip()
            if template and output_format == "text":
                output["template"] = template
            data["output"] = output
        else:
            data.pop("output", None)
        data["classify"] = copy.deepcopy(self.classify_rules)
        self.working = data
        if self.doc is not None:
            self.doc.data = data
        return True

    def _prepare_save(self) -> bool:
        """源码页保存时以源码为准；可视化页则以表单为准。"""
        try:
            if self.tabs.currentIndex() == 1:
                data = self._parse_source()
                config_from_dict(copy.deepcopy(data), source_path=str(self.doc.path) if self.doc else "")
                self.doc.data = normalize_config_data(data)
                self.working = self.doc.data
                self._populate()
            else:
                self._collect_all()
        except (ConfigError, ValueError) as exc:
            QMessageBox.critical(self, "配置校验失败", str(exc))
            return False
        return True

    def save(self) -> bool:
        if self.doc is None:
            QMessageBox.information(self, "没有配置", "请先选择或新建一个配置。")
            return False
        if not self._prepare_save():
            return False
        try:
            self.doc.data = self.working
            config = self.doc.validate()
            self.doc.save()
        except ConfigError as exc:
            QMessageBox.critical(self, "配置校验失败", str(exc))
            return False
        except OSError as exc:
            QMessageBox.critical(self, "保存失败", str(exc))
            return False
        self.doc.dirty = False
        self.working = self.doc.data
        self.source_edit.blockSignals(True)
        self.source_edit.setPlainText(self.doc.to_yaml())
        self.source_edit.blockSignals(False)
        self.state.refresh_configs()
        self.refresh_list()
        self._select_path(str(self.doc.path))
        self.status_label.setText(f"{self.doc.path.name}  ·  已保存（{len(config.requests)} 个请求）")
        self.dirty_badge.set_status("paid", "已保存")
        return True

    def save_as(self) -> None:
        if self.doc is None:
            return
        if not self._prepare_save():
            return
        default = CONFIG_DIR / self.doc.path.name
        path, _ = QFileDialog.getSaveFileName(self, "另存配置", str(default),
                                              "YAML (*.yaml *.yml);;JSON (*.json)")
        if not path:
            return
        if not Path(path).suffix:
            path += ".yaml"
        try:
            self.doc.data = self.working
            self.doc.save(path)
        except (ConfigError, OSError) as exc:
            QMessageBox.critical(self, "另存失败", str(exc))
            return
        self.state.refresh_configs()
        self.refresh_list()
        self._select_path(str(self.doc.path))
        self._update_status()

    def new_config(self) -> None:
        name, ok = QInputDialog.getText(self, "新建配置", "配置名称：")
        if not ok or not name.strip():
            return
        if not self.confirm_discard():
            return
        path = default_config_path(name, CONFIG_DIR)
        suffix = 2
        while path.exists():
            path = CONFIG_DIR / f"{safe_filename(name, 'config')}_{suffix}.yaml"
            suffix += 1
        try:
            document = ConfigDocument.create(path, name.strip())
            document.data = normalize_config_data(document.data)
            document.save()
        except (ConfigError, OSError) as exc:
            QMessageBox.critical(self, "新建失败", str(exc))
            return
        self.state.refresh_configs()
        self.refresh_list()
        self.load_path(str(path))
        self._select_path(str(path))
        self.status_label.setText(f"{path.name}  ·  新建")

    def import_config(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入配置", str(CONFIG_DIR),
                                              "配置 (*.yaml *.yml *.json);;所有文件 (*)")
        if not path:
            return
        try:
            document = ConfigDocument.load(path)
            document.normalize()
            document.validate()
        except (ConfigError, OSError) as exc:
            QMessageBox.critical(self, "配置无效", str(exc))
            return
        if not self.confirm_discard():
            return
        target = default_config_path(str(document.data.get("name") or Path(path).stem), CONFIG_DIR)
        try:
            if Path(path).resolve() != target.resolve():
                shutil.copyfile(path, target)
        except OSError as exc:
            QMessageBox.critical(self, "导入失败", str(exc))
            return
        self.state.refresh_configs()
        self.refresh_list()
        self.load_path(str(target))
        self._select_path(str(target))

    def delete_config(self) -> None:
        if self.doc is None:
            return
        if not self.confirm_discard():
            return
        answer = QMessageBox.question(self, "删除配置", f"确定删除 {self.doc.path.name}？此操作不可撤销。")
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.doc.path.unlink()
        except OSError as exc:
            QMessageBox.critical(self, "删除失败", str(exc))
            return
        self.doc = None
        self.working = {}
        self.config_list.blockSignals(True)
        self.config_list.clear()
        self.config_list.blockSignals(False)
        self.state.refresh_configs()
        self.refresh_list()
        self.status_label.setText("已删除，选择其他配置")
        self.dirty_badge.set_status("muted", "无配置")

    def validate(self) -> None:
        if self.doc is None:
            return
        if not self._prepare_save():
            return
        try:
            config = config_from_dict(copy.deepcopy(self.working), source_path=str(self.doc.path))
        except ConfigError as exc:
            QMessageBox.critical(self, "校验失败", str(exc))
            return
        QMessageBox.information(self, "校验通过", config.to_summary())

    def validate_source(self) -> None:
        try:
            data = self._parse_source()
            config = config_from_dict(data, source_path=str(self.doc.path) if self.doc else "")
        except (ConfigError, ValueError) as exc:
            QMessageBox.critical(self, "源码校验失败", str(exc))
            return
        QMessageBox.information(self, "源码校验通过", config.to_summary())

    def debug_config(self) -> None:
        if self.doc is None:
            QMessageBox.information(self, "没有配置", "请先选择或新建一个配置。")
            return
        if not self._prepare_save():
            return
        try:
            config = config_from_dict(
                copy.deepcopy(self.working), source_path=str(self.doc.path)
            )
        except (ConfigError, ValueError) as exc:
            QMessageBox.critical(self, "调试前校验失败", str(exc))
            return
        dialog = ConfigDebugDialog(config, self)
        dialog.exec()

    def _use_config(self) -> None:
        if self.doc is not None:
            self.use_config.emit(str(self.doc.path))

    # ------------------------------------------------------------ 模块化新增 / 取消编辑

    def open_module_picker(self) -> None:
        if self.doc is None:
            QMessageBox.information(self, "没有配置", "请先选择或新建一个配置。")
            return
        dialog = ChoiceDialog(
            "新增模块",
            "选择要添加的模块类型；解析、断言会添加到当前选中的请求。",
            [
                {"icon": "⇄", "title": "请求", "desc": "新增一个 HTTP 请求（方法、URL、Body、Headers）", "value": "request"},
                {"icon": "◈", "title": "解析", "desc": "新增解码/解密步骤，或从响应中提取字段", "value": "parse"},
                {"icon": "✓", "title": "断言", "desc": "新增 if 条件、结果和原因，命中后结束请求", "value": "assertion"},
                {"icon": "ƒ", "title": "常见方法", "desc": "打开方法选择器，插入内置/自定义方法片段", "value": "method"},
            ],
            self,
        )
        if not dialog.exec():
            return
        choice = dialog.selected
        if choice == "request":
            self._add_request()
        elif choice == "parse":
            self._choose_parse_module()
        elif choice == "assertion":
            self._add_assertion_module()
        elif choice == "method":
            self.open_methods_picker()

    def open_methods_picker(self) -> None:
        dialog = MethodPickerDialog(self.state.custom_methods, self)
        if dialog.exec() and dialog.snippet:
            self._insert_snippet(dialog.snippet)

    def _choose_parse_module(self) -> None:
        if not self._ensure_current_request():
            return
        dialog = ChoiceDialog(
            "解析模块",
            "解析分为两步：先解码响应，再按字段名提取；可以只添加其中一步。",
            [
                {"icon": "⌘", "title": "解码 / 解密步骤", "desc": "Hex/Base64/JSON/DES/AES/RSA/正则等", "value": "decode"},
                {"icon": "⌕", "title": "字段提取", "desc": "JSON 路径、正则、表达式或固定值", "value": "extract"},
            ],
            self,
        )
        if not dialog.exec():
            return
        if dialog.selected == "decode":
            self.request_editor._add_decode()
        else:
            self.request_editor._add_extract()

    def _add_assertion_module(self) -> None:
        if not self._ensure_current_request():
            return
        self.request_editor._add_check()

    def _ensure_current_request(self) -> bool:
        requests = self.working.get("requests") or []
        if not (0 <= self.current_request_index < len(requests)):
            QMessageBox.warning(self, "没有选中请求", "请先在左侧请求列表中选择一个请求。")
            return False
        return True

    def cancel_edit(self) -> None:
        if self.doc is None:
            return
        if self.doc.dirty:
            answer = QMessageBox.question(
                self, "取消编辑",
                "放弃当前未保存的修改，并重新加载磁盘上的配置？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        path = self.doc.path
        self.load_path(str(path))
        self.status_label.setText(f"{path.name}  ·  已取消未保存修改")

    def confirm_discard(self) -> bool:
        if self.doc is None or not self.doc.dirty:
            return True
        answer = QMessageBox.question(
            self, "未保存的修改",
            f"{self.doc.path.name} 有未保存的修改，是否保存？",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        return answer == QMessageBox.StandardButton.Discard

    def maybe_leave(self) -> bool:
        return self.confirm_discard()

    # ------------------------------------------------------------------ 变量

    @staticmethod
    def _fill_vars(table: QTableWidget, data: dict[str, Any]) -> None:
        table.blockSignals(True)
        table.setRowCount(0)
        for key, value in (data or {}).items():
            row = table.rowCount()
            table.insertRow(row)
            table.setItem(row, 0, QTableWidgetItem(str(key)))
            table.setItem(row, 1, QTableWidgetItem("" if value is None else str(value)))
        table.blockSignals(False)

    @staticmethod
    def _set_combo_value_by_data(combo: QComboBox, value: Any) -> None:
        index = combo.findData(value)
        if index < 0:
            index = 0
        combo.setCurrentIndex(index)

    @staticmethod
    def _set_line(line: QLineEdit, text: str) -> None:
        line.setText(text)
        line.setCursorPosition(0)

    @staticmethod
    def _set_combo_text(combo: QComboBox, value: str) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)
        elif combo.isEditable():
            combo.setEditText(value)
        else:
            combo.setCurrentIndex(0)

    @staticmethod
    def _read_vars(table: QTableWidget) -> dict[str, str]:
        result: dict[str, str] = {}
        for row in range(table.rowCount()):
            key = table.item(row, 0)
            value = table.item(row, 1)
            if key and key.text().strip():
                result[key.text().strip()] = value.text() if value else ""
        return result

    @staticmethod
    def _add_var(table: QTableWidget) -> None:
        row = table.rowCount()
        table.insertRow(row)
        table.setItem(row, 0, QTableWidgetItem(""))
        table.setItem(row, 1, QTableWidgetItem(""))
        table.editItem(table.item(row, 0))

    @staticmethod
    def _remove_var(table: QTableWidget) -> None:
        rows = sorted({index.row() for index in table.selectedIndexes()}, reverse=True)
        for row in rows:
            table.removeRow(row)

    # ------------------------------------------------------------------ 请求

    def _on_request_selected(self, row: int) -> None:
        if self._loading:
            return
        self._select_request(row)

    def _select_request(self, row: int) -> None:
        requests = self.working.get("requests") or []
        if not (0 <= row < len(requests)):
            return
        self._collect_current_request()
        self.current_request_index = row
        self.request_editor.load(requests[row])

    def _collect_current_request(self) -> None:
        if self.current_request_index < 0:
            return
        requests = self.working.get("requests") or []
        if self.current_request_index >= len(requests):
            return
        requests[self.current_request_index] = self.request_editor.collect()
        self.working["requests"] = requests

    def _refresh_request_list(self, select: int | None = None) -> None:
        self.request_list.blockSignals(True)
        self.request_list.clear()
        for index, request in enumerate(self.working.get("requests") or []):
            self.request_list.addItem(
                f"{index + 1}. {request.get('id', 'request')}  [{str(request.get('method', 'GET')).upper()}]"
            )
        self.request_list.blockSignals(False)
        if select is not None and 0 <= select < self.request_list.count():
            self.request_list.setCurrentRow(select)
            self._select_request(select)

    def _add_request(self) -> None:
        self._collect_current_request()
        requests = self.working.setdefault("requests", [])
        request = _new_request(len(requests) + 1)
        existing = {item.get("id") for item in requests}
        while request["id"] in existing:
            request["id"] = f"request_{len(requests) + 1}_{len(existing)}"
        requests.append(request)
        self._refresh_request_list(select=len(requests) - 1)
        self._mark_dirty()

    def _duplicate_request(self) -> None:
        self._collect_current_request()
        requests = self.working.setdefault("requests", [])
        row = self.request_list.currentRow()
        if not (0 <= row < len(requests)):
            return
        duplicate = copy.deepcopy(requests[row])
        used = {item.get("id") for item in requests}
        base = str(duplicate.get("id") or "request") + "_copy"
        candidate = base
        index = 2
        while candidate in used:
            candidate = f"{base}_{index}"
            index += 1
        duplicate["id"] = candidate
        requests.append(duplicate)
        self._refresh_request_list(select=len(requests) - 1)
        self._mark_dirty()

    def _remove_request(self) -> None:
        self._collect_current_request()
        requests = self.working.setdefault("requests", [])
        row = self.request_list.currentRow()
        if not (0 <= row < len(requests)):
            return
        if len(requests) == 1:
            QMessageBox.warning(self, "至少一个请求", "配置至少需要保留一个请求。")
            return
        answer = QMessageBox.question(self, "删除请求", f"确定删除 {requests[row].get('id')}？")
        if answer != QMessageBox.StandardButton.Yes:
            return
        requests.pop(row)
        self.current_request_index = -1
        self._refresh_request_list(select=min(row, len(requests) - 1))
        self._mark_dirty()

    def _move_request(self, offset: int) -> None:
        self._collect_current_request()
        requests = self.working.setdefault("requests", [])
        row = self.request_list.currentRow()
        target = row + offset
        if not (0 <= row < len(requests) and 0 <= target < len(requests)):
            return
        requests[row], requests[target] = requests[target], requests[row]
        self.current_request_index = -1
        self._refresh_request_list(select=target)
        self._mark_dirty()

    def _editor_changed(self) -> None:
        self._mark_dirty()
        row = self.request_list.currentRow()
        if 0 <= row < self.request_list.count():
            item = self.request_list.item(row)
            if item is not None:
                item.setText(
                    f"{row + 1}. {self.request_editor.id_edit.text() or 'request'}  "
                    f"[{self.request_editor.method_combo.currentText()}]"
                )

    # ------------------------------------------------------------------ 分类

    def _refresh_classify_table(self) -> None:
        self.classify_table.blockSignals(True)
        self.classify_table.setRowCount(0)
        for rule in self.classify_rules:
            row = self.classify_table.rowCount()
            self.classify_table.insertRow(row)
            values = [rule.get("if") or "（else）", rule.get("result", ""),
                      rule.get("label", ""), rule.get("reason", "")]
            for column, value in enumerate(values):
                self.classify_table.setItem(row, column, QTableWidgetItem(str(value)))
        self.classify_table.blockSignals(False)

    def _add_classify(self) -> None:
        dialog = RuleDialog("添加分类规则", allow_stop=False, parent=self)
        if dialog.exec():
            self.classify_rules.append(dialog.result_rule)
            self._refresh_classify_table()
            self._mark_dirty()

    def _edit_classify(self, index=None) -> None:
        row = index.row() if hasattr(index, "row") else self.classify_table.currentRow()
        if not (0 <= row < len(self.classify_rules)):
            return
        dialog = RuleDialog("编辑分类规则", self.classify_rules[row], allow_stop=False, parent=self)
        if dialog.exec():
            self.classify_rules[row] = dialog.result_rule
            self._refresh_classify_table()
            self._mark_dirty()

    def _remove_classify(self) -> None:
        row = self.classify_table.currentRow()
        if 0 <= row < len(self.classify_rules):
            self.classify_rules.pop(row)
            self._refresh_classify_table()
            self._mark_dirty()

    def _move_classify(self, offset: int) -> None:
        row = self.classify_table.currentRow()
        target = row + offset
        if 0 <= row < len(self.classify_rules) and 0 <= target < len(self.classify_rules):
            self.classify_rules[row], self.classify_rules[target] = (
                self.classify_rules[target], self.classify_rules[row]
            )
            self._refresh_classify_table()
            self.classify_table.selectRow(target)
            self._mark_dirty()

    # ------------------------------------------------------------------ 源码

    def _on_tab_changed(self, index: int) -> None:
        if index == 1 and self.doc is not None:
            self.refresh_source()

    def refresh_source(self) -> None:
        if self.doc is None:
            return
        self._collect_all()
        self.doc.data = self.working
        self.source_edit.blockSignals(True)
        self.source_edit.setPlainText(self.doc.to_yaml())
        self.source_edit.blockSignals(False)

    def _parse_source(self) -> dict[str, Any]:
        text = self.source_edit.toPlainText().strip()
        if not text:
            raise ConfigError("源码为空")
        if text.startswith("{"):
            data = json.loads(text)
        else:
            import yaml

            data = yaml.safe_load(text)
        if not isinstance(data, dict):
            raise ConfigError("配置根节点必须是对象")
        return data

    def apply_source(self) -> None:
        try:
            data = self._parse_source()
            config_from_dict(copy.deepcopy(data), source_path=str(self.doc.path) if self.doc else "")
        except (ConfigError, ValueError) as exc:
            QMessageBox.critical(self, "源码无效", str(exc))
            return
        if self.doc is None:
            return
        self.doc.data = data
        self.working = data
        self._populate()
        self.doc.dirty = True
        self._update_status()
        self.tabs.setCurrentIndex(0)

    # ------------------------------------------------------------------ 输入框/状态

    def _on_focus_changed(self, old: QWidget | None, new: QWidget | None) -> None:
        if new is None or not self.isAncestorOf(new):
            return
        if isinstance(new, (QLineEdit, QPlainTextEdit)):
            self._last_editor = new

    def _insert_snippet(self, snippet: str) -> None:
        editor = self._last_editor
        if editor is None:
            QApplication.clipboard().setText(snippet)
            self.status_label.setText("已复制片段到剪贴板（先点击一个输入框再插入）")
            return
        if isinstance(editor, QPlainTextEdit):
            editor.textCursor().insertText(snippet)
        elif isinstance(editor, QLineEdit):
            editor.insert(snippet)
        self.status_label.setText("已插入方法片段")

    def _on_output_format_changed(self, *_args) -> None:
        fmt = self.output_format_combo.currentData() if hasattr(self, "output_format_combo") else ""
        if hasattr(self, "output_fields_edit"):
            self.output_fields_edit.setEnabled(bool(fmt))
            self.output_template_edit.setEnabled(fmt == "text")
        if not self._loading:
            self._mark_dirty()

    def _mark_dirty(self, *_args) -> None:
        if self._loading or self.doc is None:
            return
        self.doc.dirty = True
        self._update_status()

    def _update_status(self) -> None:
        has_doc = self.doc is not None
        for button in (self.save_btn, self.save_as_btn, self.cancel_btn,
                       self.validate_btn, self.debug_btn, self.use_btn, self.delete_btn):
            button.setEnabled(has_doc)
        if not has_doc:
            self.status_label.setText("选择左侧配置开始编辑")
            self.dirty_badge.set_status("muted", "无配置")
            return
        state = "未保存修改" if self.doc.dirty else "已保存"
        self.status_label.setText(f"{self.doc.path.name}  ·  {Path(self.doc.path).parent}")
        self.dirty_badge.set_status("free" if self.doc.dirty else "paid", state)
        # 同步当前列表项的星号
        current_path = str(self.doc.path)
        for row in range(self.config_list.count()):
            item = self.config_list.item(row)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == current_path:
                base = item.text().rstrip(" *")
                item.setText(base + (" *" if self.doc.dirty else ""))
                break
