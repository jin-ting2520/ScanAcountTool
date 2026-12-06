"""应用路径与目录约定。"""

from __future__ import annotations

import os
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent


def _env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser().resolve() if value else default


CONFIG_DIR = _env_path("OBPY_CONFIG_DIR", APP_ROOT / "configs")
DATA_DIR = _env_path("OBPY_DATA_DIR", APP_ROOT / "data")
LOG_DIR = _env_path("OBPY_LOG_DIR", DATA_DIR / "logs")
EXPORT_DIR = _env_path("OBPY_EXPORT_DIR", DATA_DIR / "exports")
SAMPLE_DIR = APP_ROOT / "samples"

DEFAULT_DB_PATH = DATA_DIR / "results.db"
SETTINGS_PATH = DATA_DIR / "settings.json"

for _directory in (CONFIG_DIR, DATA_DIR, LOG_DIR, EXPORT_DIR):
    try:
        _directory.mkdir(parents=True, exist_ok=True)
    except OSError:
        # 只读安装目录下不阻塞启动，调用方会显示更明确的错误
        pass
