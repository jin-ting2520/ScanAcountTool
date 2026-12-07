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
            assert window.stack.count() == 7
            for index in range(window.stack.count()):
                window.switch_page(index)
                app.processEvents()
                assert window.stack.currentIndex() == index
            window.switch_page(2)
            app.processEvents()
            assert window.studio_page.doc is not None
            assert window.studio_page.request_editor.id_edit.text()
            assert window.sidebar.width() == window.SIDEBAR_EXPANDED
            window._set_sidebar_collapsed(True, animate=False)
            app.processEvents()
            assert window.sidebar.width() == window.SIDEBAR_COLLAPSED
            assert window.nav_buttons[0].text() == "▶"
            assert window.brand_title.isHidden()
            window._set_sidebar_collapsed(False, animate=False)
            app.processEvents()
            assert window.sidebar.width() == window.SIDEBAR_EXPANDED
            assert "运行控制台" in window.nav_buttons[0].text()
            assert not window.brand_title.isHidden()
        finally:
            window.close()
            app.processEvents()
