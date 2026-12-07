"""主窗口：侧边导航 + 页面栈。"""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QEasingCurve, QPropertyAnimation, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, APP_NAME_CN, __version__
from ..settings import AppSettings
from .pages.combo_page import ComboPage
from .pages.config_page import ConfigPage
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
        ("◈", "检测配置", "管理与预览 YAML/JSON 配置"),
        ("✎", "配置编辑", "可视化编辑请求、断言、解析和分类"),
        ("⇄", "代理池", "导入、检测与轮换代理"),
        ("☰", "账号 Combo", "导入 user:pass 账号文件"),
        ("▤", "结果库", "查询、导出与查看命中"),
        ("⚙", "设置", "存储路径与默认参数"),
    ]
    SIDEBAR_EXPANDED = 224
    SIDEBAR_COLLAPSED = 64

    def __init__(self, settings: AppSettings | None = None):
        super().__init__()
        self.settings = settings or AppSettings.load()
        self.state = AppState(self.settings)
        self.setWindowTitle(f"{APP_NAME} · {APP_NAME_CN}")
        self.resize(1380, 900)
        self.setMinimumSize(1180, 760)
        self.setWindowIcon(_make_icon())
        self._sidebar_collapsed = False
        self._sidebar_animation: QPropertyAnimation | None = None
        self._build_ui()
        self._set_sidebar_collapsed(self.settings.sidebar_collapsed, animate=False)
        self._restore_geometry()
        self._sync_footer()

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(self.SIDEBAR_EXPANDED)
        self.sidebar.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.side_layout = QVBoxLayout(self.sidebar)
        self.side_layout.setContentsMargins(16, 20, 16, 16)
        self.side_layout.setSpacing(4)

        self.brand_row = QHBoxLayout()
        self.brand_row.setSpacing(10)
        self.logo = QLabel()
        self.logo.setPixmap(_make_pixmap(38))
        self.logo.setToolTip("OpenBulletPy")
        self.brand_row.addWidget(self.logo)
        self.brand_text = QVBoxLayout()
        self.brand_text.setSpacing(0)
        self.brand_title = QLabel("OpenBulletPy")
        self.brand_title.setObjectName("BrandTitle")
        self.brand_sub = QLabel("接口测试 · 账号检测")
        self.brand_sub.setObjectName("BrandSub")
        self.brand_text.addWidget(self.brand_title)
        self.brand_text.addWidget(self.brand_sub)
        self.brand_row.addLayout(self.brand_text)
        self.brand_row.addStretch(1)
        self.side_layout.addLayout(self.brand_row)
        self.side_layout.addSpacing(18)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: list[QPushButton] = []
        self.nav_meta: list[tuple[str, str]] = []
        for index, (icon, label, tip) in enumerate(self.NAV_ITEMS):
            button = QPushButton(f"{icon}  {label}")
            button.setObjectName("NavButton")
            button.setCheckable(True)
            button.setToolTip(f"{label} · {tip}")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False, i=index: self.switch_page(i))
            self.nav_group.addButton(button, index)
            self.nav_buttons.append(button)
            self.nav_meta.append((icon, label))
            self.side_layout.addWidget(button)
        self.side_layout.addStretch(1)

        self.toggle_button = QPushButton("«  收起菜单")
        self.toggle_button.setObjectName("SidebarToggle")
        self.toggle_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_button.setToolTip("收起菜单")
        self.toggle_button.clicked.connect(self.toggle_sidebar)
        self.side_layout.addWidget(self.toggle_button)

        self.footer = QLabel(f"v{__version__}  ·  SQLite")
        self.footer.setObjectName("Tiny")
        self.footer.setWordWrap(True)
        self.side_layout.addWidget(self.footer)
        layout.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        self.run_page = RunPage(self.state)
        self.config_page = ConfigPage(self.state)
        self.studio_page = ConfigStudioPage(self.state)
        self.proxy_page = ProxyPage(self.state)
        self.combo_page = ComboPage(self.state)
        self.results_page = ResultsPage(self.state)
        self.settings_page = SettingsPage(self.state)
        for page in (self.run_page, self.config_page, self.studio_page, self.proxy_page,
                     self.combo_page, self.results_page, self.settings_page):
            self.stack.addWidget(page)
        layout.addWidget(self.stack, 1)

        self.config_page.use_config.connect(self._use_config)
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
        elif page is self.config_page:
            self.config_page.refresh()

    # ------------------------------------------------------------ 侧边栏收起/展开

    def toggle_sidebar(self) -> None:
        self._set_sidebar_collapsed(not self._sidebar_collapsed, animate=True)
        try:
            self.settings.save()
        except OSError:
            pass

    def _set_sidebar_collapsed(self, collapsed: bool, *, animate: bool = True) -> None:
        collapsed = bool(collapsed)
        if self._sidebar_animation is not None:
            self._sidebar_animation.stop()
            self._sidebar_animation.deleteLater()
            self._sidebar_animation = None
        self._sidebar_collapsed = collapsed
        self.settings.sidebar_collapsed = collapsed
        self._apply_sidebar_state(collapsed)
        target = self.SIDEBAR_COLLAPSED if collapsed else self.SIDEBAR_EXPANDED
        if not animate:
            self.sidebar.setFixedWidth(target)
            return
        current = self.sidebar.width()
        if current <= 0:
            current = target
        if current == target:
            self.sidebar.setFixedWidth(target)
            return
        self.sidebar.setMinimumWidth(self.SIDEBAR_COLLAPSED)
        self.sidebar.setMaximumWidth(current)
        animation = QPropertyAnimation(self.sidebar, b"maximumWidth", self)
        animation.setDuration(180)
        animation.setStartValue(current)
        animation.setEndValue(target)
        animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        animation.finished.connect(lambda: self._finish_sidebar_animation(target))
        self._sidebar_animation = animation
        animation.start()

    def _finish_sidebar_animation(self, target: int) -> None:
        self.sidebar.setFixedWidth(target)
        if self._sidebar_animation is not None:
            self._sidebar_animation.deleteLater()
            self._sidebar_animation = None

    def _apply_sidebar_state(self, collapsed: bool) -> None:
        margin = 8 if collapsed else 16
        self.side_layout.setContentsMargins(margin, 20, margin, 16)
        self.brand_title.setVisible(not collapsed)
        self.brand_sub.setVisible(not collapsed)
        self.footer.setVisible(not collapsed)
        for button, (icon, label) in zip(self.nav_buttons, self.nav_meta):
            button.setText(icon if collapsed else f"{icon}  {label}")
            button.setProperty("collapsed", collapsed)
            _repolish(button)
        self.toggle_button.setText("»" if collapsed else "«  收起菜单")
        self.toggle_button.setToolTip("展开菜单" if collapsed else "收起菜单")
        self.toggle_button.setProperty("collapsed", collapsed)
        _repolish(self.toggle_button)
        self.logo.setToolTip("展开菜单" if collapsed else "OpenBulletPy")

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
            self.footer.setText(f"v{__version__}  ·  SQLite {size / 1024:.0f} KB\n{self.state.storage.db_path.name}")
            self.footer.setToolTip(str(self.state.storage.db_path))
        except Exception:  # noqa: BLE001
            self.footer.setText(f"v{__version__}  ·  SQLite")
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
        if self._sidebar_animation is not None:
            self._sidebar_animation.stop()
            self._sidebar_animation = None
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


def _repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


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
