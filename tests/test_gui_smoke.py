from __future__ import annotations

import os
import shutil
import tempfile

import pytest

pytest.importorskip("PySide6")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from obpy.core.custom_methods import CustomMethodStore  # noqa: E402
from obpy.settings import AppSettings  # noqa: E402
from obpy.ui.custom_method_dialog import CustomMethodDialog  # noqa: E402
from obpy.ui.main_window import MainWindow  # noqa: E402


def test_main_window_builds():
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as tmp:
        settings = AppSettings.load()
        settings.db_path = os.path.join(tmp, "gui.db")
        window = MainWindow(settings)
        try:
            assert window.stack.count() == 7
            assert len(window.nav_buttons) == 7
            assert "配置列表" in window.nav_buttons[1].text()
            assert "常用方法" in window.nav_buttons[2].text()
            assert window.methods_page.palette.allow_insert is False
            assert window.methods_page.palette.category_combo.count() >= 5
            assert window.methods_page.palette.list_widget.count() > 40
            dialog = CustomMethodDialog(
                CustomMethodStore(os.path.join(tmp, "custom_methods.json")),
                parent=window,
            )
            assert dialog.name_edit.text().startswith("example_digest")
            assert "import hashlib" in dialog.code_edit.toPlainText()
            dialog.close()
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
            example = os.path.join(root, "configs", "example_json_api.yaml")
            example_copy = os.path.join(tmp, "example_copy.yaml")
            shutil.copyfile(example, example_copy)
            window.run_page.select_config(example)
            window.run_page.select_config(example_copy)
            app.processEvents()
            assert window.run_page.task_model.rowCount() == 2
            sample_combo = os.path.join(root, "combos", "sample.txt")
            first_task, second_task = window.run_page.tasks
            window.run_page._load_task_combos(first_task, sample_combo)
            window.run_page._load_task_combos(second_task, sample_combo)
            assert first_task.combo_count == second_task.combo_count == 6
            assert first_task.combo_path == second_task.combo_path == sample_combo
            assert window.run_page.view_stack.currentWidget() is window.run_page.list_page
            window.run_page._open_task_detail(window.run_page.task_model.index(0, 0))
            app.processEvents()
            assert window.run_page.view_stack.currentWidget() is window.run_page.detail_page
            task = window.run_page.tasks[0]
            window.run_page.proxy_mode_combo.setCurrentIndex(
                window.run_page.proxy_mode_combo.findData("url")
            )
            window.run_page.proxy_url_edits["http"].setText("http://http.invalid/list")
            window.run_page.proxy_url_edits["socks4"].setText("http://socks4.invalid/list")
            window.run_page.proxy_url_edits["socks5"].setText("http://socks5.invalid/list")
            window.run_page.proxy_mode_combo.setCurrentIndex(
                window.run_page.proxy_mode_combo.findData("file")
            )
            window.run_page.proxy_file_edits["http"].setText("C:/http.txt")
            window.run_page.proxy_file_edits["socks5"].setText("C:/socks5.txt")
            app.processEvents()
            assert task.proxy_mode == "file"
            assert task.proxy_urls["http"] == "http://http.invalid/list"
            assert task.proxy_urls["socks5"] == "http://socks5.invalid/list"
            assert task.proxy_files["http"] == "C:/http.txt"
            assert task.proxy_files["socks5"] == "C:/socks5.txt"
        finally:
            window.close()
            app.processEvents()
