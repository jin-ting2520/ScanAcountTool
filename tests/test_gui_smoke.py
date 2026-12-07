from __future__ import annotations

import os
import tempfile

import pytest

pytest.importorskip("PySide6")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from obpy.settings import AppSettings  # noqa: E402
from obpy.ui.main_window import MainWindow  # noqa: E402


def test_main_window_builds():
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as tmp:
        settings = AppSettings.load()
        settings.db_path = os.path.join(tmp, "gui.db")
        window = MainWindow(settings)
        try:
            assert window.stack.count() == 6
            assert len(window.nav_buttons) == 6
            assert "配置列表" in window.nav_buttons[1].text()
            for index in range(window.stack.count()):
                window.switch_page(index)
                app.processEvents()
                assert window.stack.currentIndex() == index
            window.switch_page(1)
            app.processEvents()
            assert window.studio_page.doc is not None
            assert window.studio_page.request_editor.id_edit.text()
            assert not window.windowIcon().isNull()
            root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            window.run_page.select_config(os.path.join(root, "configs", "example_json_api.yaml"))
            window.run_page.select_config(os.path.join(root, "configs", "whitewhale_vpn.yaml"))
            app.processEvents()
            assert window.run_page.task_model.rowCount() == 2
            assert window.run_page.view_stack.currentWidget() is window.run_page.list_page
            window.run_page._open_task_detail(window.run_page.task_model.index(0, 0))
            app.processEvents()
            assert window.run_page.view_stack.currentWidget() is window.run_page.detail_page
        finally:
            window.close()
            app.processEvents()
