"""Qt 应用启动。"""

from __future__ import annotations

import ctypes
import sys
import traceback

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QMessageBox

from .. import APP_NAME
from ..core.compat import install_asyncio_policy
from ..settings import AppSettings
from .branding import apply_windows_window_icon, make_icon
from .main_window import MainWindow
from .theme import STYLE


def _set_windows_app_id() -> None:
    """让 Windows 任务栏按 ScanAccountTool 而不是 python/pyinstaller 归组和取图标。"""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "ScanAccountTool.Desktop.1"
        )
    except Exception:  # noqa: BLE001
        pass


def _dark_palette() -> QPalette:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#0e1116"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#e7eaf0"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#10141b"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#141922"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#e7eaf0"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#212834"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#dfe5ef"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#35558f"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#1c222c"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#dfe5ef"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#5f6879"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#596274"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor("#596274"))
    return palette


def run_gui(smoke_test: bool = False) -> int:
    install_asyncio_policy()
    _set_windows_app_id()
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName("ScanAccountTool")
    app.setDesktopFileName("ScanAccountTool")
    app.setPalette(_dark_palette())
    app_icon = make_icon()
    app.setWindowIcon(app_icon)
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(STYLE)

    def excepthook(exc_type, exc_value, exc_tb):
        message = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        print(message, file=sys.stderr)
        try:
            QMessageBox.critical(None, "未处理异常", message[:4000])
        except Exception:  # noqa: BLE001
            pass

    sys.excepthook = excepthook
    window = MainWindow(AppSettings.load())
    window.setWindowIcon(app_icon)
    window.show()
    app.processEvents()
    apply_windows_window_icon(window)
    if smoke_test:
        # 打包后无控制台；用一次事件循环处理 + 关闭窗口验证依赖，避免后台进程滞留。
        app.processEvents()
        window.close()
        app.processEvents()
        return 0
    return app.exec()


def main() -> int:
    return run_gui("--smoke-test" in sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
