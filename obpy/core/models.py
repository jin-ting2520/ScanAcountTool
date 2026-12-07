"""领域模型：账号、代理、请求轨迹、检测结果、统计。"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from .util import json_safe, mask_secret, mask_url, sanitize_text

PROXY_SCHEMES = ("http", "https", "socks4", "socks5", "socks5h")
DEFAULT_PORTS = {"http": 80, "https": 443, "socks4": 1080, "socks5": 1080, "socks5h": 1080}


class ProxyType(str, Enum):
    HTTP = "http"
    HTTPS = "https"
    SOCKS4 = "socks4"
    SOCKS5 = "socks5"
    SOCKS5H = "socks5h"


@dataclass(frozen=True)
class Proxy:
    """一条代理配置。"""

    scheme: str
    host: str
    port: int
    username: str = ""
    password: str = ""
    source: str = ""

    @property
    def key(self) -> tuple[str, str, int, str, str]:
        return (self.scheme, self.host.lower(), self.port, self.username, self.password)

    @property
    def has_auth(self) -> bool:
        return bool(self.username or self.password)

    @property
    def url(self) -> str:
        host = self.host
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        auth = ""
        if self.username or self.password:
            auth = f"{quote(self.username, safe='')}:{quote(self.password, safe='')}@"
        return f"{self.scheme}://{auth}{host}:{self.port}"

    @property
    def masked(self) -> str:
        host = self.host
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        if self.has_auth:
            return f"{self.scheme}://***:***@{host}:{self.port}"
        return f"{self.scheme}://{host}:{self.port}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "scheme": self.scheme,
            "host": self.host,
            "port": self.port,
            "username": self.username,
            "password": self.password,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Proxy | None":
        return cls.parse_url(str(data.get("url", "")), source=str(data.get("source", "")))

    @classmethod
    def parse(cls, line: str, default_scheme: str = "http", source: str = "") -> "Proxy | None":
        """解析常见代理行格式。

        支持：
          scheme://[user:pass@]host:port
          [user:pass@]host:port
          host:port
          host:port:user:pass
          user:pass:host:port
        """
        raw = (line or "").strip()
        if not raw or raw.startswith("#") or raw.startswith("//"):
            return None
        # 行尾注释（避免误伤密码中的 #：仅当 # 前有空白时截断）
        raw = re.split(r"\s+#", raw, maxsplit=1)[0].strip()
        if not raw:
            return None

        scheme = default_scheme.lower()
        rest = raw
        if "://" in raw:
            scheme, rest = raw.split("://", 1)
            scheme = scheme.lower().strip()
        if scheme not in PROXY_SCHEMES:
            return None
        rest = rest.strip().strip("/")
        if not rest:
            return None

        username = password = ""
        host = ""
        port: int | None = None

        if "@" in rest:
            auth, hostport = rest.rsplit("@", 1)
            if ":" in auth:
                username, password = auth.split(":", 1)
            else:
                username = auth
            username, password = unquote(username), unquote(password)
            host, port = _split_host_port(hostport, scheme)
        else:
            parts = rest.split(":")
            if len(parts) == 2:
                host, port = _split_host_port(rest, scheme)
            elif len(parts) == 4:
                # 判断是 host:port:user:pass 还是 user:pass:host:port
                if _is_port(parts[1]):
                    host, port = parts[0], _to_port(parts[1])
                    username, password = unquote(parts[2]), unquote(parts[3])
                elif _is_port(parts[3]):
                    username, password = unquote(parts[0]), unquote(parts[1])
                    host, port = parts[2], _to_port(parts[3])
                else:
                    return None
            elif len(parts) == 3 and _is_port(parts[1]):
                # host:port:user（有些代理源只给用户名）
                host, port = parts[0], _to_port(parts[1])
                username = unquote(parts[2])
            else:
                return None

        if not host or port is None or not (1 <= port <= 65535):
            return None
        host = host.strip()
        if not host or any(ch.isspace() for ch in host):
            return None
        if ":" in host and not host.startswith("["):
            # 裸 IPv6 地址需要方括号；不支持无法区分的格式
            return None
        return cls(scheme=scheme, host=host.strip("[]"), port=port,
                   username=username, password=password, source=source)

    @classmethod
    def parse_url(cls, url: str, source: str = "") -> "Proxy | None":
        return cls.parse(url, default_scheme="http", source=source)


def _is_port(value: str) -> bool:
    return value.isdigit() and 1 <= int(value) <= 65535


def _to_port(value: str) -> int:
    return int(value)


def _split_host_port(value: str, scheme: str) -> tuple[str, int]:
    value = value.strip()
    if value.startswith("["):
        # [ipv6]:port
        close = value.find("]")
        if close < 0:
            return "", 0
        host = value[1:close]
        tail = value[close + 1:].lstrip(":")
        return host, int(tail) if tail.isdigit() else DEFAULT_PORTS[scheme]
    if ":" in value:
        host, port = value.rsplit(":", 1)
        return host, int(port) if port.isdigit() else DEFAULT_PORTS[scheme]
    return value, DEFAULT_PORTS[scheme]


@dataclass(frozen=True)
class Combo:
    """账号密码组合。"""

    username: str
    password: str
    line_no: int = 0

    @property
    def masked(self) -> str:
        return f"{self.username}:***"

    @property
    def display(self) -> str:
        return f"{self.username}:{mask_secret(self.password)}"

    def to_dict(self) -> dict[str, Any]:
        return {"username": self.username, "password": self.password, "line_no": self.line_no}

    @classmethod
    def parse_line(cls, line: str, line_no: int = 0, separator: str = ":") -> "Combo | None":
        raw = (line or "").strip()
        if not raw or raw.startswith("#"):
            return None
        if separator == ":":
            if ":" not in raw:
                return None
            username, password = raw.split(":", 1)
        else:
            if separator not in raw:
                return None
            username, password = raw.split(separator, 1)
        username, password = username.strip(), password.strip()
        if not username:
            return None
        return cls(username=username, password=password, line_no=line_no)


@dataclass
class RequestTrace:
    method: str
    url: str
    status_code: int = 0
    elapsed_ms: int = 0
    error: str = ""
    response_preview: str = ""
    decoded_preview: str = ""
    http_version: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "url": mask_url(self.url),
            "status_code": self.status_code,
            "elapsed_ms": self.elapsed_ms,
            "error": self.error,
            "response_preview": sanitize_text(self.response_preview, 1200),
            "decoded_preview": sanitize_text(self.decoded_preview, 2000),
            "http_version": self.http_version,
        }


@dataclass
class CheckResult:
    """一个 combo 的检测结果。"""

    combo: Combo
    status: str  # paid / free / invalid / error / retry / valid / custom
    label: str = ""
    reason: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    proxy: str = ""
    elapsed_ms: int = 0
    requests: list[RequestTrace] = field(default_factory=list)
    error: str = ""
    error_kind: str = ""  # network / decode / config / storage / ""
    config_name: str = ""
    config_sha256: str = ""
    run_id: str = ""
    created_at: float = field(default_factory=time.time)
    hit: bool = False

    @property
    def is_valid(self) -> bool:
        return self.status not in {"invalid", "error", "retry", "skipped"}

    @property
    def is_paid(self) -> bool:
        return self.status == "paid"

    @property
    def is_free(self) -> bool:
        return self.status == "free"

    def to_dict(self) -> dict[str, Any]:
        return {
            "username": self.combo.username,
            "password": self.combo.password,
            "status": self.status,
            "label": self.label,
            "reason": sanitize_text(self.reason, 1000),
            "details": json_safe(self.details),
            "proxy": self.proxy,
            "elapsed_ms": self.elapsed_ms,
            "requests": [r.to_dict() for r in self.requests],
            "error": sanitize_text(self.error, 1000),
            "error_kind": self.error_kind,
            "config_name": self.config_name,
            "config_sha256": self.config_sha256,
            "run_id": self.run_id,
            "created_at": self.created_at,
            "hit": self.hit,
        }

    def display_line(self) -> str:
        prefix = {"paid": "[付费]", "free": "[免费]", "invalid": "[无效]",
                  "error": "[错误]", "retry": "[重试]", "valid": "[有效]"}.get(self.status, "[?]")
        return f"{prefix} {self.combo.username} | {self.label or self.status} | {self.reason}"


@dataclass
class RunStats:
    total: int = 0
    done: int = 0
    paid: int = 0
    free: int = 0
    invalid: int = 0
    error: int = 0
    retry: int = 0
    requests: int = 0
    started_at: float = field(default_factory=time.time)
    finished_at: float = 0.0

    @property
    def elapsed(self) -> float:
        end = self.finished_at or time.time()
        return max(0.0, end - self.started_at)

    @property
    def speed(self) -> float:
        return self.done / self.elapsed if self.elapsed > 0 else 0.0

    @property
    def cpm(self) -> float:
        return self.speed * 60.0

    @property
    def progress(self) -> float:
        return (self.done / self.total * 100.0) if self.total else 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "done": self.done,
            "paid": self.paid,
            "free": self.free,
            "invalid": self.invalid,
            "error": self.error,
            "retry": self.retry,
            "requests": self.requests,
            "elapsed": round(self.elapsed, 2),
            "speed": round(self.speed, 2),
            "cpm": round(self.cpm, 1),
            "progress": round(self.progress, 2),
        }

    def add(self, result: CheckResult) -> None:
        # retry/error 不是最终账号结论，不计入已检测；否则代理失败会被误算成已检测。
        if result.status not in ("retry", "error", "skipped"):
            self.done += 1
        if result.status in ("paid", "free", "invalid", "error", "retry"):
            setattr(self, result.status, getattr(self, result.status) + 1)
