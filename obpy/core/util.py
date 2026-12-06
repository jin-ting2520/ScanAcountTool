"""通用小工具：脱敏、JSON 安全化、时间与文件读取。"""

from __future__ import annotations

import base64
import json
import math
import re
import time
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote


_SECRET_QUERY_RE = re.compile(
    r"(?i)([?&](?:_key|key|token|access_token|auth|password|passwd|pwd|secret)=)([^&#\s]*)"
)
_SECRET_JSON_RE = re.compile(
    r'(?i)("(?:_key|token|access_token|password|passwd|pwd|secret|authorization)"\s*:\s*")([^"]*)(")'
)
_SECRET_FORM_RE = re.compile(r"(?i)\b(passwd|password|pwd|token|_key)=([^&\s]*)")


def mask_secret(value: Any, keep: int = 0) -> str:
    """把敏感值替换为固定占位符；keep 仅保留末尾若干字符用于辨识。"""
    text = "" if value is None else str(value)
    if not text:
        return ""
    if keep > 0 and len(text) > keep:
        return "***" + text[-keep:]
    return "***"


def mask_url(url: str) -> str:
    """隐藏 URL 查询串中的令牌/密码。"""
    if not url:
        return ""
    return _SECRET_QUERY_RE.sub(lambda m: m.group(1) + "***", url)


def sanitize_text(text: str, max_len: int = 4000) -> str:
    """用于日志/数据库的响应片段脱敏与截断。"""
    if not text:
        return ""
    cleaned = _SECRET_JSON_RE.sub(lambda m: m.group(1) + "***" + m.group(3), text)
    cleaned = _SECRET_FORM_RE.sub(lambda m: m.group(1) + "=***", cleaned)
    cleaned = _SECRET_QUERY_RE.sub(lambda m: m.group(1) + "***", cleaned)
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len] + f"... [truncated {len(text) - max_len} chars]"
    return cleaned


def json_safe(value: Any, max_str: int = 6000, _depth: int = 0) -> Any:
    """将任意对象转为可 JSON 序列化的结构，限制深度/长度，防止数据库膨胀。"""
    if _depth > 12:
        return "<max-depth>"
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if isinstance(value, str):
        return value if len(value) <= max_str else value[:max_str] + "...[truncated]"
    if isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
        return {"__bytes_hex__": raw[:2048].hex(), "length": len(raw)}
    if is_dataclass(value):
        return json_safe(asdict(value), max_str=max_str, _depth=_depth + 1)
    if isinstance(value, dict):
        return {
            str(k): json_safe(v, max_str=max_str, _depth=_depth + 1)
            for k, v in list(value.items())[:200]
        }
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        if len(items) > 500:
            items = items[:500]
        return [json_safe(v, max_str=max_str, _depth=_depth + 1) for v in items]
    return sanitize_text(str(value), max_len=max_str)


def json_dumps(value: Any, *, indent: int | None = None) -> str:
    return json.dumps(json_safe(value), ensure_ascii=False, indent=indent)


def iso_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def now_ms() -> int:
    return int(time.time() * 1000)


def human_duration(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, sec = divmod(int(seconds), 60)
    if minutes < 60:
        return f"{minutes}m{sec:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m{sec:02d}s"


def human_int(value: int) -> str:
    return f"{int(value):,}"


def safe_filename(name: str, fallback: str = "export") -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", str(name or "")).strip(" ._")
    return cleaned[:120] or fallback


def read_text(path: str | Path) -> str:
    """按常见编码读取文本文件（支持中文 Windows 的 GBK 文件）。"""
    raw = Path(path).read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def b64e(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode()
    return base64.b64encode(data).decode()


def b64d(text: str) -> bytes:
    return base64.b64decode(str(text).strip())


def quote_url(value: Any) -> str:
    return quote("" if value is None else str(value), safe="")


def truncate_middle(text: str, limit: int = 90) -> str:
    text = str(text)
    if len(text) <= limit:
        return text
    half = max(4, (limit - 3) // 2)
    return text[:half] + "..." + text[-half:]
