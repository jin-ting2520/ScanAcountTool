"""暗色主题 QSS 与配色。"""

from __future__ import annotations

COLORS = {
    "bg": "#0e1116",
    "sidebar": "#12151c",
    "card": "#171b23",
    "card2": "#1c212b",
    "border": "#262d39",
    "border_light": "#333b49",
    "text": "#e7eaf0",
    "muted": "#8b94a7",
    "faint": "#5f6879",
    "accent": "#4f8cff",
    "accent_hover": "#6aa0ff",
    "green": "#22c55e",
    "amber": "#f59e0b",
    "red": "#ef4444",
    "purple": "#a78bfa",
    "cyan": "#22d3ee",
}

STYLE = """
* {
    outline: none;
}
QWidget {
    color: #e7eaf0;
    font-family: "Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif;
    font-size: 13px;
}
QWidget#Root {
    background: #0e1116;
}
QFrame#Sidebar {
    background: #12151c;
    border-right: 1px solid #202631;
}
QFrame#TopBar {
    background: #12151c;
    border-bottom: 1px solid #202631;
}
QLabel#TopBrandTitle {
    font-size: 18px;
    font-weight: 700;
    color: #f2f5fa;
    letter-spacing: 0.5px;
}
QLabel#TopBrandSub {
    font-size: 10px;
    color: #6f7a90;
}
QPushButton#TopNavButton {
    background: transparent;
    border: none;
    border-radius: 8px;
    color: #8b94a7;
    padding: 9px 12px;
    font-size: 13px;
}
QPushButton#TopNavButton:hover {
    background: #1a202b;
    color: #d7deea;
}
QPushButton#TopNavButton:checked {
    background: #1c2636;
    color: #ffffff;
    font-weight: 600;
    border-bottom: 2px solid #4f8cff;
}
QLabel#BrandTitle {
    font-size: 20px;
    font-weight: 700;
    color: #f2f5fa;
    letter-spacing: 1px;
}
QLabel#BrandSub {
    font-size: 11px;
    color: #6f7a90;
}
QLabel#PageTitle {
    font-size: 22px;
    font-weight: 700;
    color: #f4f6fa;
}
QLabel#PageSub {
    font-size: 12px;
    color: #8b94a7;
}
QLabel#SectionTitle {
    font-size: 13px;
    font-weight: 600;
    color: #c8d0de;
}
QLabel#Muted {
    color: #8b94a7;
    font-size: 12px;
}
QLabel#Tiny {
    color: #6f7a90;
    font-size: 11px;
}
QLabel#Value {
    color: #f4f6fa;
    font-size: 24px;
    font-weight: 700;
}
QLabel#ValueSmall {
    color: #f4f6fa;
    font-size: 18px;
    font-weight: 700;
}
QFrame#Card {
    background: #171b23;
    border: 1px solid #262d39;
    border-radius: 12px;
}
QFrame#StatCard {
    background: #171b23;
    border: 1px solid #262d39;
    border-radius: 12px;
}
QFrame#InlineCard {
    background: #1b2029;
    border: 1px solid #29313e;
    border-radius: 9px;
}
QFrame#Separator {
    background: #262d39;
    max-height: 1px;
}
QPushButton {
    background: #212834;
    color: #dfe5ef;
    border: 1px solid #303948;
    border-radius: 8px;
    padding: 7px 14px;
    min-height: 18px;
}
QPushButton:hover {
    background: #293241;
    border-color: #3b4658;
}
QPushButton:pressed {
    background: #1b2230;
}
QPushButton:disabled {
    color: #596274;
    background: #1a1f28;
    border-color: #252c37;
}
QPushButton#PrimaryButton {
    background: #4f8cff;
    color: #ffffff;
    border: 1px solid #4f8cff;
    font-weight: 600;
    padding: 8px 22px;
}
QPushButton#PrimaryButton:hover {
    background: #6aa0ff;
    border-color: #6aa0ff;
}
QPushButton#PrimaryButton:disabled {
    background: #2b3d5e;
    border-color: #2b3d5e;
    color: #8ba0c2;
}
QPushButton#DangerButton {
    background: #3a1f24;
    color: #ff9b9b;
    border: 1px solid #5a2a31;
}
QPushButton#DangerButton:hover {
    background: #4a252c;
}
QPushButton#GhostButton {
    background: transparent;
    border: 1px solid #2b3441;
    color: #aab4c5;
}
QPushButton#GhostButton:hover {
    background: #1d2430;
    color: #e7eaf0;
}
QPushButton#NavButton {
    background: transparent;
    border: none;
    border-radius: 9px;
    color: #8b94a7;
    text-align: left;
    padding: 10px 14px;
    font-size: 13px;
}
QPushButton#NavButton:hover {
    background: #181d26;
    color: #d7deea;
}
QPushButton#NavButton:checked {
    background: #1c2636;
    color: #ffffff;
    font-weight: 600;
    border-left: 3px solid #4f8cff;
}
QPushButton#NavButton[collapsed="true"] {
    text-align: center;
    padding: 10px 0;
    font-size: 16px;
}
QPushButton#SidebarToggle {
    background: transparent;
    border: 1px solid #2b3441;
    border-radius: 8px;
    color: #8b94a7;
    padding: 7px 10px;
    text-align: left;
    font-size: 12px;
}
QPushButton#SidebarToggle:hover {
    background: #1d2430;
    color: #e7eaf0;
    border-color: #3a4555;
}
QPushButton#SidebarToggle[collapsed="true"] {
    text-align: center;
    padding: 7px 0;
    font-size: 18px;
    color: #9fb0c7;
}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: #10141b;
    border: 1px solid #2b3441;
    border-radius: 8px;
    padding: 6px 9px;
    min-height: 19px;
    selection-background-color: #35558f;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border-color: #4f8cff;
}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {
    color: #5f6879;
    background: #151a22;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background: #171b23;
    border: 1px solid #2b3441;
    selection-background-color: #26344a;
    padding: 4px;
    outline: none;
}
QCheckBox {
    spacing: 7px;
    color: #b8c2d2;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #3a4555;
    background: #10141b;
}
QCheckBox::indicator:checked {
    background: #4f8cff;
    border-color: #4f8cff;
}
QCheckBox::indicator:hover {
    border-color: #5d6a7d;
}
QProgressBar {
    background: #10141b;
    border: 1px solid #252c37;
    border-radius: 6px;
    height: 10px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk {
    background: #4f8cff;
    border-radius: 5px;
}
QTableView {
    background: #12161d;
    alternate-background-color: #141922;
    border: 1px solid #262d39;
    border-radius: 9px;
    gridline-color: transparent;
    selection-background-color: #223350;
    selection-color: #ffffff;
}
QTableView::item {
    padding: 6px 8px;
    border-bottom: 1px solid #1d232d;
}
QTableWidget {
    background: #12161d;
    alternate-background-color: #141922;
    border: 1px solid #262d39;
    border-radius: 8px;
    gridline-color: #1d232d;
    selection-background-color: #223350;
    selection-color: #ffffff;
}
QHeaderView {
    background: #1a1f28;
    border: none;
}
QHeaderView::section {
    background: #1a1f28;
    color: #8f99ab;
    border: none;
    border-bottom: 1px solid #2a323f;
    padding: 8px;
    font-size: 12px;
    font-weight: 600;
}
QTabWidget::pane {
    border: 1px solid #262d39;
    border-radius: 10px;
    background: transparent;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    color: #8b94a7;
    padding: 9px 18px;
    margin-right: 4px;
    border-bottom: 2px solid transparent;
    font-size: 13px;
}
QTabBar::tab:hover {
    color: #d7deea;
    background: #171d27;
    border-radius: 7px 7px 0 0;
}
QTabBar::tab:selected {
    color: #ffffff;
    border-bottom: 2px solid #4f8cff;
    font-weight: 600;
}
QGroupBox {
    border: 1px solid #262d39;
    border-radius: 9px;
    margin-top: 12px;
    padding: 12px 8px 8px 8px;
    background: #151a22;
    font-weight: 600;
    color: #c8d0de;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 5px;
    color: #9fb0c7;
    background: #151a22;
}
QHeaderView::section {
    background: #1a1f28;
    color: #8f99ab;
    border: none;
    border-bottom: 1px solid #2a323f;
    padding: 8px;
    font-size: 12px;
    font-weight: 600;
}
QTableCornerButton::section {
    background: #1a1f28;
    border: none;
}
QPlainTextEdit, QTextEdit, QTextBrowser {
    background: #0f1319;
    border: 1px solid #262d39;
    border-radius: 9px;
    color: #c9d1de;
    selection-background-color: #2c4368;
    font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 12px;
}
QPlainTextEdit#LogView {
    background: #0c1015;
    color: #9fb0c7;
}
QListWidget {
    background: #12161d;
    border: 1px solid #262d39;
    border-radius: 9px;
    padding: 5px;
}
QListWidget::item {
    padding: 9px 10px;
    border-radius: 7px;
    color: #b9c3d3;
}
QListWidget::item:hover {
    background: #1b212b;
}
QListWidget::item:selected {
    background: #1f2b3e;
    color: #ffffff;
}
QSplitter::handle {
    background: #232a35;
}
QSplitter::handle:vertical {
    height: 4px;
}
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #2e3745;
    min-height: 28px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #3b4658;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: #2e3745;
    min-width: 28px;
    border-radius: 4px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
QStatusBar {
    background: #12151c;
    border-top: 1px solid #202631;
    color: #6f7a90;
    font-size: 11px;
}
QToolTip {
    background: #1c222c;
    color: #dfe5ef;
    border: 1px solid #354052;
    padding: 5px;
}
QDialog {
    background: #12161d;
}
QMessageBox {
    background: #12161d;
}
QScrollArea {
    border: none;
    background: transparent;
}
"""
