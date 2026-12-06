"""JSON 路径提取与正则提取。"""

from __future__ import annotations

import re
from typing import Any

_TOKEN_RE = re.compile(
    r"""
    (?P<key>[^\[\].]+)
    | \[(?P<index>\d+)\]
    | \[\s*(?P<qkey>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')\s*\]
    """,
    re.X,
)


class ExtractError(ValueError):
    pass


def _tokens(path: str) -> list[Any]:
    path = (path or "").strip()
    if path in ("", "$", "."):
        return []
    if path.startswith("$."):
        path = path[2:]
    elif path.startswith("$"):
        path = path[1:].lstrip(".")
    tokens: list[Any] = []
    pos = 0
    while pos < len(path):
        if path[pos] == ".":
            pos += 1
            continue
        match = _TOKEN_RE.match(path, pos)
        if not match:
            raise ExtractError(f"无法解析 JSON 路径: {path!r} (位置 {pos})")
        if match.group("key") is not None:
            tokens.append(match.group("key"))
        elif match.group("index") is not None:
            tokens.append(int(match.group("index")))
        else:
            raw = match.group("qkey")
            try:
                tokens.append(bytes(raw[1:-1], "utf-8").decode("unicode_escape"))
            except UnicodeDecodeError:
                tokens.append(raw[1:-1])
        pos = match.end()
    return tokens


def json_get(data: Any, path: str, default: Any = None) -> Any:
    """按 a.b[0].c 或 a["b.c"] 形式取值；不存在时返回 default。"""
    try:
        tokens = _tokens(path)
    except ExtractError:
        return default
    current = data
    for token in tokens:
        if isinstance(token, int):
            if not isinstance(current, (list, tuple)) or token < 0 or token >= len(current):
                return default
            current = current[token]
        else:
            if not isinstance(current, dict) or token not in current:
                return default
            current = current[token]
    return current


def regex_get(text: str, pattern: str, group: int | str = 1, default: Any = None) -> Any:
    if text is None:
        return default
    try:
        match = re.search(pattern, str(text), re.S)
    except re.error as exc:
        raise ExtractError(f"正则语法错误: {exc}") from exc
    if not match:
        return default
    try:
        return match.group(group)
    except (IndexError, KeyError):
        return default


def extract_values(decoded: Any, mapping: dict[str, Any], context: dict[str, Any] | None = None) -> dict[str, Any]:
    """执行配置里的 extract 映射。

    值可以是：
      - "result.data.token"          JSON 路径
      - {path: "...", default: ...}
      - {regex: "...", group: 1, source: "..."}  正则（source 为模板表达式）
      - {expr: "..."}                直接表达式
    """
    context = context or {}
    extracted: dict[str, Any] = {}
    for name, spec in (mapping or {}).items():
        if isinstance(spec, str):
            extracted[name] = json_get(decoded, spec)
        elif isinstance(spec, dict):
            if "expr" in spec:
                from .template import eval_expr

                extracted[name] = eval_expr(str(spec["expr"]), {**context, "decoded": decoded, **extracted})
            elif "regex" in spec:
                source = spec.get("source", "")
                if source:
                    from .template import render_text

                    text = render_text(source, {**context, "decoded": decoded, **extracted})
                else:
                    text = decoded if isinstance(decoded, str) else str(decoded)
                extracted[name] = regex_get(text, str(spec["regex"]), spec.get("group", 1), spec.get("default"))
            elif "path" in spec:
                extracted[name] = json_get(decoded, str(spec["path"]), spec.get("default"))
            elif "json" in spec:
                extracted[name] = json_get(decoded, str(spec["json"]), spec.get("default"))
            else:
                extracted[name] = spec
        else:
            extracted[name] = spec
    return extracted
