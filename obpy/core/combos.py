"""账号密码 combo 文件解析。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .models import Combo
from .util import read_text


@dataclass
class ComboLoadResult:
    combos: list[Combo]
    total_lines: int = 0
    duplicates: int = 0
    invalid: int = 0

    @property
    def count(self) -> int:
        return len(self.combos)


def parse_combos_text(text: str, separator: str = ":", max_combos: int = 0) -> ComboLoadResult:
    seen: set[tuple[str, str]] = set()
    combos: list[Combo] = []
    duplicates = invalid = 0
    lines = (text or "").splitlines()
    for line_no, line in enumerate(lines, start=1):
        combo = Combo.parse_line(line, line_no=line_no, separator=separator)
        if combo is None:
            if line.strip() and not line.strip().startswith("#"):
                invalid += 1
            continue
        key = (combo.username, combo.password)
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        combos.append(combo)
        if max_combos and len(combos) >= max_combos:
            break
    return ComboLoadResult(combos=combos, total_lines=len(lines), duplicates=duplicates, invalid=invalid)


def load_combos(path: str | Path, separator: str = ":", max_combos: int = 0) -> ComboLoadResult:
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"账号文件不存在: {file_path}")
    return parse_combos_text(read_text(file_path), separator=separator, max_combos=max_combos)
