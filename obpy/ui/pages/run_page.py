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
from ...core.checkpoints import (
    DONE_STATUSES,
    CheckpointStore,
    checkpoint_key,
    combo_hash,
)
from ...core.config import ConfigError, load_config
from ...core.engine import EngineSettings
from ...core.models import Combo, Proxy
from ...core.proxies import load_proxies
from ...paths import CONFIG_DIR, DATA_DIR
from ...settings import AppSettings
from ..models import ResultTableModel
from ..runner_thread import RunnerThread
from ..state import AppState
from ..theme import COLORS
from ..widgets import Badge, Card, LogView, StatCard

PROXY_MODES = [
    ("代理池已配置代理", "pool"),
    ("请求 URL", "url"),
    ("代理文件", "file"),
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
    proxy_mode: str = "pool"
    proxy_urls: dict[str, str] = field(
        default_factory=lambda: {"http": "", "socks4": "", "socks5": ""}
    )
    proxy_files: dict[str, str] = field(
        default_factory=lambda: {"http": "", "socks4": "", "socks5": ""}
    )
    proxies: list[Proxy] = field(default_factory=list)
    combo_path: str = ""
    combos: list[Combo] = field(default_factory=list)
    combo_stats: dict[str, Any] = field(default_factory=dict)
    combo_count: int = 0
    config_sha: str = ""
    resume_enabled: bool = True
    checkpoint_key: str = ""
    checkpoint_hashes: set[str] = field(default_factory=set)
    checkpoint_done: int = 0
    checkpoint_skipped: int = 0
    status: str = "待运行"
    stats: dict[str, Any] = field(default_factory=dict)
    results: list[dict[str, Any]] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    runner: RunnerThread | None = None
    run_id: str = ""
    error: str = ""

    def __post_init__(self) -> None:
        for key in ("http", "socks4", "socks5"):
            self.proxy_urls.setdefault(key, "")
            self.proxy_files.setdefault(key, "")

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
        if self.proxy_mode == "pool":
            return "代理池"
        if self.proxy_mode == "url":
            count = sum(1 for value in self.proxy_urls.values() if value.strip())
            return f"请求 URL · {count} 个协议"
        if self.proxy_mode == "file":
            count = sum(1 for value in self.proxy_files.values() if value.strip())
            return f"代理文件 · {count} 个协议"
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
        self.checkpoints = CheckpointStore(DATA_DIR / "checkpoints")
        self._build_ui()
        self.state.configs_changed.connect(self._on_configs_changed)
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

        combo_group = QGroupBox("账号数据源（当前任务独立）")
        combo_layout = QGridLayout(combo_group)
        combo_layout.setHorizontalSpacing(6)
        combo_layout.setVerticalSpacing(7)
        self.combo_path_edit = QLineEdit()
        self.combo_path_edit.setPlaceholderText("当前任务独立 combo 文件，不与其他任务共享")
        self.combo_path_edit.textChanged.connect(self._on_task_combo_path_changed)
        self.combo_browse_btn = QPushButton("浏览…")
        self.combo_browse_btn.setObjectName("GhostButton")
        self.combo_browse_btn.clicked.connect(self._browse_task_combos)
        self.combo_load_btn = QPushButton("加载")
        self.combo_load_btn.setObjectName("GhostButton")
        self.combo_load_btn.clicked.connect(self._load_current_task_combos)
        combo_layout.addWidget(self.combo_path_edit, 0, 0, 1, 2)
        combo_layout.addWidget(self.combo_browse_btn, 0, 2)
        self.combo_count_label = QLabel("未加载账号")
        self.combo_count_label.setObjectName("Tiny")
        combo_layout.addWidget(self.combo_count_label, 1, 0)
        combo_layout.addWidget(self.combo_load_btn, 1, 2)
        combo_hint = QLabel("每个运行配置单独选择 combo 文件；开始运行前会校验当前任务的数据源。")
        combo_hint.setObjectName("Tiny")
        combo_hint.setWordWrap(True)
        combo_layout.addWidget(combo_hint, 2, 0, 1, 3)
        settings_layout.addWidget(combo_group)

        checkpoint_group = QGroupBox("断点续跑")
        checkpoint_layout = QGridLayout(checkpoint_group)
        checkpoint_layout.setHorizontalSpacing(6)
        checkpoint_layout.setVerticalSpacing(6)
        self.resume_check = QCheckBox("跳过已完成账号（按配置 + combo 文件记录）")
        self.resume_check.setChecked(True)
        self.resume_check.toggled.connect(self._on_resume_toggled)
        self.checkpoint_label = QLabel("暂无断点记录")
        self.checkpoint_label.setObjectName("Tiny")
        self.clear_checkpoint_btn = QPushButton("清除断点")
        self.clear_checkpoint_btn.setObjectName("GhostButton")
        self.clear_checkpoint_btn.clicked.connect(self._clear_checkpoint)
        checkpoint_layout.addWidget(self.resume_check, 0, 0, 1, 2)
        checkpoint_layout.addWidget(self.checkpoint_label, 1, 0)
        checkpoint_layout.addWidget(self.clear_checkpoint_btn, 1, 1)
        checkpoint_hint = QLabel("超时/代理错误不会记为完成；停止或程序退出后可继续处理剩余账号。")
        checkpoint_hint.setObjectName("Tiny")
        checkpoint_hint.setWordWrap(True)
        checkpoint_layout.addWidget(checkpoint_hint, 2, 0, 1, 2)
        settings_layout.addWidget(checkpoint_group)

        proxy_group = QGroupBox("代理")
        proxy_layout = QGridLayout(proxy_group)
        proxy_layout.setHorizontalSpacing(6)
        proxy_layout.setVerticalSpacing(7)
        self.proxy_mode_combo = QComboBox()
        for label, value in PROXY_MODES:
            self.proxy_mode_combo.addItem(label, value)
        self.proxy_mode_combo.currentIndexChanged.connect(self._on_proxy_mode_changed)
        self.proxy_pool_hint = QLabel("")
        self.proxy_pool_hint.setObjectName("Tiny")
        self.proxy_pool_hint.setWordWrap(True)
        self.proxy_url_group = QGroupBox("请求 URL")
        url_grid = QGridLayout(self.proxy_url_group)
        url_grid.setHorizontalSpacing(6)
        url_grid.setVerticalSpacing(7)
        self.proxy_url_edits: dict[str, QLineEdit] = {}
        for row, (label, protocol) in enumerate(PROXY_PROTOCOLS):
            edit = QLineEdit()
            edit.setPlaceholderText(f"{label} 代理 URL（返回 ip:port 或 JSON）")
            edit.textChanged.connect(
                lambda text, p=protocol: self._on_proxy_url_changed(p, text)
            )
            self.proxy_url_edits[protocol] = edit
            url_grid.addWidget(QLabel(label), row, 0)
            url_grid.addWidget(edit, row, 1)
        self.proxy_file_group = QGroupBox("代理文件")
        file_grid = QGridLayout(self.proxy_file_group)
        file_grid.setHorizontalSpacing(6)
        file_grid.setVerticalSpacing(7)
        self.proxy_file_edits: dict[str, QLineEdit] = {}
        self.proxy_file_buttons: dict[str, QPushButton] = {}
        for row, (label, protocol) in enumerate(PROXY_PROTOCOLS):
            edit = QLineEdit()
            edit.setPlaceholderText(f"{label} 代理文件，每行 ip:port 或带协议 URL")
            edit.textChanged.connect(
                lambda text, p=protocol: self._on_proxy_file_changed(p, text)
            )
            browse = QPushButton("浏览…")
            browse.setObjectName("GhostButton")
            browse.clicked.connect(lambda _checked=False, p=protocol: self._browse_proxy_file(p))
            self.proxy_file_edits[protocol] = edit
            self.proxy_file_buttons[protocol] = browse
            file_grid.addWidget(QLabel(label), row, 0)
            file_grid.addWidget(edit, row, 1)
            file_grid.addWidget(browse, row, 2)
        proxy_layout.addWidget(QLabel("方式"), 0, 0)
        proxy_layout.addWidget(self.proxy_mode_combo, 0, 1, 1, 3)
        proxy_layout.addWidget(self.proxy_pool_hint, 1, 0, 1, 4)
        proxy_layout.addWidget(self.proxy_url_group, 2, 0, 1, 4)
        proxy_layout.addWidget(self.proxy_file_group, 3, 0, 1, 4)
        self.proxy_status = QLabel("")
        self.proxy_status.setObjectName("Tiny")
        self.proxy_status.setWordWrap(True)
        proxy_layout.addWidget(self.proxy_status, 4, 0, 1, 4)
        self.proxy_state_label = QLabel("本任务代理池：—")
        self.proxy_state_label.setObjectName("Tiny")
        self.proxy_state_label.setWordWrap(True)
        proxy_layout.addWidget(self.proxy_state_label, 5, 0, 1, 4)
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
        self.max_per_proxy_spin = QSpinBox()
        self.max_per_proxy_spin.setRange(0, 100)
        self.max_per_proxy_spin.setSpecialValueText("不限")
        self.max_per_proxy_spin.setToolTip("同一个代理最多同时承载几个请求；0 表示不限")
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
        sgrid.addWidget(QLabel("每代理并发"), 1, 2)
        sgrid.addWidget(self.max_per_proxy_spin, 1, 3)
        sgrid.addWidget(QLabel("限速/秒"), 2, 0)
        sgrid.addWidget(self.rate_spin, 2, 1)
        sgrid.addWidget(QLabel("延迟最小"), 3, 0)
        sgrid.addWidget(self.delay_min_spin, 3, 1)
        sgrid.addWidget(QLabel("延迟最大"), 3, 2)
        sgrid.addWidget(self.delay_max_spin, 3, 3)
        sgrid.addWidget(self.save_invalid_check, 4, 0, 1, 2)
        sgrid.addWidget(self.stop_on_hit_check, 4, 2, 1, 2)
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
        for widget in (self.concurrency_spin, self.retries_spin, self.max_per_proxy_spin):
            widget.valueChanged.connect(self._on_detail_changed)
        self.strategy_combo.currentIndexChanged.connect(self._on_detail_changed)
        self.rate_spin.valueChanged.connect(self._on_detail_changed)
        self.delay_min_spin.valueChanged.connect(self._on_detail_changed)
        self.delay_max_spin.valueChanged.connect(self._on_detail_changed)
        self.save_invalid_check.toggled.connect(self._on_detail_changed)
        self.stop_on_hit_check.toggled.connect(self._on_detail_changed)

    # ------------------------------------------------------------------ 账号数据源（每任务独立）

    def _browse_task_combos(self) -> None:
        task = self.current_task
        if task is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "选择账号文件", str(DATA_DIR),
                                              "文本 (*.txt *.lst *.csv);;所有文件 (*)")
        if path:
            self._load_task_combos(task, path)

    def _load_current_task_combos(self) -> None:
        task = self.current_task
        if task is None:
            return
        path = self.combo_path_edit.text().strip()
        if not path:
            QMessageBox.information(self, "缺少账号文件", "请先选择当前任务的 combo 文件。")
            return
        self._load_task_combos(task, path)

    def _on_task_combo_path_changed(self, text: str) -> None:
        if self._detail_loading or self.current_task is None:
            return
        task = self.current_task
        text = text.strip()
        if text != task.combo_path:
            task.combo_path = text
            task.combos = []
            task.combo_stats = {}
            task.combo_count = 0
            self.combo_count_label.setText("未加载账号，点击「加载」")
            self._refresh_checkpoint_view(task)
        self.task_model.update_task(task)

    def _load_task_combos(self, task: RunTask, path: str, notify: bool = True) -> bool:
        try:
            result = load_combos(path)
        except Exception as exc:  # noqa: BLE001
            if notify:
                QMessageBox.critical(self, "读取账号失败", str(exc))
            return False
        if not result.combos:
            if notify:
                QMessageBox.warning(self, "没有有效账号", f"{path} 中没有可用账号。")
            return False
        task.combo_path = path
        task.combos = result.combos
        task.combo_stats = {
            "total": result.total_lines,
            "duplicates": result.duplicates,
            "invalid": result.invalid,
        }
        task.combo_count = result.count
        self.settings.last_combo = path
        if self.current_task is task:
            self._detail_loading = True
            try:
                self.combo_path_edit.setText(path)
                self.combo_path_edit.setCursorPosition(0)
                self.combo_count_label.setText(
                    f"{result.count} 个账号 · 重复 {result.duplicates} · 非法 {result.invalid}"
                )
            finally:
                self._detail_loading = False
        self.task_model.update_task(task)
        if self.current_task is task:
            self._refresh_checkpoint_view(task)
        return True

    def _ensure_task_combos(self, task: RunTask, notify: bool = True) -> bool:
        path = task.combo_path.strip()
        if not path:
            if notify:
                QMessageBox.warning(
                    self, "缺少账号", f"任务「{task.config_name}」还没有配置 combo 文件。"
                )
            return False
        if task.combos:
            return True
        return self._load_task_combos(task, path, notify=notify)

    # ------------------------------------------------------------------ 断点续跑

    def _refresh_checkpoint_view(self, task: RunTask) -> None:
        key = ""
        if task.combo_path.strip() and task.config_sha:
            key = checkpoint_key(task.config_path, task.config_sha, task.combo_path)
        task.checkpoint_key = key
        done = self.checkpoints.done(key) if key else set()
        task.checkpoint_hashes = done
        task.checkpoint_done = len(done)
        self.checkpoint_label.setText(
            f"已有 {len(done)} 个完成账号；本次将跳过这些账号" if done else "暂无断点记录"
        )
        self.clear_checkpoint_btn.setEnabled(bool(done) and not task.running)

    def _on_resume_toggled(self, checked: bool) -> None:
        if self._detail_loading or self.current_task is None:
            return
        self.current_task.resume_enabled = bool(checked)

    def _clear_checkpoint(self) -> None:
        task = self.current_task
        if task is None:
            return
        if task.running:
            QMessageBox.information(self, "任务运行中", "请先停止当前任务再清除断点。")
            return
        if not task.checkpoint_key:
            self._refresh_checkpoint_view(task)
        if not task.checkpoint_key:
            return
        answer = QMessageBox.question(
            self, "清除断点", "清除当前配置和 combo 文件的已完成记录？下次会重新检测全部账号。"
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.checkpoints.clear(task.checkpoint_key)
        task.checkpoint_hashes = set()
        task.checkpoint_done = 0
        task.checkpoint_skipped = 0
        self.checkpoint_label.setText("暂无断点记录")
        self.clear_checkpoint_btn.setEnabled(False)

    def _prepare_run_combos(self, task: RunTask, config) -> list[Combo]:
        task.config_sha = config.sha256
        key = checkpoint_key(task.config_path, task.config_sha, task.combo_path)
        task.checkpoint_key = key
        done = self.checkpoints.done(key)
        task.checkpoint_hashes = done
        task.checkpoint_done = len(done)
        if not task.resume_enabled:
            task.checkpoint_skipped = 0
            return list(task.combos)
        remaining = [combo for combo in task.combos if combo_hash(combo) not in done]
        task.checkpoint_skipped = len(task.combos) - len(remaining)
        return remaining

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
            max_per_proxy=max(0, self.settings.max_per_proxy),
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
            config_sha=config.sha256,
            settings=settings,
            proxy_mode="pool",
            proxy_urls={"http": "", "socks4": "", "socks5": ""},
            proxy_files={"http": "", "socks4": "", "socks5": ""},
            combo_path="",
            combos=[],
            combo_count=0,
            combo_stats={},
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
            self.combo_path_edit.setText(task.combo_path)
            self.combo_path_edit.setCursorPosition(0)
            self.resume_check.setChecked(task.resume_enabled)
            self._refresh_checkpoint_view(task)
            if task.combos:
                stats = task.combo_stats or {}
                self.combo_count_label.setText(
                    f"{task.combo_count} 个账号 · 重复 {stats.get('duplicates', 0)} · "
                    f"非法 {stats.get('invalid', 0)}"
                )
            else:
                self.combo_count_label.setText("未加载账号，点击「加载」")
            mode_index = self.proxy_mode_combo.findData(task.proxy_mode)
            self.proxy_mode_combo.setCurrentIndex(max(0, mode_index))
            for protocol, edit in self.proxy_url_edits.items():
                edit.setText(task.proxy_urls.get(protocol, ""))
            for protocol, edit in self.proxy_file_edits.items():
                edit.setText(task.proxy_files.get(protocol, ""))
            self.concurrency_spin.setValue(task.settings.concurrency)
            self.max_per_proxy_spin.setValue(max(0, task.settings.max_per_proxy))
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
            self.combo_path_edit.setText("")
            self.combo_count_label.setText("未加载账号")
            self.checkpoint_label.setText("暂无断点记录")
            self.resume_check.setChecked(True)
            self.proxy_status.setText("—")
            self.proxy_state_label.setText("本任务代理池：—")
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
        widgets = [self.proxy_mode_combo,
                   self.combo_path_edit, self.combo_browse_btn, self.combo_load_btn,
                   self.resume_check, self.clear_checkpoint_btn,
                   self.concurrency_spin, self.strategy_combo, self.retries_spin,
                   self.max_per_proxy_spin,
                   self.rate_spin, self.delay_min_spin, self.delay_max_spin,
                   self.save_invalid_check, self.stop_on_hit_check,
                   self.task_start_btn, self.task_pause_btn, self.task_stop_btn]
        widgets.extend(self.proxy_url_edits.values())
        widgets.extend(self.proxy_file_edits.values())
        widgets.extend(self.proxy_file_buttons.values())
        for widget in widgets:
            widget.setEnabled(enabled)

    def _on_detail_changed(self, *_args) -> None:
        if self._detail_loading or self.current_task is None:
            return
        task = self.current_task
        task.settings.concurrency = self.concurrency_spin.value()
        task.settings.max_per_proxy = self.max_per_proxy_spin.value()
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
        self.current_task.proxy_mode = str(self.proxy_mode_combo.currentData() or "pool")
        self._refresh_proxy_controls(self.current_task)
        self.task_model.update_task(self.current_task)

    def _refresh_proxy_controls(self, task: RunTask) -> None:
        is_pool = task.proxy_mode == "pool"
        self.proxy_pool_hint.setVisible(is_pool)
        self.proxy_url_group.setVisible(task.proxy_mode == "url")
        self.proxy_file_group.setVisible(task.proxy_mode == "file")
        if is_pool:
            self.proxy_pool_hint.setText(
                f"直接使用代理池已配置的 {len(self.state.proxies)} 个代理；导入/获取代理不会自动检测。"
            )
            self.proxy_status.setText("代理方式：代理池已配置代理（不使用协议输入框）")
        elif task.proxy_mode == "url":
            count = sum(1 for value in task.proxy_urls.values() if value.strip())
            self.proxy_status.setText(f"代理方式：请求 URL · 已填写 {count} 个协议来源")
        else:
            count = sum(1 for value in task.proxy_files.values() if value.strip())
            self.proxy_status.setText(f"代理方式：代理文件 · 已选择 {count} 个协议文件")

    def _on_proxy_url_changed(self, protocol: str, text: str) -> None:
        if self._detail_loading or self.current_task is None:
            return
        task = self.current_task
        task.proxy_urls[protocol] = text.strip()
        if task.proxy_mode == "url":
            self._refresh_proxy_controls(task)
            self.task_model.update_task(task)

    def _on_proxy_file_changed(self, protocol: str, text: str) -> None:
        if self._detail_loading or self.current_task is None:
            return
        task = self.current_task
        task.proxy_files[protocol] = text.strip()
        if task.proxy_mode == "file":
            self._refresh_proxy_controls(task)
            self.task_model.update_task(task)

    def _browse_proxy_file(self, protocol: str) -> None:
        if self.current_task is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, f"选择 {_PROTOCOL_LABELS.get(protocol, protocol)} 代理文件",
            str(DATA_DIR), "文本/JSON (*.txt *.json *.csv);;所有文件 (*)"
        )
        if not path:
            return
        self.current_task.proxy_mode = "file"
        self.proxy_mode_combo.setCurrentIndex(self.proxy_mode_combo.findData("file"))
        self.proxy_file_edits[protocol].setText(path)

    # ------------------------------------------------------------------ 启停

    def start_all(self) -> None:
        if not self.tasks:
            QMessageBox.information(self, "没有任务", "请先添加要运行的配置。")
            return
        errors = []
        for task in list(self.tasks):
            if task.running:
                continue
            if not self._ensure_task_combos(task, notify=False):
                errors.append(f"{task.config_name}: 未配置有效的 combo 数据源")
                task.status = "错误"
                task.error = "未配置有效的 combo 数据源"
                self.task_model.update_task(task)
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
        task = self.current_task
        if task is None:
            QMessageBox.information(self, "没有任务", "请先选择一个任务。")
            return
        if not self._ensure_task_combos(task):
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
        run_combos = self._prepare_run_combos(task, config)
        if not run_combos:
            task.status = "已完成"
            task.error = ""
            task.logs.append("断点续跑：该配置与 combo 文件的账号已全部完成")
            self.task_model.update_task(task)
            if self.current_task is task:
                self._refresh_checkpoint_view(task)
                self._update_task_buttons(task)
                self.detail_status.setText("全部账号已完成（可清除断点后重跑）")
            return
        proxies, proxy_sources, fetch_each = self._resolve_proxies(task)
        task.settings.use_proxy = True
        task.proxies = list(proxies)
        task.status = "运行中"
        task.error = ""
        task.stats = {"total": len(run_combos)}
        task.results.clear()
        task.run_id = uuid.uuid4().hex
        if task.checkpoint_skipped:
            task.logs.append(
                f"断点续跑：跳过 {task.checkpoint_skipped} 个已完成账号，本次运行 {len(run_combos)} 个"
            )
        task.logs.append(
            f"开始运行 {task.config_name} · 账号 {len(run_combos)} · "
            f"代理 {task.proxy_label()} · 并发 {task.settings.concurrency}"
        )
        self._update_task_count()
        self.task_model.update_task(task)
        if self.current_task is task:
            self.result_model.clear()
            self._refresh_checkpoint_view(task)
        runner = RunnerThread(
            config,
            list(run_combos),
            list(proxies),
            task.settings,
            self.state.storage,
            proxy_fetch_each=fetch_each,
            proxy_default_scheme="http",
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
        if mode == "pool":
            sources = self._configured_remote_sources()
            if not self.state.proxies and not sources:
                raise ValueError("代理池为空；请先在代理池页面获取/导入代理")
            proxies = list(self.state.proxies)
            if self.state.proxy_status:
                # 手动检测过的失败代理不再进入任务；未检测的仍可使用。
                proxies = [
                    proxy for proxy in proxies
                    if self.state.proxy_status.get(proxy.key, {}).get("ok") is not False
                ]
            if proxies:
                return proxies, sources, False
            if sources:
                return [], sources, False
            raise ValueError("代理池中只剩手动检测失败的代理；请重新检测或换代理源")
        if mode == "url":
            sources = [
                (value, protocol)
                for protocol, value in task.proxy_urls.items()
                if value.strip()
            ]
            if not sources:
                raise ValueError("请至少填写一个协议的代理 URL")
            return [], sources, False
        if mode == "file":
            proxies: list[Proxy] = []
            for protocol, path in task.proxy_files.items():
                path = path.strip()
                if not path:
                    continue
                result = load_proxies(path, default_scheme=protocol)
                proxies.extend(result.proxies)
            if not proxies:
                raise ValueError("请至少选择一个包含有效代理的文件")
            unique = {proxy.key: proxy for proxy in proxies}
            return list(unique.values()), [], False
        raise ValueError(f"未知代理方式: {mode}")

    def stop_current_task(self) -> None:
        task = self.current_task
        if task is not None and task.runner is not None and task.runner.isRunning():
            task.status = "停止中"
            task.runner.stop()
            self.task_model.update_task(task)
            self._update_task_buttons(task)
            self.detail_status.setText("正在停止，等待当前请求结束…")
            self._update_detail_badge(task)

    def stop_all(self, wait: bool = False) -> None:
        for task in self.tasks:
            if task.runner is not None and task.runner.isRunning():
                task.status = "停止中"
                task.runner.stop()
                self.task_model.update_task(task)
                if wait:
                    task.runner.wait(3000)
        if self.current_task is not None:
            self._update_task_buttons(self.current_task)
            self.detail_status.setText("正在停止，等待当前请求结束…")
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
        status = str(data.get("status") or "")
        if task.checkpoint_key and status in DONE_STATUSES:
            combo = Combo(str(data.get("username") or ""), str(data.get("password") or ""))
            digest = combo_hash(combo)
            if digest not in task.checkpoint_hashes:
                self.checkpoints.add(task.checkpoint_key, combo, status)
                task.checkpoint_hashes.add(digest)
                task.checkpoint_done = len(task.checkpoint_hashes)
                if self.current_task is task:
                    self.checkpoint_label.setText(f"已有 {task.checkpoint_done} 个完成账号")
                    self.clear_checkpoint_btn.setEnabled(not task.running)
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
            self._refresh_checkpoint_view(task)
            self._update_task_buttons(task)
            self.detail_status.setText(task.status)
        self._update_task_count()

    def _update_task_buttons(self, task: RunTask) -> None:
        running = task.running
        stopping = task.status == "停止中"
        self.task_start_btn.setEnabled(not running and not stopping)
        self.task_pause_btn.setEnabled(running and not stopping)
        self.task_stop_btn.setEnabled(running and not stopping)
        self.task_stop_btn.setText("停止中…" if stopping else "■ 停止")
        if not running:
            self.task_pause_btn.setText("⏸ 暂停")

    def _update_stats_view(self, task: RunTask) -> None:
        stats = task.stats or {}
        total = int(stats.get("total") or task.combo_count)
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
        proxy_stats = stats.get("proxy_stats") or {}
        if proxy_stats:
            state = (
                f"本任务代理池：可用 {proxy_stats.get('alive', 0)} · "
                f"冷却 {proxy_stats.get('cooling', 0)} · "
                f"已淘汰 {proxy_stats.get('dead', 0)} · "
                f"使用中 {proxy_stats.get('in_use', 0)} / 总 {proxy_stats.get('total', 0)}"
            )
            fetched_at = int(proxy_stats.get("last_fetch_at") or 0)
            if fetched_at:
                state += (
                    f" · 最近刷新 {time.strftime('%H:%M:%S', time.localtime(fetched_at))}"
                    f" +{proxy_stats.get('last_fetch_added', 0)}"
                )
            if proxy_stats.get("last_fetch_error"):
                state += f" · 源错误：{str(proxy_stats['last_fetch_error'])[:60]}"
            self.proxy_state_label.setText(state)
        elif task.settings.use_proxy:
            self.proxy_state_label.setText("本任务代理池：等待获取代理…")
        else:
            self.proxy_state_label.setText("本任务代理池：—")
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
