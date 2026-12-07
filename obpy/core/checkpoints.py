"""按「配置 + combo 文件」保存断点续跑进度。

只记录已经得到最终结果的账号哈希，既不保存明文密码，也不会把
超时/代理错误记为完成；下次运行会重新尝试这类账号。
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Iterable

from .models import Combo

DONE_STATUSES = {"paid", "free", "valid", "invalid"}


def combo_hash(combo: Combo) -> str:
    raw = f"{combo.username}\x00{combo.password}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def checkpoint_key(config_path: str, config_sha256: str, combo_path: str) -> str:
    # 配置路径不参与 key：移动/复制配置目录后仍能识别同一份配置的断点。
    # 配置内容用 SHA 区分，combo 文件仍按路径区分。
    raw = "\x00".join(
        (
            str(config_sha256 or ""),
            str(Path(combo_path).resolve()),
        )
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class CheckpointStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        return self.root / f"{key}.jsonl"

    def done(self, key: str) -> set[str]:
        path = self._path(key)
        if not path.exists():
            return set()
        done: set[str] = set()
        try:
            with path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        item = json.loads(line)
                    except (ValueError, TypeError):
                        continue
                    value = str(item.get("h") or "")
                    if value:
                        done.add(value)
        except OSError:
            return done
        return done

    def count(self, key: str) -> int:
        return len(self.done(key))

    def add(self, key: str, combo: Combo, status: str) -> None:
        if status not in DONE_STATUSES:
            return
        item = {"h": combo_hash(combo), "s": status, "ts": int(time.time())}
        path = self._path(key)
        try:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")
        except OSError:
            pass

    def add_many(self, key: str, combos: Iterable[Combo], status: str) -> None:
        for combo in combos:
            self.add(key, combo, status)

    def clear(self, key: str) -> None:
        try:
            self._path(key).unlink(missing_ok=True)
        except OSError:
            pass
