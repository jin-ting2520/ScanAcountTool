"""Qt 应用启动。"""

from __future__ import annotations

import sys
import traceback

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QMessageBox

from .. import APP_NAME
from ..core.compat import install_asyncio_policy
from ..settings import AppSettings
from .main_window import MainWindow
from .theme import STYLE


def run_gui(smoke_test: bool = False) -> int:
    install_asyncio_policy()
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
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
    window.show()
    if smoke_test:
        # 打包后无控制台，用离屏冒烟测试验证 Qt/依赖可加载并自动退出。
        QTimer.singleShot(1200, app.quit)
    return app.exec()


def main() -> int:
    return run_gui("--smoke-test" in sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
