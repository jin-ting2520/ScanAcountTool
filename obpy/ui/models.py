"""Qt 表格模型。"""

from __future__ import annotations

import time
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor

from ..core.models import Combo, Proxy
from .theme import COLORS

_STATUS_TEXT = {
    "paid": "有效付费",
    "free": "免费无效",
    "invalid": "无效",
    "error": "错误",
    "retry": "重试",
    "valid": "有效",
}
_STATUS_COLOR = {
    "paid": COLORS["green"],
    "free": COLORS["amber"],
    "invalid": COLORS["muted"],
    "error": COLORS["red"],
    "retry": COLORS["purple"],
    "valid": COLORS["cyan"],
}


def _status_color(status: str) -> QColor:
    return QColor(_STATUS_COLOR.get(status, COLORS["text"]))


def _format_ts(value: Any) -> str:
    if isinstance(value, (int, float)) and value > 0:
        return time.strftime("%m-%d %H:%M:%S", time.localtime(value))
    text = str(value or "")
    if "T" in text:
        return text.replace("T", " ")[:19]
    return text[:19]


class ResultTableModel(QAbstractTableModel):
    COLUMNS = ["账号", "密码", "类型", "说明", "代理", "耗时", "时间"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[dict[str, Any]] = []
        self.show_password = False
        self.max_rows = 2000

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self.rows)):
            return None
        row = self.rows[index.row()]
        column = index.column()
        status = str(row.get("status") or "")
        if role == Qt.ItemDataRole.DisplayRole:
            if column == 0:
                return row.get("username", "")
            if column == 1:
                return row.get("password", "") if self.show_password else "••••••"
            if column == 2:
                return row.get("label") or _STATUS_TEXT.get(status, status)
            if column == 3:
                reason = str(row.get("reason") or "")
                return reason if len(reason) <= 70 else reason[:68] + "…"
            if column == 4:
                return row.get("proxy", "") or "直连"
            if column == 5:
                return f"{int(row.get('elapsed_ms') or 0)} ms"
            if column == 6:
                return _format_ts(row.get("created_at"))
        elif role == Qt.ItemDataRole.ForegroundRole:
            if column == 2:
                return _status_color(status)
            if column == 0:
                return QColor(COLORS["text"])
            if column in (1, 4, 5, 6):
                return QColor(COLORS["muted"])
            if column == 3:
                return QColor("#b8c2d2")
        elif role == Qt.ItemDataRole.TextAlignmentRole and column in (2, 5):
            return int(Qt.AlignmentFlag.AlignCenter)
        elif role == Qt.ItemDataRole.ToolTipRole:
            return str(row.get("reason") or row.get("error") or "")
        elif role == Qt.ItemDataRole.UserRole:
            return row
        return None

    def add_result(self, row: dict[str, Any]) -> None:
        self.beginInsertRows(QModelIndex(), 0, 0)
        self.rows.insert(0, row)
        if len(self.rows) > self.max_rows:
            self.rows.pop()
        self.endInsertRows()

    def set_rows(self, rows: list[dict[str, Any]]) -> None:
        self.beginResetModel()
        self.rows = list(rows[: self.max_rows])
        self.endResetModel()

    def row_at(self, row: int) -> dict[str, Any] | None:
        if 0 <= row < len(self.rows):
            return self.rows[row]
        return None

    def clear(self) -> None:
        self.beginResetModel()
        self.rows = []
        self.endResetModel()

    def set_show_password(self, show: bool) -> None:
        self.show_password = bool(show)
        if self.rows:
            self.dataChanged.emit(self.index(0, 1), self.index(len(self.rows) - 1, 1),
                                  [Qt.ItemDataRole.DisplayRole])


class ProxyTableModel(QAbstractTableModel):
    COLUMNS = ["类型", "地址", "认证", "状态", "延迟", "出口 IP", "来源"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proxies: list[Proxy] = []
        self.status: dict[tuple, dict[str, Any]] = {}
        self._row_by_key: dict[tuple, int] = {}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.proxies)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self.proxies)):
            return None
        proxy = self.proxies[index.row()]
        status = self.status.get(proxy.key, {})
        checking = status.get("checking", False)
        ok = status.get("ok")
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if column == 0:
                return proxy.scheme.upper()
            if column == 1:
                host = proxy.host if len(proxy.host) <= 28 else proxy.host[:26] + "…"
                return f"{host}:{proxy.port}"
            if column == 2:
                return "有" if proxy.has_auth else "—"
            if column == 3:
                if checking:
                    return "检测中…"
                if ok is True:
                    return "可用"
                if ok is False:
                    return "失败"
                return "未检测"
            if column == 4:
                return f"{status.get('latency_ms', 0)} ms" if status.get("latency_ms") else "—"
            if column == 5:
                return status.get("ip", "") or "—"
            if column == 6:
                return proxy.source or "—"
        elif role == Qt.ItemDataRole.ForegroundRole:
            if column == 3:
                if checking:
                    return QColor(COLORS["amber"])
                if ok is True:
                    return QColor(COLORS["green"])
                if ok is False:
                    return QColor(COLORS["red"])
                return QColor(COLORS["muted"])
            if column in (1, 2, 4, 5, 6):
                return QColor(COLORS["muted"])
        elif role == Qt.ItemDataRole.TextAlignmentRole and column in (0, 2, 3, 4):
            return int(Qt.AlignmentFlag.AlignCenter)
        elif role == Qt.ItemDataRole.ToolTipRole:
            if status.get("error"):
                return str(status["error"])
            return proxy.masked
        elif role == Qt.ItemDataRole.UserRole:
            return proxy
        return None

    def set_proxies(self, proxies: list[Proxy]) -> None:
        self.beginResetModel()
        self.proxies = list(proxies)
        self.status = {}
        self._row_by_key = {proxy.key: row for row, proxy in enumerate(self.proxies)}
        self.endResetModel()

    def update_status(self, proxy: Proxy, data: dict[str, Any]) -> None:
        self.status[proxy.key] = data
        self._emit_row(proxy)

    def update_statuses(self, items: list[tuple[Proxy, dict[str, Any]]]) -> None:
        rows: list[int] = []
        for proxy, data in items:
            self.status[proxy.key] = data
            row = self._row_by_key.get(proxy.key)
            if row is not None:
                rows.append(row)
        if rows:
            self.dataChanged.emit(
                self.index(min(rows), 0),
                self.index(max(rows), len(self.COLUMNS) - 1),
            )

    def set_all_checking(self, checking: bool) -> None:
        for proxy in self.proxies:
            current = dict(self.status.get(proxy.key, {}))
            current["checking"] = checking
            self.status[proxy.key] = current
        if self.proxies:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self.proxies) - 1, len(self.COLUMNS) - 1),
            )

    def set_checking(self, proxy: Proxy, checking: bool) -> None:
        current = dict(self.status.get(proxy.key, {}))
        current["checking"] = checking
        self.status[proxy.key] = current
        self._emit_row(proxy)

    def _emit_row(self, proxy: Proxy) -> None:
        row = self._row_by_key.get(proxy.key)
        if row is None:
            return
        self.dataChanged.emit(self.index(row, 0), self.index(row, len(self.COLUMNS) - 1))

    def row_at(self, row: int) -> Proxy | None:
        return self.proxies[row] if 0 <= row < len(self.proxies) else None


class ComboTableModel(QAbstractTableModel):
    COLUMNS = ["#", "账号", "密码"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.combos: list[Combo] = []
        self.max_rows = 5000

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.combos)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self.combos)):
            return None
        combo = self.combos[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            if index.column() == 0:
                return str(index.row() + 1)
            if index.column() == 1:
                return combo.username
            if index.column() == 2:
                return combo.password
        elif role == Qt.ItemDataRole.ForegroundRole and index.column() == 0:
            return QColor(COLORS["faint"])
        elif role == Qt.ItemDataRole.TextAlignmentRole and index.column() == 0:
            return int(Qt.AlignmentFlag.AlignRight)
        return None

    def set_combos(self, combos: list[Combo]) -> None:
        self.beginResetModel()
        self.combos = list(combos[: self.max_rows])
        self.endResetModel()
