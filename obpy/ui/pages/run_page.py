"""运行控制台页面。"""

from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ...core.combos import load_combos
from ...core.config import ConfigError, load_config
from ...core.engine import EngineSettings
from ...core.models import Proxy
from ...core.proxies import parse_proxy_lines
from ...paths import CONFIG_DIR, DATA_DIR
from ...settings import AppSettings
from ..models import ResultTableModel
from ..runner_thread import FetchTextThread, RunnerThread
from ..state import AppState
from ..theme import COLORS
from ..widgets import Badge, Card, LogView, StatCard
from ...core.util import safe_filename


class RunPage(QWidget):
    run_completed = Signal()

    def __init__(self, state: AppState, parent=None):
        super().__init__(parent)
        self.state = state
        self.settings: AppSettings = state.settings
        self.runner: RunnerThread | None = None
        self._fetch_thread: FetchTextThread | None = None
        self._build_ui()
        self.state.configs_changed.connect(self.refresh_configs)
        self.state.combos_changed.connect(self._on_combos_changed)
        self.state.proxies_changed.connect(self._on_proxies_changed)
        self.refresh_configs()
        self._restore_settings()

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(12)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("运行控制台")
        title.setObjectName("PageTitle")
        subtitle = QLabel("导入配置与 combo，设置并发和代理，一键开始接口检测")
        subtitle.setObjectName("PageSub")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        self.run_badge = Badge("待机", "muted")
        header.addWidget(self.run_badge)
        root.addLayout(header)

        # 配置
        config_card = Card("检测配置", "支持 YAML / JSON")
        row = QHBoxLayout()
        row.setSpacing(8)
        self.config_combo = QComboBox()
        self.config_combo.setMinimumWidth(320)
        self.config_combo.currentIndexChanged.connect(self._config_changed)
        row.addWidget(self.config_combo, 1)
        refresh_btn = QPushButton("刷新")
        refresh_btn.setObjectName("GhostButton")
        refresh_btn.clicked.connect(self.state.refresh_configs)
        row.addWidget(refresh_btn)
        import_btn = QPushButton("导入配置")
        import_btn.setObjectName("GhostButton")
        import_btn.clicked.connect(self._import_config)
        row.addWidget(import_btn)
        config_card.add_layout(row)
        self.config_info = QLabel("—")
        self.config_info.setObjectName("Tiny")
        self.config_info.setWordWrap(True)
        config_card.add(self.config_info)
        root.addWidget(config_card)

        # 数据源 + 参数
        middle = QHBoxLayout()
        middle.setSpacing(12)

        source_card = Card("数据源")
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        grid.addWidget(self._label("账号文件"), 0, 0)
        self.combo_line = QLineEdit()
        self.combo_line.setPlaceholderText("选择 user:pass 文件，或从「账号」页导入")
        self.combo_line.editingFinished.connect(self._combo_path_edited)
        grid.addWidget(self.combo_line, 0, 1)
        combo_browse = QPushButton("浏览")
        combo_browse.setObjectName("GhostButton")
        combo_browse.clicked.connect(self._browse_combos)
        grid.addWidget(combo_browse, 0, 2)
        self.combo_count = QLabel("未加载账号")
        self.combo_count.setObjectName("Tiny")
        grid.addWidget(self.combo_count, 1, 1, 1, 2)

        grid.addWidget(self._label("代理列表"), 2, 0)
        self.proxy_line = QLineEdit()
        self.proxy_line.setPlaceholderText("http / socks4 / socks5 代理文件；留空则使用代理页导入结果")
        self.proxy_line.editingFinished.connect(self._proxy_path_edited)
        grid.addWidget(self.proxy_line, 2, 1)
        proxy_browse = QPushButton("浏览")
        proxy_browse.setObjectName("GhostButton")
        proxy_browse.clicked.connect(self._browse_proxies)
        grid.addWidget(proxy_browse, 2, 2)
        proxy_url_btn = QPushButton("URL 导入")
        proxy_url_btn.setObjectName("GhostButton")
        proxy_url_btn.clicked.connect(self._import_proxy_url)
        grid.addWidget(proxy_url_btn, 2, 3)
        self.proxy_count = QLabel("未加载代理")
        self.proxy_count.setObjectName("Tiny")
        grid.addWidget(self.proxy_count, 3, 1, 1, 3)

        self.proxy_toggle = QCheckBox("启用代理（关闭时直连，存在 IP 暴露风险）")
        self.proxy_toggle.toggled.connect(self._proxy_toggled)
        grid.addWidget(self.proxy_toggle, 4, 1, 1, 3)
        source_card.add_layout(grid)
        middle.addWidget(source_card, 3)

        options_card = Card("运行参数")
        ogrid = QGridLayout()
        ogrid.setHorizontalSpacing(8)
        ogrid.setVerticalSpacing(7)
        self.concurrency_spin = QSpinBox()
        self.concurrency_spin.setRange(1, 2000)
        self.concurrency_spin.setValue(20)
        self.concurrency_spin.setToolTip("同时执行的账号数量；受目标站点承受能力限制")
        ogrid.addWidget(self._label("并发数"), 0, 0)
        ogrid.addWidget(self.concurrency_spin, 0, 1)
        self.strategy_combo = QComboBox()
        self.strategy_combo.addItem("轮询", "round_robin")
        self.strategy_combo.addItem("随机", "random")
        self.strategy_combo.addItem("粘性（按账号）", "sticky")
        self.strategy_combo.addItem("最少使用", "least_used")
        self.strategy_combo.addItem("最少失败", "least_fail")
        ogrid.addWidget(self._label("代理轮换"), 0, 2)
        ogrid.addWidget(self.strategy_combo, 0, 3)
        self.retries_spin = QSpinBox()
        self.retries_spin.setRange(0, 10)
        self.retries_spin.setValue(1)
        ogrid.addWidget(self._label("失败重试"), 1, 0)
        ogrid.addWidget(self.retries_spin, 1, 1)
        self.rate_spin = QDoubleSpinBox()
        self.rate_spin.setRange(0, 5000)
        self.rate_spin.setDecimals(1)
        self.rate_spin.setSpecialValueText("不限")
        self.rate_spin.setValue(0)
        self.rate_spin.setToolTip("全局每秒请求数上限；0 表示不限制")
        ogrid.addWidget(self._label("限速/秒"), 1, 2)
        ogrid.addWidget(self.rate_spin, 1, 3)
        self.delay_min_spin = QDoubleSpinBox()
        self.delay_min_spin.setRange(0, 120)
        self.delay_min_spin.setDecimals(2)
        self.delay_min_spin.setValue(0)
        ogrid.addWidget(self._label("延迟最小"), 2, 0)
        ogrid.addWidget(self.delay_min_spin, 2, 1)
        self.delay_max_spin = QDoubleSpinBox()
        self.delay_max_spin.setRange(0, 120)
        self.delay_max_spin.setDecimals(2)
        self.delay_max_spin.setValue(0)
        ogrid.addWidget(self._label("延迟最大"), 2, 2)
        ogrid.addWidget(self.delay_max_spin, 2, 3)
        self.save_invalid_check = QCheckBox("保存无效/错误结果")
        ogrid.addWidget(self.save_invalid_check, 3, 0, 1, 2)
        self.stop_on_hit_check = QCheckBox("命中付费即停止")
        ogrid.addWidget(self.stop_on_hit_check, 3, 2, 1, 2)
        options_card.add_layout(ogrid)
        middle.addWidget(options_card, 2)
        root.addLayout(middle)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.start_btn = QPushButton("▶  开始检测")
        self.start_btn.setObjectName("PrimaryButton")
        self.start_btn.clicked.connect(self.start_run)
        self.pause_btn = QPushButton("⏸  暂停")
        self.pause_btn.setObjectName("GhostButton")
        self.pause_btn.setEnabled(False)
        self.pause_btn.clicked.connect(self._toggle_pause)
        self.stop_btn = QPushButton("■  停止")
        self.stop_btn.setObjectName("DangerButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_run)
        self.status_label = QLabel("等待开始")
        self.status_label.setObjectName("Muted")
        actions.addWidget(self.start_btn)
        actions.addWidget(self.pause_btn)
        actions.addWidget(self.stop_btn)
        actions.addSpacing(8)
        actions.addWidget(self.status_label, 1)
        root.addLayout(actions)

        stats = QHBoxLayout()
        stats.setSpacing(10)
        self.stat_done = StatCard("已检测", COLORS["accent"])
        self.stat_paid = StatCard("有效付费", COLORS["green"])
        self.stat_free = StatCard("免费无效", COLORS["amber"])
        self.stat_fail = StatCard("失败", COLORS["red"])
        self.stat_speed = StatCard("速度", COLORS["cyan"])
        for card in (self.stat_done, self.stat_paid, self.stat_free, self.stat_fail, self.stat_speed):
            stats.addWidget(card, 1)
        root.addLayout(stats)

        progress_row = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress_label = QLabel("0 / 0")
        self.progress_label.setObjectName("Tiny")
        progress_row.addWidget(self.progress, 1)
        progress_row.addWidget(self.progress_label)
        root.addLayout(progress_row)

        splitter = QSplitter(Qt.Orientation.Vertical)
        results_card = Card("实时结果", "最近 2000 条")
        self.result_model = ResultTableModel(self)
        self.result_table = QTableView()
        self.result_table.setModel(self.result_model)
        self.result_table.setAlternatingRowColors(True)
        self.result_table.verticalHeader().setVisible(False)
        self.result_table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.result_table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        header_view = self.result_table.horizontalHeader()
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
        results_card.add(self.result_table, 1)
        splitter.addWidget(results_card)

        log_card = Card("运行日志")
        self.log_view = LogView()
        self.log_view.setMinimumHeight(110)
        log_card.add(self.log_view, 1)
        splitter.addWidget(log_card)
        splitter.setSizes([420, 170])
        root.addWidget(splitter, 1)

    @staticmethod
    def _label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("Muted")
        label.setMinimumWidth(64)
        return label

    # ------------------------------------------------------------ 设置恢复

    def _restore_settings(self) -> None:
        s = self.settings
        self.concurrency_spin.setValue(max(1, min(2000, s.concurrency)))
        self.retries_spin.setValue(max(0, min(10, s.retries)))
        self.rate_spin.setValue(max(0.0, s.rate_limit))
        self.delay_min_spin.setValue(max(0.0, s.delay_min))
        self.delay_max_spin.setValue(max(0.0, s.delay_max))
        self.save_invalid_check.setChecked(s.save_invalid)
        self.stop_on_hit_check.setChecked(s.stop_on_hit)
        index = self.strategy_combo.findData(s.proxy_strategy)
        if index >= 0:
            self.strategy_combo.setCurrentIndex(index)
        self.proxy_toggle.setChecked(s.use_proxy)
        if s.last_combo and Path(s.last_combo).exists():
            self.combo_line.setText(s.last_combo)
        if s.last_proxy and Path(s.last_proxy).exists():
            self.proxy_line.setText(s.last_proxy)
        self._update_counts()

    def _save_settings(self) -> None:
        s = self.settings
        s.concurrency = self.concurrency_spin.value()
        s.retries = self.retries_spin.value()
        s.rate_limit = self.rate_spin.value()
        s.delay_min = self.delay_min_spin.value()
        s.delay_max = self.delay_max_spin.value()
        s.save_invalid = self.save_invalid_check.isChecked()
        s.stop_on_hit = self.stop_on_hit_check.isChecked()
        s.use_proxy = self.proxy_toggle.isChecked()
        s.proxy_strategy = self.strategy_combo.currentData()
        path = self.selected_config_path()
        if path:
            s.last_config = str(path)
        s.last_combo = self.combo_line.text().strip()
        s.last_proxy = self.proxy_line.text().strip()
        s.save()

    # ------------------------------------------------------------ 配置列表

    def refresh_configs(self) -> None:
        current = self.settings.last_config
        self.config_combo.blockSignals(True)
        self.config_combo.clear()
        for item in self.state.configs:
            suffix = "" if item.get("ok") else "（配置错误）"
            self.config_combo.addItem(f"{item['name']}{suffix}", str(item["path"]))
            index = self.config_combo.count() - 1
            if item.get("error"):
                self.config_combo.setItemData(index, item["error"], Qt.ItemDataRole.ToolTipRole)
        self.config_combo.blockSignals(False)
        if current:
            index = self.config_combo.findData(current)
            if index >= 0:
                self.config_combo.setCurrentIndex(index)
        if self.config_combo.count() == 0:
            self.config_info.setText("尚未发现配置，请点击「导入配置」添加 YAML/JSON 配置。")
        else:
            self._config_changed(self.config_combo.currentIndex())

    def _config_changed(self, index: int) -> None:
        path = self.selected_config_path()
        if not path:
            self.config_info.setText("—")
            return
        item = self.state.config_by_path(path)
        if item is None:
            self.config_info.setText(str(path))
            return
        if not item.get("ok"):
            self.config_info.setText(f"⚠ {item.get('error', '配置无法解析')}")
            return
        text = f"{item.get('description', '')}".strip()
        if len(text) > 240:
            text = text[:240] + "…"
        self.config_info.setText(
            f"请求 {item.get('requests', 0)} 个 · 标签 {', '.join(item.get('tags') or []) or '—'}"
            + (f"\n{text}" if text else "")
        )
        self.settings.last_config = str(path)

    def selected_config_path(self) -> str:
        data = self.config_combo.currentData()
        return str(data) if data else ""

    def select_config(self, path: str) -> None:
        index = self.config_combo.findData(str(path))
        if index >= 0:
            self.config_combo.setCurrentIndex(index)
            self.settings.last_config = str(path)
            self.settings.save()

    def _import_config(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入检测配置", str(CONFIG_DIR),
                                              "配置 (*.yaml *.yml *.json);;所有文件 (*)")
        if not path:
            return
        try:
            config = load_config(path)
        except ConfigError as exc:
            QMessageBox.critical(self, "配置无效", str(exc))
            return
        target = CONFIG_DIR / f"{safe_filename(config.name, Path(path).stem)}.yaml"
        if Path(path).resolve() != target.resolve():
            try:
                shutil.copyfile(path, target)
            except OSError as exc:
                QMessageBox.critical(self, "导入失败", str(exc))
                return
        self.state.refresh_configs()
        index = self.config_combo.findData(str(target))
        if index >= 0:
            self.config_combo.setCurrentIndex(index)
        self.settings.last_config = str(target)
        self.settings.save()

    # ------------------------------------------------------------ 账号/代理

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
            f"已加载 {result.count} 个账号  ·  重复 {result.duplicates}  ·  非法行 {result.invalid}"
        )

    def _browse_proxies(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择代理文件", str(DATA_DIR),
                                              "文本 (*.txt *.json *.csv);;所有文件 (*)")
        if path:
            self._load_proxies(path)

    def _proxy_path_edited(self) -> None:
        path = self.proxy_line.text().strip()
        if path and Path(path).exists() and not self.state.proxies:
            self._load_proxies(path)

    def _load_proxies(self, path: str) -> None:
        from ...core.proxies import load_proxies

        try:
            result = load_proxies(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "读取代理失败", str(exc))
            return
        self.state.set_proxies(result.proxies, source=path)
        self.proxy_line.setText(path)
        self.settings.last_proxy = path
        self.proxy_count.setText(
            f"已加载 {len(result.proxies)} 个代理  ·  重复 {result.duplicates}  ·  无法解析 {len(result.errors)}"
        )

    def _import_proxy_url(self) -> None:
        url, ok = QInputDialog.getText(self, "从 URL 导入代理", "代理列表地址（每行一个，或 JSON 数组）：")
        if not ok or not url.strip():
            return
        self.proxy_count.setText("正在拉取代理源…")
        thread = FetchTextThread(url.strip(), self)
        thread.fetched.connect(self._proxy_url_fetched)
        thread.failed.connect(lambda message: self.proxy_count.setText(f"拉取失败：{message}"))
        thread.finished.connect(thread.deleteLater)
        self._fetch_thread = thread
        thread.start()

    def _proxy_url_fetched(self, text: str) -> None:
        result = parse_proxy_lines(text)
        self.state.set_proxies(result.proxies, source="url")
        self.proxy_count.setText(
            f"URL 导入 {len(result.proxies)} 个代理  ·  无法解析 {len(result.errors)}"
        )
        if result.errors:
            self.log_view.log(f"代理源有 {len(result.errors)} 行无法解析，已跳过", "warn")

    def _on_combos_changed(self) -> None:
        self._update_counts()

    def _on_proxies_changed(self) -> None:
        self._update_counts()

    def _update_counts(self) -> None:
        if self.state.combos:
            self.combo_count.setText(f"已加载 {len(self.state.combos)} 个账号"
                                     + (f"  ·  {Path(self.state.combo_source).name}" if self.state.combo_source else ""))
        else:
            self.combo_count.setText("未加载账号")
        if self.state.proxies:
            self.proxy_count.setText(f"已加载 {len(self.state.proxies)} 个代理"
                                     + (f"  ·  {Path(self.state.proxy_source).name}" if self.state.proxy_source else ""))
        else:
            self.proxy_count.setText("未加载代理")
        self._proxy_toggled(self.proxy_toggle.isChecked())

    def _proxy_toggled(self, checked: bool) -> None:
        self.strategy_combo.setEnabled(checked)
        if checked and not self.state.proxies:
            self.proxy_count.setStyleSheet(f"color: {COLORS['amber']};")
        else:
            self.proxy_count.setStyleSheet("")

    # ------------------------------------------------------------ 运行

    def start_run(self) -> None:
        if self.runner is not None and self.runner.isRunning():
            return
        config_path = self.selected_config_path()
        if not config_path:
            QMessageBox.warning(self, "缺少配置", "请先选择或导入一个检测配置。")
            return
        try:
            config = load_config(config_path)
        except ConfigError as exc:
            QMessageBox.critical(self, "配置无效", str(exc))
            return
        if not self.state.combos:
            path = self.combo_line.text().strip()
            if path:
                self._load_combos(path)
        if not self.state.combos:
            QMessageBox.warning(self, "缺少账号", "请先导入账号 combo 文件。")
            return
        use_proxy = self.proxy_toggle.isChecked()
        if use_proxy and not self.state.proxies:
            path = self.proxy_line.text().strip()
            if path:
                self._load_proxies(path)
        if use_proxy and not self.state.proxies:
            QMessageBox.warning(self, "缺少代理", "已启用代理但代理列表为空。请导入代理，或关闭代理开关。")
            return
        if self.state.settings.db_path is None:
            QMessageBox.warning(self, "结果库未配置", "请先在设置页选择 SQLite 结果库。")
            return
        settings = EngineSettings(
            concurrency=self.concurrency_spin.value(),
            use_proxy=use_proxy,
            proxy_strategy=self.strategy_combo.currentData(),
            retries=self.retries_spin.value(),
            retry_delay=max(0.0, float(config.defaults.get("retry_delay", 1.0))),
            rate_limit=self.rate_spin.value(),
            delay_min=self.delay_min_spin.value(),
            delay_max=self.delay_max_spin.value(),
            stop_on_hit=self.stop_on_hit_check.isChecked(),
            save_invalid=self.save_invalid_check.isChecked(),
        )
        self._save_settings()
        self.result_model.clear()
        self.log_view.clear()
        self._reset_stats(len(self.state.combos))
        self.log_view.log(f"配置：{config.name}  |  账号 {len(self.state.combos)}  |  "
                          f"代理 {'启用' if use_proxy else '关闭'}  |  并发 {settings.concurrency}", "accent")

        self.runner = RunnerThread(config, list(self.state.combos), list(self.state.proxies),
                                   settings, self.state.storage, self)
        self.runner.result_ready.connect(self._on_result)
        self.runner.stats_ready.connect(self._on_stats)
        self.runner.log_ready.connect(self._on_log)
        self.runner.run_finished.connect(self._on_finished)
        self.runner.run_failed.connect(self._on_failed)
        self.runner.finished.connect(self._on_thread_finished)
        self._set_running(True)
        self.status_label.setText("运行中…")
        self.run_badge.set_status("info", "运行中")
        self.runner.start()

    def stop_run(self) -> None:
        if self.runner is not None and self.runner.isRunning():
            self.status_label.setText("正在停止…")
            self.run_badge.set_status("free", "停止中")
            self.runner.stop()

    def _toggle_pause(self) -> None:
        if self.runner is None or not self.runner.isRunning():
            return
        if self.pause_btn.text().startswith("⏸"):
            self.runner.pause()
            self.pause_btn.setText("▶  继续")
            self.status_label.setText("已暂停")
            self.run_badge.set_status("free", "已暂停")
        else:
            self.runner.resume()
            self.pause_btn.setText("⏸  暂停")
            self.status_label.setText("运行中…")
            self.run_badge.set_status("info", "运行中")

    def _set_running(self, running: bool) -> None:
        self.start_btn.setEnabled(not running)
        self.pause_btn.setEnabled(running)
        self.stop_btn.setEnabled(running)
        for widget in (self.config_combo, self.concurrency_spin, self.strategy_combo,
                       self.retries_spin, self.rate_spin, self.delay_min_spin, self.delay_max_spin,
                       self.proxy_toggle, self.save_invalid_check, self.stop_on_hit_check):
            widget.setEnabled(not running)
        if not running:
            self.pause_btn.setText("⏸  暂停")

    def _reset_stats(self, total: int) -> None:
        self.progress.setValue(0)
        self.progress_label.setText(f"0 / {total}")
        for card in (self.stat_done, self.stat_paid, self.stat_free, self.stat_fail, self.stat_speed):
            card.set_value("0")
        self.stat_done.set_value("0", f"共 {total}")

    def _on_result(self, result: dict) -> None:
        self.result_model.add_result(result)

    def _on_stats(self, stats: dict) -> None:
        done = int(stats.get("done", 0))
        total = int(stats.get("total", 0))
        paid = int(stats.get("paid", 0))
        free = int(stats.get("free", 0))
        failed = int(stats.get("invalid", 0)) + int(stats.get("error", 0))
        self.stat_done.set_value(str(done), f"共 {total}")
        self.stat_paid.set_value(str(paid))
        self.stat_free.set_value(str(free))
        self.stat_fail.set_value(str(failed))
        self.stat_speed.set_value(f"{stats.get('cpm', 0):.0f}", "次/分钟")
        percent = int(stats.get("progress", 0))
        self.progress.setValue(max(0, min(100, percent)))
        self.progress_label.setText(f"{done} / {total}")
        self.status_label.setText(
            f"运行中 · 速度 {stats.get('cpm', 0):.0f}/min · 已用时 {stats.get('elapsed', 0):.1f}s"
            if self.runner and self.runner.isRunning() else self.status_label.text()
        )

    def _on_log(self, message: str) -> None:
        level = "info"
        if message.startswith("[付费]"):
            level = "ok"
        elif message.startswith("[免费]"):
            level = "warn"
        elif message.startswith("[错误]") or message.startswith("[无效]"):
            level = "muted"
        self.log_view.log(message, level)

    def _on_finished(self, summary: dict) -> None:
        self.status_label.setText(
            f"已结束 · 完成 {summary.get('done', 0)}/{summary.get('total', 0)} · "
            f"付费 {summary.get('paid', 0)} · 免费 {summary.get('free', 0)} · "
            f"耗时 {summary.get('elapsed', 0):.1f}s"
        )
        stopped = bool(summary.get("stopped"))
        self.run_badge.set_status("paid" if summary.get("paid") else "muted",
                                  "已停止" if stopped else ("已完成" if summary.get("done") else "已停止"))
        self._set_running(False)
        self.run_completed.emit()

    def _on_failed(self, message: str) -> None:
        self.log_view.log(message, "error")
        self.status_label.setText("运行失败")
        self.run_badge.set_status("error", "失败")
        self._set_running(False)
        QMessageBox.critical(self, "运行失败", message[:2000])

    def _on_thread_finished(self) -> None:
        thread = self.runner
        self.runner = None
        if thread is not None:
            thread.deleteLater()
