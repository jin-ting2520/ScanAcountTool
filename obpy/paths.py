"""应用路径与目录约定（兼容源码运行与 PyInstaller 单文件打包）。"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    # 单文件 exe：数据/配置放在 exe 同级目录，升级替换 exe 不会丢配置。
    APP_ROOT = Path(sys.executable).resolve().parent
    BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", APP_ROOT))
else:
    APP_ROOT = Path(__file__).resolve().parent.parent
    BUNDLE_ROOT = APP_ROOT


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
CUSTOM_METHODS_PATH = DATA_DIR / "custom_methods.json"


def _bootstrap_bundled_configs() -> None:
    """首次从 exe 启动时，把打包内的示例配置复制到外部 configs/。"""
    if not FROZEN:
        return
    source = BUNDLE_ROOT / "configs"
    if not source.is_dir():
        return
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        for file_path in source.iterdir():
            if not file_path.is_file():
                continue
            target = CONFIG_DIR / file_path.name
            if not target.exists():
                shutil.copy2(file_path, target)
    except OSError:
        pass


for _directory in (CONFIG_DIR, DATA_DIR, LOG_DIR, EXPORT_DIR):
    try:
        _directory.mkdir(parents=True, exist_ok=True)
    except OSError:
        # 只读安装目录下不阻塞启动，调用方会显示更明确的错误
        pass

_bootstrap_bundled_configs()
