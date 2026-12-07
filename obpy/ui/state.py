"""界面共享状态：配置列表、代理、账号、结果库。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from ..core.combos import ComboLoadResult
from ..core.config import ConfigError, load_config
from ..core.custom_methods import CustomMethodStore
from ..core.models import Combo, Proxy
from ..core.storage import ResultStore
from ..paths import CONFIG_DIR, CUSTOM_METHODS_PATH
from ..settings import AppSettings


class AppState(QObject):
    configs_changed = Signal()
    proxies_changed = Signal()
    combos_changed = Signal()

    def __init__(self, settings: AppSettings):
        super().__init__()
        self.settings = settings
        self.storage = ResultStore(settings.db_path)
        self.custom_methods = CustomMethodStore(CUSTOM_METHODS_PATH)
        self.custom_methods.load()
        self.configs: list[dict[str, Any]] = []
        self.proxies: list[Proxy] = []
        self.combos: list[Combo] = []
        self.combo_stats: dict[str, int] = {"total_lines": 0, "duplicates": 0, "invalid": 0}
        self.combo_source = ""
        self.proxy_source = ""
        self.proxy_status: dict[tuple[str, str, int, str, str], dict[str, Any]] = {}
        self.refresh_configs()

    # ---------- 配置 ----------

    def refresh_configs(self) -> None:
        found: list[dict[str, Any]] = []
        for path in sorted(CONFIG_DIR.glob("*")):
            if path.suffix.lower() not in (".yaml", ".yml", ".json"):
                continue
            item: dict[str, Any] = {"path": path, "name": path.stem, "ok": False,
                                    "error": "", "description": "", "tags": [], "requests": 0}
            try:
                config = load_config(path)
                item.update({
                    "name": config.name,
                    "ok": True,
                    "description": config.description,
                    "tags": config.tags,
                    "requests": len(config.requests),
                })
            except ConfigError as exc:
                item["error"] = str(exc)
            found.append(item)
        self.configs = found
        self.configs_changed.emit()

    def config_by_path(self, path: str | Path) -> dict[str, Any] | None:
        target = Path(path).resolve()
        for item in self.configs:
            if item["path"].resolve() == target:
                return item
        return None

    # ---------- 账号 ----------

    def set_combos(self, result: ComboLoadResult | list[Combo], source: str = "") -> None:
        if isinstance(result, ComboLoadResult):
            self.combos = list(result.combos)
            self.combo_stats = {
                "total_lines": result.total_lines,
                "duplicates": result.duplicates,
                "invalid": result.invalid,
            }
        else:
            self.combos = list(result)
            self.combo_stats = {"total_lines": len(self.combos), "duplicates": 0, "invalid": 0}
        self.combo_source = source
        self.combos_changed.emit()

    def clear_combos(self) -> None:
        self.combos = []
        self.combo_source = ""
        self.combo_stats = {"total_lines": 0, "duplicates": 0, "invalid": 0}
        self.combos_changed.emit()

    # ---------- 代理 ----------

    def set_proxies(self, proxies: list[Proxy], source: str = "") -> None:
        self.proxies = list(proxies)
        self.proxy_source = source
        self.proxy_status = {}
        self.proxies_changed.emit()

    def clear_proxies(self) -> None:
        self.proxies = []
        self.proxy_source = ""
        self.proxy_status = {}
        self.proxies_changed.emit()

    # ---------- 结果库 ----------

    def reload_storage(self, db_path: str | Path) -> None:
        old = self.storage
        self.storage = ResultStore(db_path)
        try:
            old.close()
        except Exception:  # noqa: BLE001
            pass

    def close(self) -> None:
        try:
            self.storage.close()
        except Exception:  # noqa: BLE001
            pass
