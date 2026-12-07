"""应用品牌图标（任务栏、窗口、exe 资源共用）。"""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from ..paths import BUNDLE_ROOT
from .theme import COLORS


def make_pixmap(size: int) -> QPixmap:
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


def make_icon() -> QIcon:
    """优先加载 assets/icon.ico（打包后由 PyInstaller 带在 _MEIPASS）。"""
    asset = icon_path()
    if asset is not None:
        icon = QIcon(str(asset))
        if not icon.isNull():
            return icon
    return QIcon(make_pixmap(64))


def icon_path() -> Path | None:
    asset = BUNDLE_ROOT / "assets" / "icon.ico"
    return asset if asset.exists() else None


def apply_windows_window_icon(window: QWidget) -> None:
    """Windows 任务栏在某些环境读取窗口类图标，Qt 默认只设置 WM_SETICON。

    同时设置 WM_SETICON（大/小图标）和窗口类 GCLP_HICON，确保任务栏/Alt-Tab
    使用 assets/icon.ico，而不是 PyInstaller bootloader 的默认图标。
    """
    if sys.platform != "win32":
        return
    asset = icon_path()
    if asset is None:
        return
    try:
        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.LoadImageW.argtypes = [
            ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint,
            ctypes.c_int, ctypes.c_int, ctypes.c_uint,
        ]
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x00000010
        LR_DEFAULTSIZE = 0x00000040
        hicon = user32.LoadImageW(
            None, str(asset), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE
        )
        if not hicon:
            return
        hwnd = int(window.winId())
        WM_SETICON = 0x0080
        user32.SendMessageW(hwnd, WM_SETICON, 1, hicon)  # ICON_BIG
        user32.SendMessageW(hwnd, WM_SETICON, 0, hicon)  # ICON_SMALL
        user32.SetClassLongPtrW(hwnd, -14, hicon)         # GCLP_HICON
        user32.SetClassLongPtrW(hwnd, -34, hicon)         # GCLP_HICONSM
    except Exception:  # noqa: BLE001
        pass
