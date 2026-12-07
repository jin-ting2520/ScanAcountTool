"""主窗口：顶部导航 + 页面栈。"""

from __future__ import annotations

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, APP_NAME_CN, __version__
from ..settings import AppSettings
from .pages.combo_page import ComboPage
from .pages.config_studio_page import ConfigStudioPage
from .pages.proxy_page import ProxyPage
from .pages.results_page import ResultsPage
from .pages.run_page import RunPage
from .pages.settings_page import SettingsPage
from .state import AppState
from .theme import COLORS


class MainWindow(QMainWindow):
    NAV_ITEMS = [
        ("▶", "运行控制台", "运行检测、查看实时结果"),
        ("☷", "配置列表", "配置管理、可视化编辑、源码与常用方法"),
        ("⇄", "代理池", "导入、检测与轮换代理"),
        ("☰", "账号 Combo", "导入 user:pass 账号文件"),
        ("▤", "结果库", "查询、导出与查看命中"),
        ("⚙", "设置", "存储路径与默认参数"),
    ]

    def __init__(self, settings: AppSettings | None = None):
        super().__init__()
        self.settings = settings or AppSettings.load()
        self.state = AppState(self.settings)
        self.setWindowTitle(f"{APP_NAME} · {APP_NAME_CN}")
        self.resize(1420, 900)
        self.setMinimumSize(1180, 760)
        self.setWindowIcon(_make_icon())
        self._build_ui()
        self._restore_geometry()
        self._sync_footer()

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 顶部导航栏
        self.topbar = QFrame()
        self.topbar.setObjectName("TopBar")
        self.topbar.setFixedHeight(70)
        top_layout = QHBoxLayout(self.topbar)
        top_layout.setContentsMargins(20, 10, 20, 10)
        top_layout.setSpacing(12)

        logo = QLabel()
        logo.setPixmap(_make_pixmap(34))
        logo.setToolTip(APP_NAME)
        top_layout.addWidget(logo)
        brand = QVBoxLayout()
        brand.setSpacing(0)
        title = QLabel("OpenBulletPy")
        title.setObjectName("TopBrandTitle")
        sub = QLabel("接口测试 · 账号检测")
        sub.setObjectName("TopBrandSub")
        brand.addWidget(title)
        brand.addWidget(sub)
        top_layout.addLayout(brand)
        top_layout.addSpacing(14)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: list[QPushButton] = []
        for index, (icon, label, tip) in enumerate(self.NAV_ITEMS):
            button = QPushButton(f"{icon}  {label}")
            button.setObjectName("TopNavButton")
            button.setCheckable(True)
            button.setToolTip(f"{label} · {tip}")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False, i=index: self.switch_page(i))
            self.nav_group.addButton(button, index)
            self.nav_buttons.append(button)
            top_layout.addWidget(button)
        top_layout.addStretch(1)
        self.top_status = QLabel(f"v{__version__}")
        self.top_status.setObjectName("Tiny")
        self.top_status.setToolTip("结果库状态")
        top_layout.addWidget(self.top_status)
        outer.addWidget(self.topbar)

        self.stack = QStackedWidget()
        self.run_page = RunPage(self.state)
        self.studio_page = ConfigStudioPage(self.state)
        self.proxy_page = ProxyPage(self.state)
        self.combo_page = ComboPage(self.state)
        self.results_page = ResultsPage(self.state)
        self.settings_page = SettingsPage(self.state)
        for page in (self.run_page, self.studio_page, self.proxy_page,
                     self.combo_page, self.results_page, self.settings_page):
            self.stack.addWidget(page)
        outer.addWidget(self.stack, 1)

        self.studio_page.use_config.connect(self._use_config)
        self.run_page.run_completed.connect(self._on_run_completed)
        self.settings_page.settings_saved.connect(self._on_settings_saved)
        self.settings_page.results_cleared.connect(self._on_results_cleared)
        self.state.configs_changed.connect(self._sync_footer)
        self.state.proxies_changed.connect(self._sync_footer)
        self.state.combos_changed.connect(self._sync_footer)

        self.statusBar().showMessage(f"配置 {len(self.state.configs)} 个 · 就绪")
        self.switch_page(0)
        self._sync_footer()

    def switch_page(self, index: int) -> None:
        current = self.stack.currentWidget()
        if current is self.studio_page and self.stack.currentIndex() != index:
            if not self.studio_page.maybe_leave():
                for i, button in enumerate(self.nav_buttons):
                    button.setChecked(i == self.stack.currentIndex())
                return
        self.stack.setCurrentIndex(index)
        for i, button in enumerate(self.nav_buttons):
            button.setChecked(i == index)
        page = self.stack.currentWidget()
        if page is self.results_page:
            self.results_page.refresh()
        elif page is self.settings_page:
            self.settings_page.load_from_state()
        elif page is self.combo_page:
            self.combo_page.refresh()
        elif page is self.proxy_page:
            self.proxy_page._update_status_label()

    def _use_config(self, path: str) -> None:
        self.run_page.select_config(path)
        self.switch_page(0)
        self.run_page.log_view.log(f"已选择配置：{path}", "accent")

    def _on_run_completed(self) -> None:
        self.results_page.refresh()
        self.settings_page._refresh_db_stats()
        self._sync_footer()

    def _on_settings_saved(self) -> None:
        self.results_page.refresh()
        self._sync_footer()

    def _on_results_cleared(self) -> None:
        self.results_page.refresh()

    def _sync_footer(self) -> None:
        try:
            size = self.state.storage.db_size()
            self.top_status.setText(f"v{__version__}  ·  SQLite {size / 1024:.0f} KB")
            self.top_status.setToolTip(str(self.state.storage.db_path))
        except Exception:  # noqa: BLE001
            self.top_status.setText(f"v{__version__}")
        self.statusBar().showMessage(
            f"配置 {len(self.state.configs)} 个 · 代理 {len(self.state.proxies)} 个 · "
            f"账号 {len(self.state.combos)} 个 · 结果库 {self.state.storage.db_path}"
        )

    def _restore_geometry(self) -> None:
        if not self.settings.geometry:
            return
        try:
            self.restoreGeometry(QByteArray.fromBase64(self.settings.geometry.encode("ascii")))
        except Exception:  # noqa: BLE001
            pass

    def closeEvent(self, event) -> None:  # noqa: N802
        if not self.studio_page.maybe_leave():
            event.ignore()
            return
        runner = self.run_page.runner
        if runner is not None and runner.isRunning():
            answer = QMessageBox.question(
                self, "检测仍在运行", "当前检测尚未结束，确定停止并退出吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            runner.stop()
            runner.wait(3500)
            if runner.isRunning():
                runner.terminate()
                runner.wait(1000)
        proxy_check = self.proxy_page.check_thread
        if proxy_check is not None and proxy_check.isRunning():
            proxy_check.cancel()
            proxy_check.wait(2500)
        try:
            self.settings.geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
            self.settings.save()
        except Exception:  # noqa: BLE001
            pass
        self.state.close()
        event.accept()


def _make_pixmap(size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(COLORS["accent"]))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(0, 0, size, size, size * 0.24, size * 0.24)
    painter.setPen(QColor("#ffffff"))
    font = QFont("Segoe UI", int(size * 0.42))
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "OB")
    painter.end()
    return pixmap


def _make_icon() -> QIcon:
    return QIcon(_make_pixmap(64))
