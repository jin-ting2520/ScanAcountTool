"""桌面端持久化设置。"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .paths import APP_ROOT, DEFAULT_DB_PATH, SETTINGS_PATH


@dataclass
class AppSettings:
    db_path: str = str(DEFAULT_DB_PATH)
    concurrency: int = 20
    max_per_proxy: int = 3
    use_proxy: bool = False
    proxy_strategy: str = "round_robin"
    retries: int = 1
    rate_limit: float = 0.0
    delay_min: float = 0.0
    delay_max: float = 0.0
    save_invalid: bool = False
    stop_on_hit: bool = False
    proxy_check_url: str = "https://api.ipify.org?format=json"
    default_proxy_url: str = ""
    remote_proxy_sources: list[dict] = field(default_factory=list)
    last_config: str = ""
    last_combo: str = ""
    last_proxy: str = ""
    geometry: str = ""
    limit: int = 0

    def __post_init__(self) -> None:
        self.db_path = str(_resolve(self.db_path or str(DEFAULT_DB_PATH)))

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def load(cls, path: str | Path = SETTINGS_PATH) -> "AppSettings":
        file_path = Path(path)
        if not file_path.exists():
            return cls()
        try:
            data = json.loads(file_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        allowed = {item.name for item in fields(cls)}
        values = {key: value for key, value in data.items() if key in allowed}
        try:
            instance = cls(**values)
        except (TypeError, ValueError):
            return cls()
        return instance

    def save(self, path: str | Path = SETTINGS_PATH) -> None:
        file_path = Path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


def _resolve(value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = APP_ROOT / path
    return path
