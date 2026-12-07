"""运行控制台：多配置任务、单行任务列表、任务详情与实时结果。"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ...core.combos import load_combos
from ...core.config import ConfigError, load_config
from ...core.engine import EngineSettings
from ...core.models import Proxy
from ...core.proxies import fetch_text, load_proxies, parse_proxy_lines
from ...paths import CONFIG_DIR, DATA_DIR
from ...settings import AppSettings
from ..models import ResultTableModel
from ..runner_thread import FetchTextThread, RunnerThread
from ..state import AppState
from ..theme import COLORS
from ..widgets import Badge, Card, LogView, StatCard

PROXY_MODES = [
    ("直连（不使用代理）", "none"),
    ("默认代理 URL（代理池）", "default"),
    ("代理池已配置代理", "pool"),
    ("代理文件", "file"),
    ("URL 列表（导入一次）", "url_list"),
    ("直接请求 URL（动态）", "url_api"),
]
_PROXY_LABELS = {value: label for label, value in PROXY_MODES}
PROXY_PROTOCOLS = [
    ("HTTP / HTTPS", "http"),
    ("SOCKS4", "socks4"),
    ("SOCKS5", "socks5"),
]
_PROTOCOL_LABELS = {value: label for label, value in PROXY_PROTOCOLS}
_STATUS_COLORS = {
    "运行中": COLORS["green"],
    "停止中": COLORS["amber"],
    "已完成": COLORS["cyan"],
    "已停止": COLORS["muted"],
    "错误": COLORS["red"],
    "待运行": COLORS["muted"],
}


@dataclass
class RunTask:
    config_path: str
    config_name: str
    settings: EngineSettings
    proxy_mode: str = "none"
    proxy_protocol: str = "http"
    proxy_file: str = ""
    proxy_urls: dict[str, str] = field(
        default_factory=lambda: {"http": "", "socks4": "", "socks5": ""}
    )
    proxies: list[Proxy] = field(default_factory=list)
    status: str = "待运行"
    stats: dict[str, Any] = field(default_factory=dict)
    results: list[dict[str, Any]] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    runner: RunnerThread | None = None
    run_id: str = ""
    error: str = ""
    combo_count: int = 0

    def __post_init__(self) -> None:
        if self.proxy_protocol not in _PROTOCOL_LABELS:
            self.proxy_protocol = "http"
        for key in ("http", "socks4", "socks5"):
            self.proxy_urls.setdefault(key, "")

    @property
    def proxy_source(self) -> str:
        if self.proxy_mode == "file":
            return self.proxy_file
        if self.proxy_mode in ("url_list", "url_api", "default"):
            return self.proxy_urls.get(self.proxy_protocol, "")
        return ""

    @property
    def running(self) -> bool:
        return self.runner is not None and self.runner.isRunning()

    @property
    def progress(self) -> float:
        try:
            return float(self.stats.get("progress", 0))
        except (TypeError, ValueError):
            return 0.0

    def proxy_label(self) -> str:
        if self.proxy_mode == "none":
            return "直连"
        if self.proxy_mode == "pool":
            return "代理池"
        protocol = _PROTOCOL_LABELS.get(self.proxy_protocol, self.proxy_protocol).upper()
        source = self.proxy_source.strip()
        if self.proxy_mode == "default":
            return f"{protocol} 默认 URL"
        if self.proxy_mode == "file":
            return f"{protocol} 文件 · {Path(source).name}" if source else f"{protocol} 文件（未选择）"
        if self.proxy_mode == "url_list":
            return f"{protocol} 列表" + (f" · {_short_url(source)}" if source else "")
        if self.proxy_mode == "url_api":
            return f"{protocol} 动态" + (f" · {_short_url(source)}" if source else "")
        return _PROXY_LABELS.get(self.proxy_mode, self.proxy_mode)


def _short_url(value: str, limit: int = 38) -> str:
    value = str(value or "")
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


class TaskTableModel(QAbstractTableModel):
    COLUMNS = ["配置", "账号", "代理", "并发", "状态", "进度", "付费", "免费", "无效", "错误", "速度"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tasks: list[RunTask] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.tasks)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self.tasks)):
            return None
        task = self.tasks[index.row()]
        stats = task.stats or {}
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if column == 0:
                return task.config_name
            if column == 1:
                return str(task.combo_count)
            if column == 2:
                return task.proxy_label()
            if column == 3:
                return str(task.settings.concurrency)
            if column == 4:
                return task.status
            if column == 5:
                return f"{task.progress:.0f}%"
            if column == 6:
                return str(stats.get("paid", 0))
            if column == 7:
                return str(stats.get("free", 0))
            if column == 8:
                return str(stats.get("invalid", 0))
            if column == 9:
                return str(stats.get("error", 0))
            if column == 10:
                return f"{float(stats.get('cpm', 0)):.0f}/min"
        elif role == Qt.ItemDataRole.ForegroundRole:
            if column == 4:
                return QColor(_STATUS_COLORS.get(task.status, COLORS["text"]))
            if column in (1, 3, 5, 6, 7, 8, 9, 10):
                return QColor(COLORS["muted"])
        elif role == Qt.ItemDataRole.TextAlignmentRole and column in (1, 3, 4, 5, 6, 7, 8, 9, 10):
            return int(Qt.AlignmentFlag.AlignCenter)
        elif role == Qt.ItemDataRole.ToolTipRole:
            return task.error or f"{task.config_path}\n{task.proxy_label()}"
        elif role == Qt.ItemDataRole.UserRole:
            return task
        return None

    def set_tasks(self, tasks: list[RunTask]) -> None:
        self.beginResetModel()
        self.tasks = list(tasks)
        self.endResetModel()

    def add_task(self, task: RunTask) -> None:
        self.beginInsertRows(QModelIndex(), len(self.tasks), len(self.tasks))
        self.tasks.append(task)
        self.endInsertRows()

    def remove_task(self, task: RunTask) -> None:
        try:
            row = self.tasks.index(task)
        except ValueError:
            return
        self.beginRemoveRows(QModelIndex(), row, row)
        self.tasks.pop(row)
        self.endRemoveRows()

    def update_task(self, task: RunTask) -> None:
        try:
            row = self.tasks.index(task)
        except ValueError:
            return
        self.dataChanged.emit(self.index(row, 0), self.index(row, len(self.COLUMNS) - 1))

    def task_at(self, row: int) -> RunTask | None:
        return self.tasks[row] if 0 <= row < len(self.tasks) else None


class AddTasksDialog(QDialog):
    def __init__(self, configs: list[dict[str, Any]], existing: set[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("添加运行任务")
        self.resize(560, 480)
        layout = QVBoxLayout(self)
        hint = QLabel("勾选要同时运行的配置；每个配置一行，任务之间相互独立。")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.list_widget = QListWidget()
        for item in configs:
            if not item.get("ok"):
                continue
            path = str(item["path"])
            if path in existing:
                continue
            entry = QListWidgetItem(f"{item.get('name')}  ·  {item.get('requests', 0)} 请求")
            entry.setData(Qt.ItemDataRole.UserRole, path)
            entry.setFlags(entry.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            entry.setCheckState(Qt.CheckState.Unchecked)
            entry.setToolTip(str(path))
            self.list_widget.addItem(entry)
        layout.addWidget(self.list_widget, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected_paths(self) -> list[str]:
        paths = []
        for row in range(self.list_widget.count()):
            item = self.list_widget.item(row)
            if item.checkState() == Qt.CheckState.Checked:
                paths.append(str(item.data(Qt.ItemDataRole.UserRole)))
        return paths


class RunPage(QWidget):
    run_completed = Signal()

    def __init__(self, state: AppState, parent=None):
        super().__init__(parent)
        self.state = state
        self.settings: AppSettings = state.settings
        self.tasks: list[RunTask] = []
        self.current_task: RunTask | None = None
        self._detail_loading = False
        self._fetch_thread: FetchTextThread | None = None
        self._proxy_test_thread: FetchTextThread | None = None
        self._build_ui()
        self.state.combos_changed.connect(self._on_combos_changed)
        self.state.configs_changed.connect(self._on_configs_changed)
        self._restore_settings()
        self._update_task_count()
        self._clear_detail()

    # ------------------------------------------------------------------ 布局

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.view_stack = QStackedWidget()
        outer.addWidget(self.view_stack)

        self.list_page = QWidget()
        root = QVBoxLayout(self.list_page)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(10)
        self.view_stack.addWidget(self.list_page)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("运行控制台")
        title.setObjectName("PageTitle")
        subtitle = QLabel("多配置同时运行；进入时只显示运行配置列表，点击任务行进入详情")
        subtitle.setObjectName("PageSub")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        self.run_badge = Badge("就绪", "muted")
        header.addWidget(self.run_badge)
        root.addLayout(header)

        combo_card = Card("账号数据源", "同一批 combo 会应用到所有任务")
        combo_row = QHBoxLayout()
        self.combo_line = QLineEdit()
        self.combo_line.setPlaceholderText("选择 user:pass 文件；所有任务共用")
        self.combo_line.editingFinished.connect(self._combo_path_edited)
        combo_row.addWidget(self.combo_line, 1)
        browse_btn = QPushButton("浏览")
        browse_btn.setObjectName("GhostButton")
        browse_btn.clicked.connect(self._browse_combos)
        combo_row.addWidget(browse_btn)
        self.combo_count = QLabel("未加载账号")
        self.combo_count.setObjectName("Tiny")
        combo_row.addWidget(self.combo_count)
        combo_card.add_layout(combo_row)
        root.addWidget(combo_card)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        add_btn = QPushButton("＋ 添加配置")
        add_btn.setObjectName("PrimaryButton")
        add_btn.clicked.connect(self.add_configs)
        self.start_all_btn = QPushButton("▶ 开始全部")
        self.start_all_btn.setObjectName("PrimaryButton")
        self.start_all_btn.clicked.connect(self.start_all)
        self.stop_all_btn = QPushButton("■ 停止全部")
        self.stop_all_btn.setObjectName("DangerButton")
        self.stop_all_btn.clicked.connect(self.stop_all)
        self.stop_all_btn.setEnabled(False)
        remove_btn = QPushButton("移除当前任务")
        remove_btn.setObjectName("GhostButton")
        remove_btn.clicked.connect(self.remove_current_task)
        self.task_hint = QLabel("还没有任务，点击「＋ 添加配置」")
        self.task_hint.setObjectName("Tiny")
        toolbar.addWidget(add_btn)
        toolbar.addWidget(self.start_all_btn)
        toolbar.addWidget(self.stop_all_btn)
        toolbar.addWidget(remove_btn)
        toolbar.addSpacing(6)
        toolbar.addWidget(self.task_hint, 1)
        root.addLayout(toolbar)

        tasks_card = Card("运行任务", "单行显示；点击任意行进入对应任务详情")
        self.task_model = TaskTableModel(self)
        self.task_table = QTableView()
        self.task_table.setModel(self.task_model)
        self.task_table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.task_table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.task_table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.task_table.setAlternatingRowColors(True)
        self.task_table.verticalHeader().setVisible(False)
        self.task_table.setMinimumHeight(150)
        header_view = self.task_table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 60), (2, 220), (3, 60), (4, 80), (5, 65),
                              (6, 55), (7, 55), (8, 55), (9, 55), (10, 85)):
            header_view.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            header_view.resizeSection(column, width)
        self.task_table.clicked.connect(self._open_task_detail)
        tasks_card.add(self.task_table, 1)
        root.addWidget(tasks_card, 1)

        self.detail_page = QWidget()
        detail_page_layout = QVBoxLayout(self.detail_page)
        detail_page_layout.setContentsMargins(24, 20, 24, 18)
        detail_page_layout.setSpacing(10)
        detail_header = QHBoxLayout()
        back_btn = QPushButton("← 返回任务列表")
        back_btn.setObjectName("GhostButton")
        back_btn.clicked.connect(self.show_task_list)
        detail_header.addWidget(back_btn)
        detail_title = QLabel("任务详情")
        detail_title.setObjectName("PageTitle")
        detail_header.addWidget(detail_title)
        detail_header.addStretch(1)
        self.detail_badge = Badge("待运行", "muted")
        detail_header.addWidget(self.detail_badge)
        detail_page_layout.addLayout(detail_header)
        self.view_stack.addWidget(self.detail_page)

        detail = QWidget()
        detail_layout = QHBoxLayout(detail)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(10)

        # 左：任务设置
        settings_card = Card("任务设置")
        settings_scroll = QScrollArea()
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setFrameShape(QFrame.Shape.NoFrame)
        settings_scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        settings_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollArea > QWidget > QWidget { background: transparent; }"
        )
        settings_scroll.viewport().setStyleSheet("background: transparent;")
        settings_content = QWidget()
        settings_content.setObjectName("SettingsContent")
        settings_content.setStyleSheet("background: transparent;")
        settings_layout = QVBoxLayout(settings_content)
        settings_layout.setContentsMargins(0, 0, 0, 0)
        settings_layout.setSpacing(9)
        self.task_name_label = QLabel("未选择任务")
        self.task_name_label.setObjectName("ValueSmall")
        self.task_path_label = QLabel("—")
        self.task_path_label.setObjectName("Tiny")
        self.task_path_label.setWordWrap(True)
        settings_layout.addWidget(self.task_name_label)
        settings_layout.addWidget(self.task_path_label)

        proxy_group = QGroupBox("代理")
        proxy_layout = QGridLayout(proxy_group)
        proxy_layout.setHorizontalSpacing(6)
        proxy_layout.setVerticalSpacing(7)
        self.proxy_mode_combo = QComboBox()
        for label, value in PROXY_MODES:
            self.proxy_mode_combo.addItem(label, value)
        self.proxy_mode_combo.currentIndexChanged.connect(self._on_proxy_mode_changed)
        self.proxy_protocol_combo = QComboBox()
        for label, value in PROXY_PROTOCOLS:
            self.proxy_protocol_combo.addItem(label, value)
        self.proxy_protocol_combo.currentIndexChanged.connect(self._on_proxy_protocol_changed)
        self.proxy_file_edit = QLineEdit()
        self.proxy_file_edit.setPlaceholderText("代理文件，每行 ip:port 或带协议 URL")
        self.proxy_file_edit.textChanged.connect(self._on_proxy_file_changed)
        self.proxy_http_edit = QLineEdit()
        self.proxy_http_edit.setPlaceholderText("HTTP 代理 URL（返回 ip:port 或 JSON）")
        self.proxy_socks4_edit = QLineEdit()
        self.proxy_socks4_edit.setPlaceholderText("SOCKS4 代理 URL（返回 ip:port 或 JSON）")
        self.proxy_socks5_edit = QLineEdit()
        self.proxy_socks5_edit.setPlaceholderText("SOCKS5 代理 URL（返回 ip:port 或 JSON）")
        for edit, protocol in (
            (self.proxy_http_edit, "http"),
            (self.proxy_socks4_edit, "socks4"),
            (self.proxy_socks5_edit, "socks5"),
        ):
            edit.textChanged.connect(
                lambda text, p=protocol: self._on_proxy_url_changed(p, text)
            )
        self.proxy_browse_btn = QPushButton("文件…")
        self.proxy_browse_btn.setObjectName("GhostButton")
        self.proxy_browse_btn.clicked.connect(self._browse_proxy_source)
        self.proxy_test_btn = QPushButton("测试当前方式")
        self.proxy_test_btn.setObjectName("GhostButton")
        self.proxy_test_btn.clicked.connect(self._test_proxy_source)
        proxy_layout.addWidget(QLabel("方式"), 0, 0)
        proxy_layout.addWidget(self.proxy_mode_combo, 0, 1, 1, 3)
        proxy_layout.addWidget(QLabel("协议"), 1, 0)
        proxy_layout.addWidget(self.proxy_protocol_combo, 1, 1, 1, 3)
        proxy_layout.addWidget(QLabel("代理文件"), 2, 0)
        proxy_layout.addWidget(self.proxy_file_edit, 2, 1, 1, 2)
        proxy_layout.addWidget(self.proxy_browse_btn, 2, 3)
        proxy_layout.addWidget(QLabel("HTTP URL"), 3, 0)
        proxy_layout.addWidget(self.proxy_http_edit, 3, 1, 1, 3)
        proxy_layout.addWidget(QLabel("SOCKS4 URL"), 4, 0)
        proxy_layout.addWidget(self.proxy_socks4_edit, 4, 1, 1, 3)
        proxy_layout.addWidget(QLabel("SOCKS5 URL"), 5, 0)
        proxy_layout.addWidget(self.proxy_socks5_edit, 5, 1, 1, 3)
        row = QHBoxLayout()
        row.addWidget(self.proxy_test_btn)
        row.addStretch(1)
        proxy_layout.addLayout(row, 6, 1, 1, 3)
        proxy_hint = QLabel("每种协议有独立 URL；文件/URL 中未写协议的 ip:port 按上方「协议」解析。")
        proxy_hint.setObjectName("Tiny")
        proxy_hint.setWordWrap(True)
        proxy_layout.addWidget(proxy_hint, 7, 0, 1, 4)
        self.proxy_status = QLabel("直连")
        self.proxy_status.setObjectName("Tiny")
        self.proxy_status.setWordWrap(True)
        proxy_layout.addWidget(self.proxy_status, 8, 0, 1, 4)
        settings_layout.addWidget(proxy_group)

        settings_group = QGroupBox("运行参数")
        sgrid = QGridLayout(settings_group)
        sgrid.setHorizontalSpacing(6)
        sgrid.setVerticalSpacing(7)
        self.concurrency_spin = QSpinBox()
        self.concurrency_spin.setRange(1, 2000)
        self.strategy_combo = QComboBox()
        for label, value in [("轮询", "round_robin"), ("随机", "random"), ("粘性", "sticky"),
                             ("最少使用", "least_used"), ("最少失败", "least_fail")]:
            self.strategy_combo.addItem(label, value)
        self.retries_spin = QSpinBox()
        self.retries_spin.setRange(0, 10)
        self.rate_spin = QDoubleSpinBox()
        self.rate_spin.setRange(0, 5000)
        self.rate_spin.setDecimals(1)
        self.rate_spin.setSpecialValueText("不限")
        self.delay_min_spin = QDoubleSpinBox()
        self.delay_min_spin.setRange(0, 120)
        self.delay_min_spin.setDecimals(2)
        self.delay_max_spin = QDoubleSpinBox()
        self.delay_max_spin.setRange(0, 120)
        self.delay_max_spin.setDecimals(2)
        self.save_invalid_check = QCheckBox("保存无效/错误")
        self.stop_on_hit_check = QCheckBox("命中付费即停")
        sgrid.addWidget(QLabel("并发"), 0, 0)
        sgrid.addWidget(self.concurrency_spin, 0, 1)
        sgrid.addWidget(QLabel("轮换"), 0, 2)
        sgrid.addWidget(self.strategy_combo, 0, 3)
        sgrid.addWidget(QLabel("重试"), 1, 0)
        sgrid.addWidget(self.retries_spin, 1, 1)
        sgrid.addWidget(QLabel("限速/秒"), 1, 2)
        sgrid.addWidget(self.rate_spin, 1, 3)
        sgrid.addWidget(QLabel("延迟最小"), 2, 0)
        sgrid.addWidget(self.delay_min_spin, 2, 1)
        sgrid.addWidget(QLabel("延迟最大"), 2, 2)
        sgrid.addWidget(self.delay_max_spin, 2, 3)
        sgrid.addWidget(self.save_invalid_check, 3, 0, 1, 2)
        sgrid.addWidget(self.stop_on_hit_check, 3, 2, 1, 2)
        settings_layout.addWidget(settings_group)
        settings_layout.addStretch(1)

        actions = QHBoxLayout()
        self.task_start_btn = QPushButton("▶ 启动")
        self.task_start_btn.setObjectName("PrimaryButton")
        self.task_start_btn.clicked.connect(self.start_current_task)
        self.task_pause_btn = QPushButton("⏸ 暂停")
        self.task_pause_btn.setObjectName("GhostButton")
        self.task_pause_btn.clicked.connect(self.toggle_pause_current)
        self.task_stop_btn = QPushButton("■ 停止")
        self.task_stop_btn.setObjectName("DangerButton")
        self.task_stop_btn.clicked.connect(self.stop_current_task)
        actions.addWidget(self.task_start_btn)
        actions.addWidget(self.task_pause_btn)
        actions.addWidget(self.task_stop_btn)
        self.detail_status = QLabel("")
        self.detail_status.setObjectName("Tiny")
        self.detail_status.setWordWrap(True)
        settings_scroll.setWidget(settings_content)
        settings_card.add(settings_scroll, 1)
        settings_card.add_layout(actions)
        settings_card.add(self.detail_status)
        detail_layout.addWidget(settings_card, 0)

        # 右：统计 + 结果 + 日志
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(8)
        stats_row = QHBoxLayout()
        stats_row.setSpacing(8)
        self.stat_done = StatCard("已检测", COLORS["accent"])
        self.stat_paid = StatCard("有效付费", COLORS["green"])
        self.stat_free = StatCard("免费无效", COLORS["amber"])
        self.stat_fail = StatCard("失败", COLORS["red"])
        self.stat_speed = StatCard("速度", COLORS["cyan"])
        for card in (self.stat_done, self.stat_paid, self.stat_free, self.stat_fail, self.stat_speed):
            stats_row.addWidget(card, 1)
        right_layout.addLayout(stats_row)
        progress_row = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress_label = QLabel("—")
        self.progress_label.setObjectName("Tiny")
        progress_row.addWidget(self.progress, 1)
        progress_row.addWidget(self.progress_label)
        right_layout.addLayout(progress_row)

        result_splitter = QSplitter(Qt.Orientation.Vertical)
        result_card = Card("任务结果", "最近 2000 条")
        self.result_model = ResultTableModel(self)
        self.result_table = QTableView()
        self.result_table.setModel(self.result_model)
        self.result_table.setAlternatingRowColors(True)
        self.result_table.verticalHeader().setVisible(False)
        self.result_table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.result_table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        result_header = self.result_table.horizontalHeader()
        result_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        result_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        result_header.resizeSection(1, 100)
        result_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        result_header.resizeSection(2, 95)
        result_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        result_header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        result_header.resizeSection(4, 130)
        result_header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        result_header.resizeSection(5, 75)
        result_header.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        result_header.resizeSection(6, 120)
        result_card.add(self.result_table, 1)
        result_splitter.addWidget(result_card)
        log_card = Card("任务日志")
        self.log_view = LogView()
        self.log_view.setMinimumHeight(90)
        log_card.add(self.log_view, 1)
        result_splitter.addWidget(log_card)
        result_splitter.setSizes([420, 120])
        right_layout.addWidget(result_splitter, 1)
        detail_layout.addWidget(right, 1)

        detail_page_layout.addWidget(detail, 1)
        self.view_stack.setCurrentWidget(self.list_page)

        self._connect_detail_signals()
        self._set_detail_enabled(False)

    def _connect_detail_signals(self) -> None:
        for widget in (self.concurrency_spin, self.retries_spin):
            widget.valueChanged.connect(self._on_detail_changed)
        self.strategy_combo.currentIndexChanged.connect(self._on_detail_changed)
        self.rate_spin.valueChanged.connect(self._on_detail_changed)
        self.delay_min_spin.valueChanged.connect(self._on_detail_changed)
        self.delay_max_spin.valueChanged.connect(self._on_detail_changed)
        self.save_invalid_check.toggled.connect(self._on_detail_changed)
        self.stop_on_hit_check.toggled.connect(self._on_detail_changed)

    # ------------------------------------------------------------------ 账号 / 设置恢复

    def _restore_settings(self) -> None:
        if self.settings.last_combo and Path(self.settings.last_combo).exists():
            self.combo_line.setText(self.settings.last_combo)
        self._update_combo_label()

    def _update_combo_label(self) -> None:
        if self.state.combos:
            self.combo_count.setText(f"{len(self.state.combos)} 个账号")
        else:
            self.combo_count.setText("未加载账号")

    def _browse_combos(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择账号文件", str(DATA_DIR),
                                              "文本 (*.txt *.lst *.csv);;所有文件 (*)")
        if path:
            self._load_combos(path)

    def _combo_path_edited(self) -> None:
        path = self.combo_line.text().strip()
        if path and Path(path).exists() and not self.state.combos:
            self._load_combos(path)

    def _load_combos(self, path: str) -> None:
        try:
            result = load_combos(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "读取账号失败", str(exc))
            return
        self.state.set_combos(result, source=path)
        self.combo_line.setText(path)
        self.settings.last_combo = path
        self.combo_count.setText(
            f"{result.count} 个账号 · 重复 {result.duplicates} · 非法 {result.invalid}"
        )
        self._on_combos_changed()

    def _ensure_combos(self) -> bool:
        if self.state.combos:
            return True
        path = self.combo_line.text().strip()
        if path and Path(path).exists():
            self._load_combos(path)
        if self.state.combos:
            return True
        QMessageBox.warning(self, "缺少账号", "请先导入账号 combo 文件。")
        return False

    def _on_combos_changed(self) -> None:
        self._update_combo_label()
        for task in self.tasks:
            task.combo_count = len(self.state.combos)
        self.task_model.set_tasks(self.tasks)
        if self.current_task is not None:
            try:
                row = self.tasks.index(self.current_task)
            except ValueError:
                row = -1
            if row >= 0:
                self.task_table.selectRow(row)
        self._update_task_count()

    def _on_configs_changed(self) -> None:
        # 配置文件更新后不自动重载运行中的任务；刷新任务的配置名。
        for task in self.tasks:
            try:
                task.config_name = load_config(task.config_path).name
            except Exception:  # noqa: BLE001
                pass
            self.task_model.update_task(task)
        if self.current_task is not None:
            self.task_name_label.setText(self.current_task.config_name)

    # ------------------------------------------------------------------ 任务

    def add_configs(self) -> None:
        if not self.state.configs:
            QMessageBox.information(self, "没有配置", "当前没有任何检测配置，请先在「配置列表」中导入。")
            return
        existing = {task.config_path for task in self.tasks}
        dialog = AddTasksDialog(self.state.configs, existing, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        paths = dialog.selected_paths()
        if not paths:
            QMessageBox.information(self, "未选择配置", "请勾选至少一个配置。")
            return
        added = 0
        for path in paths:
            task = self._make_task(path)
            if task is None:
                continue
            self.tasks.append(task)
            self.task_model.add_task(task)
            added += 1
        if added:
            self._update_task_count()
            self.task_table.selectRow(len(self.tasks) - 1)
        else:
            QMessageBox.information(self, "没有新增", "选择的配置都已在任务列表中。")

    def _make_task(self, path: str) -> RunTask | None:
        if any(task.config_path == path for task in self.tasks):
            return None
        try:
            config = load_config(path)
        except ConfigError as exc:
            QMessageBox.critical(self, "配置无效", f"{path}\n{exc}")
            return None
        settings = EngineSettings(
            concurrency=max(1, self.settings.concurrency),
            use_proxy=False,
            proxy_strategy=self.settings.proxy_strategy,
            retries=max(0, self.settings.retries),
            retry_delay=1.0,
            rate_limit=max(0.0, self.settings.rate_limit),
            delay_min=max(0.0, self.settings.delay_min),
            delay_max=max(0.0, self.settings.delay_max),
            save_invalid=self.settings.save_invalid,
            stop_on_hit=self.settings.stop_on_hit,
        )
        return RunTask(
            config_path=str(path),
            config_name=config.name,
            settings=settings,
            proxy_mode="default" if self.settings.default_proxy_url.strip() else "none",
            proxy_protocol="http",
            proxy_file="",
            proxy_urls={"http": "", "socks4": "", "socks5": ""},
            combo_count=len(self.state.combos),
        )

    def select_config(self, path: str) -> None:
        for row, task in enumerate(self.tasks):
            if task.config_path == path:
                self.task_table.selectRow(row)
                return
        task = self._make_task(path)
        if task is None:
            return
        self.tasks.append(task)
        self.task_model.add_task(task)
        self._update_task_count()
        self.task_table.selectRow(len(self.tasks) - 1)

    def _open_task_detail(self, index: QModelIndex) -> None:
        task = self.task_model.task_at(index.row()) if index.isValid() else None
        if task is None:
            return
        self.current_task = task
        self._load_detail(task)
        self.view_stack.setCurrentWidget(self.detail_page)

    def show_task_list(self) -> None:
        self.view_stack.setCurrentWidget(self.list_page)
        self.task_model.set_tasks(self.tasks)
        if self.current_task is not None:
            try:
                row = self.tasks.index(self.current_task)
            except ValueError:
                row = -1
            if row >= 0:
                self.task_table.selectRow(row)
        self._update_task_count()

    def _update_detail_badge(self, task: RunTask) -> None:
        mapping = {
            "运行中": "info", "已暂停": "free", "待运行": "muted",
            "已完成": "paid", "已停止": "muted", "停止中": "free", "错误": "error",
        }
        self.detail_badge.set_status(mapping.get(task.status, "muted"), task.status)
        self.task_name_label.setText(task.config_name)
        self.task_path_label.setText(task.config_path)

    def _load_detail(self, task: RunTask) -> None:
        self._detail_loading = True
        try:
            self._set_detail_enabled(True)
            self.task_name_label.setText(task.config_name)
            self.task_path_label.setText(task.config_path)
            mode_index = self.proxy_mode_combo.findData(task.proxy_mode)
            self.proxy_mode_combo.setCurrentIndex(max(0, mode_index))
            protocol_index = self.proxy_protocol_combo.findData(task.proxy_protocol)
            self.proxy_protocol_combo.setCurrentIndex(max(0, protocol_index))
            self.proxy_file_edit.setText(task.proxy_file)
            self.proxy_http_edit.setText(task.proxy_urls.get("http", ""))
            self.proxy_socks4_edit.setText(task.proxy_urls.get("socks4", ""))
            self.proxy_socks5_edit.setText(task.proxy_urls.get("socks5", ""))
            self.concurrency_spin.setValue(task.settings.concurrency)
            strategy_index = self.strategy_combo.findData(task.settings.proxy_strategy)
            self.strategy_combo.setCurrentIndex(max(0, strategy_index))
            self.retries_spin.setValue(task.settings.retries)
            self.rate_spin.setValue(task.settings.rate_limit)
            self.delay_min_spin.setValue(task.settings.delay_min)
            self.delay_max_spin.setValue(task.settings.delay_max)
            self.save_invalid_check.setChecked(task.settings.save_invalid)
            self.stop_on_hit_check.setChecked(task.settings.stop_on_hit)
            self._refresh_proxy_controls(task)
            self.result_model.set_rows(task.results)
            self.log_view.clear()
            for line in task.logs[-500:]:
                self.log_view.log(line, _log_level(line))
            self._update_stats_view(task)
            self._update_task_buttons(task)
            self._update_detail_badge(task)
        finally:
            self._detail_loading = False

    def _clear_detail(self) -> None:
        self._detail_loading = True
        try:
            self.task_name_label.setText("未选择任务")
            self.task_path_label.setText("—")
            self.proxy_status.setText("—")
            self.result_model.clear()
            self.log_view.clear()
            for card in (self.stat_done, self.stat_paid, self.stat_free, self.stat_fail, self.stat_speed):
                card.set_value("0")
            self.progress.setValue(0)
            self.progress_label.setText("—")
            self._set_detail_enabled(False)
        finally:
            self._detail_loading = False

    def _set_detail_enabled(self, enabled: bool) -> None:
        for widget in (self.proxy_mode_combo, self.proxy_protocol_combo,
                       self.proxy_file_edit, self.proxy_http_edit,
                       self.proxy_socks4_edit, self.proxy_socks5_edit,
                       self.proxy_browse_btn, self.proxy_test_btn,
                       self.concurrency_spin, self.strategy_combo, self.retries_spin,
                       self.rate_spin, self.delay_min_spin, self.delay_max_spin,
                       self.save_invalid_check, self.stop_on_hit_check,
                       self.task_start_btn, self.task_pause_btn, self.task_stop_btn):
            widget.setEnabled(enabled)

    def _on_detail_changed(self, *_args) -> None:
        if self._detail_loading or self.current_task is None:
            return
        task = self.current_task
        task.settings.concurrency = self.concurrency_spin.value()
        task.settings.proxy_strategy = self.strategy_combo.currentData() or "round_robin"
        task.settings.retries = self.retries_spin.value()
        task.settings.rate_limit = self.rate_spin.value()
        task.settings.delay_min = self.delay_min_spin.value()
        task.settings.delay_max = self.delay_max_spin.value()
        task.settings.save_invalid = self.save_invalid_check.isChecked()
        task.settings.stop_on_hit = self.stop_on_hit_check.isChecked()
        self.task_model.update_task(task)

    # ------------------------------------------------------------------ 代理设置

    def _on_proxy_mode_changed(self, *_args) -> None:
        if self._detail_loading or self.current_task is None:
            return
        task = self.current_task
        task.proxy_mode = str(self.proxy_mode_combo.currentData() or "none")
        self._refresh_proxy_controls(task)
        self.task_model.update_task(task)

    def _on_proxy_protocol_changed(self, *_args) -> None:
        if self._detail_loading or self.current_task is None:
            return
        task = self.current_task
        task.proxy_protocol = str(self.proxy_protocol_combo.currentData() or "http")
        self._refresh_proxy_controls(task)
        self.task_model.update_task(task)

    def _refresh_proxy_controls(self, task: RunTask) -> None:
        self.proxy_browse_btn.setEnabled(True)
        self.proxy_test_btn.setEnabled(task.proxy_mode != "none")
        self.proxy_status.setText(
            "直连（未启用代理）" if task.proxy_mode == "none"
            else f"当前使用：{self._proxy_hint(task)}"
        )

    def _proxy_hint(self, task: RunTask) -> str:
        protocol = _PROTOCOL_LABELS.get(task.proxy_protocol, task.proxy_protocol).upper()
        if task.proxy_mode == "none":
            return "直连（未启用代理）"
        if task.proxy_mode == "pool":
            return f"代理池已配置 {len(self.state.proxies)} 个代理（协议以代理自身 scheme 为准）"
        if task.proxy_mode == "default":
            url = self.settings.default_proxy_url
            return f"{protocol} 默认 URL：{url}" if url else f"{protocol} 默认 URL 未设置"
        if task.proxy_mode == "file":
            return f"{protocol} 代理文件：{task.proxy_file or '未选择'}"
        source = task.proxy_urls.get(task.proxy_protocol, "").strip()
        if task.proxy_mode == "url_list":
            return f"{protocol} 列表 URL：{source or '未填写'}"
        return f"{protocol} 动态 URL：{source or '未填写'}"

    def _on_proxy_file_changed(self, text: str) -> None:
        if self._detail_loading or self.current_task is None:
            return
        task = self.current_task
        task.proxy_file = text.strip()
        if task.proxy_mode == "file":
            self.proxy_status.setText(f"当前使用：{self._proxy_hint(task)}")
            self.task_model.update_task(task)

    def _on_proxy_url_changed(self, protocol: str, text: str) -> None:
        if self._detail_loading or self.current_task is None:
            return
        task = self.current_task
        task.proxy_urls[protocol] = text.strip()
        if task.proxy_protocol == protocol and task.proxy_mode in ("url_list", "url_api", "default"):
            self.proxy_status.setText(f"当前使用：{self._proxy_hint(task)}")
            self.task_model.update_task(task)

    def _browse_proxy_source(self) -> None:
        if self.current_task is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "选择代理文件", str(DATA_DIR),
                                              "文本/JSON (*.txt *.json *.csv);;所有文件 (*)")
        if path:
            self.proxy_file_edit.setText(path)
            self.current_task.proxy_file = path
            self.current_task.proxy_mode = "file"
            self.proxy_mode_combo.setCurrentIndex(self.proxy_mode_combo.findData("file"))

    def _test_proxy_source(self) -> None:
        task = self.current_task
        if task is None:
            return
        mode = task.proxy_mode
        protocol = task.proxy_protocol
        if mode == "pool":
            self.proxy_status.setText(f"代理池：{len(self.state.proxies)} 个代理可用")
            return
        if mode == "file":
            source = task.proxy_file.strip()
        elif mode == "default":
            source = self.settings.default_proxy_url.strip()
        else:
            source = task.proxy_urls.get(protocol, "").strip()
        if not source:
            QMessageBox.information(self, "缺少来源", "当前代理方式还没有配置文件或 URL。")
            return
        scheme = task.proxy_protocol
        if mode == "file":
            try:
                result = load_proxies(source, default_scheme=scheme)
            except Exception as exc:  # noqa: BLE001
                self.proxy_status.setText(f"读取失败：{exc}")
                return
            self.proxy_status.setText(
                f"文件解析：{len(result.proxies)} 个代理"
                f"（{_PROTOCOL_LABELS.get(protocol, protocol).upper()}），{len(result.errors)} 项失败"
            )
            return
        self.proxy_status.setText("正在请求代理 URL…")
        thread = FetchTextThread(source, self)
        thread.fetched.connect(lambda text, s=scheme: self._proxy_test_fetched(text, s))
        thread.failed.connect(lambda message: self.proxy_status.setText(f"请求失败：{message}"))
        thread.finished.connect(thread.deleteLater)
        self._proxy_test_thread = thread
        thread.start()

    def _proxy_test_fetched(self, text: str, default_scheme: str) -> None:
        result = parse_proxy_lines(text, default_scheme=default_scheme)
        self.proxy_status.setText(
            f"请求成功：解析到 {len(result.proxies)} 个代理"
            f"（{_PROTOCOL_LABELS.get(default_scheme, default_scheme).upper()}），"
            f"{len(result.errors)} 项失败"
        )

    # ------------------------------------------------------------------ 启停

    def start_all(self) -> None:
        if not self._ensure_combos():
            return
        if not self.tasks:
            QMessageBox.information(self, "没有任务", "请先添加要运行的配置。")
            return
        errors = []
        for task in list(self.tasks):
            if task.running:
                continue
            try:
                self._start_task(task)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{task.config_name}: {exc}")
                task.status = "错误"
                task.error = str(exc)
                self.task_model.update_task(task)
        if errors:
            QMessageBox.warning(self, "部分任务未启动", "\n".join(errors[:8]))
        self._update_task_count()

    def start_current_task(self) -> None:
        if not self._ensure_combos():
            return
        task = self.current_task
        if task is None:
            QMessageBox.information(self, "没有任务", "请先选择一个任务。")
            return
        try:
            self._start_task(task)
        except Exception as exc:  # noqa: BLE001
            task.status = "错误"
            task.error = str(exc)
            self.task_model.update_task(task)
            QMessageBox.critical(self, "启动失败", str(exc))

    def _start_task(self, task: RunTask) -> None:
        if task.running:
            return
        config = load_config(task.config_path)
        proxies, proxy_sources, fetch_each = self._resolve_proxies(task)
        task.settings.use_proxy = task.proxy_mode != "none"
        task.proxies = list(proxies)
        task.status = "运行中"
        task.error = ""
        task.stats = {}
        task.results.clear()
        task.run_id = uuid.uuid4().hex
        task.logs.append(
            f"开始运行 {task.config_name} · 账号 {len(self.state.combos)} · "
            f"代理 {task.proxy_label()} · 并发 {task.settings.concurrency}"
        )
        self._update_task_count()
        self.task_model.update_task(task)
        if self.current_task is task:
            self.result_model.clear()
        runner = RunnerThread(
            config,
            list(self.state.combos),
            list(proxies),
            task.settings,
            self.state.storage,
            proxy_fetch_each=fetch_each,
            proxy_default_scheme=task.proxy_protocol,
            proxy_sources=proxy_sources,
            parent=self,
        )
        task.runner = runner
        runner.result_ready.connect(lambda data, t=task: self._on_task_result(t, data))
        runner.stats_ready.connect(lambda data, t=task: self._on_task_stats(t, data))
        runner.log_ready.connect(lambda message, t=task: self._on_task_log(t, message))
        runner.run_finished.connect(lambda summary, t=task: self._on_task_finished(t, summary))
        runner.run_failed.connect(lambda message, t=task: self._on_task_failed(t, message))
        runner.finished.connect(lambda t=task, r=runner: self._on_runner_finished(t, r))
        runner.start()
        self._update_task_buttons(task)
        self._update_task_count()
        if self.current_task is task:
            self.detail_status.setText("运行中…")
            self._update_stats_view(task)

    def _configured_remote_sources(self) -> list[tuple[str, str]]:
        sources: list[tuple[str, str]] = []
        for source in self.settings.remote_proxy_sources:
            if not isinstance(source, dict) or not source.get("enabled", True):
                continue
            url = str(source.get("url", "")).strip()
            protocol = str(source.get("protocol", "http")).lower()
            if protocol not in ("http", "socks4", "socks5"):
                protocol = "http"
            if url:
                sources.append((url, protocol))
        return sources

    def _resolve_proxies(self, task: RunTask) -> tuple[list[Proxy], list[tuple[str, str]], bool]:
        mode = task.proxy_mode
        protocol = task.proxy_protocol
        if mode == "none":
            return [], [], False
        if mode == "pool":
            sources = self._configured_remote_sources()
            if not self.state.proxies and not sources:
                raise ValueError("代理池为空；请先导入代理或配置远程代理源")
            return list(self.state.proxies), sources, False
        if mode == "default":
            url = self.settings.default_proxy_url.strip()
            if not url:
                raise ValueError("代理方式为默认 URL，但代理池页面未设置默认代理 URL")
            return [], [(url, protocol)], False
        if mode == "file":
            source = task.proxy_file.strip()
            if not source:
                raise ValueError("请选择代理文件")
            result = load_proxies(source, default_scheme=protocol)
            if not result.proxies:
                raise ValueError(f"代理文件没有有效代理：{source}")
            return result.proxies, [], False
        source = task.proxy_urls.get(protocol, "").strip()
        if mode == "url_list":
            if not source:
                raise ValueError(f"请填写 {protocol.upper()} 的代理 URL 列表地址")
            result = parse_proxy_lines(fetch_text(source), default_scheme=protocol)
            if not result.proxies:
                raise ValueError(f"代理 URL 没有解析到有效代理：{source}")
            return result.proxies, [(source, protocol)], False
        if mode == "url_api":
            if not source:
                raise ValueError(f"请填写 {protocol.upper()} 的动态代理 URL")
            return [], [(source, protocol)], True
        raise ValueError(f"未知代理方式: {mode}")

    def stop_current_task(self) -> None:
        task = self.current_task
        if task is not None and task.runner is not None and task.runner.isRunning():
            task.status = "停止中"
            task.runner.stop()
            self.task_model.update_task(task)
            self._update_task_buttons(task)

    def stop_all(self, wait: bool = False) -> None:
        for task in self.tasks:
            if task.runner is not None and task.runner.isRunning():
                task.status = "停止中"
                task.runner.stop()
                self.task_model.update_task(task)
                if wait:
                    task.runner.wait(3000)
        self._update_task_count()

    def toggle_pause_current(self) -> None:
        task = self.current_task
        if task is None or task.runner is None or not task.runner.isRunning():
            return
        if self.task_pause_btn.text().startswith("⏸"):
            task.runner.pause()
            self.task_pause_btn.setText("▶ 继续")
            task.status = "已暂停"
        else:
            task.runner.resume()
            self.task_pause_btn.setText("⏸ 暂停")
            task.status = "运行中"
        self.task_model.update_task(task)

    def remove_current_task(self) -> None:
        task = self.current_task
        if task is None:
            return
        if task.running:
            answer = QMessageBox.question(self, "任务运行中", "停止并移除当前任务？")
            if answer != QMessageBox.StandardButton.Yes:
                return
            task.runner.stop()
            task.runner.wait(3000)
        self.tasks.remove(task)
        self.task_model.remove_task(task)
        self.current_task = None
        self.task_table.clearSelection()
        self._clear_detail()
        self._update_task_count()
        self.view_stack.setCurrentWidget(self.list_page)

    def any_running(self) -> bool:
        return any(task.running for task in self.tasks)

    # ------------------------------------------------------------------ 任务事件

    def _on_task_result(self, task: RunTask, data: dict[str, Any]) -> None:
        task.results.insert(0, data)
        if len(task.results) > 2000:
            task.results.pop()
        if self.current_task is task:
            self.result_model.add_result(data)
        self.task_model.update_task(task)

    def _on_task_stats(self, task: RunTask, stats: dict[str, Any]) -> None:
        task.stats = stats
        self.task_model.update_task(task)
        if self.current_task is task:
            self._update_stats_view(task)

    def _on_task_log(self, task: RunTask, message: str) -> None:
        task.logs.append(message)
        if len(task.logs) > 2000:
            task.logs.pop(0)
        if self.current_task is task:
            self.log_view.log(message, _log_level(message))
        self.task_model.update_task(task)

    def _on_task_finished(self, task: RunTask, summary: dict[str, Any]) -> None:
        task.stats = summary
        task.status = "已停止" if summary.get("stopped") else "已完成"
        task.logs.append(
            f"任务结束：完成 {summary.get('done', 0)}/{summary.get('total', 0)}，"
            f"付费 {summary.get('paid', 0)}，免费 {summary.get('free', 0)}"
        )
        self.task_model.update_task(task)
        self._update_task_count()
        if self.current_task is task:
            self._update_stats_view(task)
            self._update_detail_badge(task)
            self.log_view.log(task.logs[-1], "accent")
            self.detail_status.setText(task.status)
        self.run_completed.emit()

    def _on_task_failed(self, task: RunTask, message: str) -> None:
        task.status = "错误"
        task.error = message
        task.logs.append(message)
        self.task_model.update_task(task)
        if self.current_task is task:
            self.log_view.log(message, "error")
            self.detail_status.setText("运行失败")
            self._update_detail_badge(task)
        self.run_completed.emit()

    def _on_runner_finished(self, task: RunTask, runner: RunnerThread) -> None:
        if task.runner is runner:
            task.runner = None
        runner.deleteLater()
        if task.status in ("运行中", "停止中", "已暂停"):
            done = int(task.stats.get("done", 0))
            stopped = bool(task.stats.get("stopped"))
            task.status = "已停止" if stopped or not done else "已完成"
        self.task_model.update_task(task)
        if self.current_task is task:
            self._update_task_buttons(task)
            self.detail_status.setText(task.status)
        self._update_task_count()

    def _update_task_buttons(self, task: RunTask) -> None:
        running = task.running
        self.task_start_btn.setEnabled(not running)
        self.task_pause_btn.setEnabled(running)
        self.task_stop_btn.setEnabled(running)
        if not running:
            self.task_pause_btn.setText("⏸ 暂停")

    def _update_stats_view(self, task: RunTask) -> None:
        stats = task.stats or {}
        total = int(stats.get("total") or task.combo_count or len(self.state.combos))
        done = int(stats.get("done", 0))
        paid = int(stats.get("paid", 0))
        free = int(stats.get("free", 0))
        failed = int(stats.get("invalid", 0)) + int(stats.get("error", 0))
        self.stat_done.set_value(str(done), f"共 {total}")
        self.stat_paid.set_value(str(paid))
        self.stat_free.set_value(str(free))
        self.stat_fail.set_value(str(failed))
        self.stat_speed.set_value(f"{float(stats.get('cpm', 0)):.0f}", "次/分钟")
        self.progress.setValue(max(0, min(100, int(stats.get("progress", 0)))))
        self.progress_label.setText(f"{done} / {total}" if total else "—")
        self.detail_status.setText(task.error or task.status)
        self._update_detail_badge(task)

    def _update_task_count(self) -> None:
        running = sum(1 for task in self.tasks if task.running)
        self.task_hint.setText(
            f"{len(self.tasks)} 个任务" + (f"，{running} 个运行中" if running else "")
        )
        self.run_badge.set_status("info" if running else "muted",
                                  f"{running} 个运行中" if running else "就绪")
        self.stop_all_btn.setEnabled(running > 0)
        if self.current_task is not None:
            self._update_detail_badge(self.current_task)


def _log_level(message: str) -> str:
    if message.startswith("[付费]"):
        return "ok"
    if message.startswith("[免费]"):
        return "warn"
    if message.startswith("[错误]"):
        return "error"
    if message.startswith("[无效]"):
        return "muted"
    return "info"
