"""账号 combo 页面。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ...core.combos import load_combos, parse_combos_text
from ...paths import DATA_DIR
from ..models import ComboTableModel
from ..state import AppState
from ..widgets import Card, KeyValueRow


class ComboPage(QWidget):
    def __init__(self, state: AppState, parent=None):
        super().__init__(parent)
        self.state = state
        self._build_ui()
        self.state.combos_changed.connect(self.refresh)
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(12)
        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("账号 Combo")
        title.setObjectName("PageTitle")
        sub = QLabel("每行一个 user:pass 或 email:password；重复项自动去重")
        sub.setObjectName("PageSub")
        titles.addWidget(title)
        titles.addWidget(sub)
        header.addLayout(titles)
        header.addStretch(1)
        file_btn = QPushButton("导入文件")
        file_btn.setObjectName("PrimaryButton")
        file_btn.clicked.connect(self._import_file)
        paste_btn = QPushButton("粘贴导入")
        paste_btn.setObjectName("GhostButton")
        paste_btn.clicked.connect(self._paste)
        clear_btn = QPushButton("清空")
        clear_btn.setObjectName("DangerButton")
        clear_btn.clicked.connect(self._clear)
        header.addWidget(paste_btn)
        header.addWidget(file_btn)
        header.addWidget(clear_btn)
        root.addLayout(header)

        info_card = Card()
        info_row = QHBoxLayout()
        self.count_label = QLabel("0")
        self.count_label.setObjectName("ValueSmall")
        self.count_hint = QLabel("个有效账号")
        self.count_hint.setObjectName("Muted")
        info_row.addWidget(self.count_label)
        info_row.addWidget(self.count_hint)
        info_row.addSpacing(24)
        self.stats_label = QLabel("尚未导入账号")
        self.stats_label.setObjectName("Tiny")
        info_row.addWidget(self.stats_label, 1)
        info_card.add_layout(info_row)
        root.addWidget(info_card)

        table_card = Card("账号预览", "最多显示 5000 行")
        self.model = ComboTableModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header_view.resizeSection(0, 70)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        table_card.add(self.table, 1)
        root.addWidget(table_card, 1)

        note = QLabel("提示：账号文件建议使用 UTF-8 编码；也兼容 GB18030。密码中的冒号会完整保留（按第一个冒号分割）。")
        note.setObjectName("Tiny")
        root.addWidget(note)

    def refresh(self) -> None:
        self.model.set_combos(self.state.combos)
        self.count_label.setText(str(len(self.state.combos)))
        stats = getattr(self.state, "combo_stats", {}) or {}
        source = Path(self.state.combo_source).name if self.state.combo_source else "未记录来源"
        if self.state.combos:
            self.stats_label.setText(
                f"来源：{source}  ·  总行数 {stats.get('total_lines', 0)}  ·  "
                f"重复 {stats.get('duplicates', 0)}  ·  非法 {stats.get('invalid', 0)}"
            )
        else:
            self.stats_label.setText("尚未导入账号")

    def _import_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择账号文件", str(DATA_DIR),
                                              "文本 (*.txt *.lst *.csv);;所有文件 (*)")
        if not path:
            return
        try:
            result = load_combos(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "读取失败", str(exc))
            return
        self.state.set_combos(result, source=path)
        self.state.settings.last_combo = path
        self.state.settings.save()

    def _paste(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("粘贴账号")
        dialog.resize(560, 420)
        layout = QVBoxLayout(dialog)
        label = QLabel("每行一个 user:pass，例如：\nuser1@example.com:password1\nuser2@example.com:password2")
        label.setObjectName("Muted")
        layout.addWidget(label)
        editor = QPlainTextEdit()
        editor.setPlaceholderText("在此粘贴账号…")
        layout.addWidget(editor, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        result = parse_combos_text(editor.toPlainText())
        if not result.combos:
            QMessageBox.warning(self, "没有有效账号", "未解析到有效的 user:pass 行。")
            return
        self.state.set_combos(result, source="粘贴导入")
        self.state.settings.last_combo = ""
        self.state.settings.save()

    def _clear(self) -> None:
        if not self.state.combos:
            return
        answer = QMessageBox.question(self, "清空账号", f"确定清空 {len(self.state.combos)} 个账号？")
        if answer == QMessageBox.StandardButton.Yes:
            self.state.clear_combos()
