"""基于 curl_cffi(libcurl) 的异步 HTTP 客户端。

选择 curl_cffi 的原因：
- 原生支持 HTTP/HTTPS/SOCKS4/SOCKS5/SOCKS5H 代理；
- libcurl 连接池与 HTTP/2，性能优于纯 Python 实现；
- 可选用 Chrome/Firefox/Safari 的 TLS/HTTP2 指纹（impersonate），提高代理场景隐蔽性。

业务层只依赖 HttpResponse，不直接依赖 curl_cffi。
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from typing import Any

from curl_cffi.requests import AsyncSession
from curl_cffi.requests.errors import RequestsError

from .models import Proxy
from .util import sanitize_text

_IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


class HttpError(RuntimeError):
    def __init__(self, message: str, kind: str = "network", status_code: int = 0):
        super().__init__(message)
        self.kind = kind
        self.status_code = status_code


@dataclass
class HttpSettings:
    timeout: float = 20.0
    connect_timeout: float = 6.0
    verify_tls: bool = True
    follow_redirects: bool = True
    impersonate: str | None = None
    http_version: str | None = None
    max_body: int = 2_000_000
    default_headers: dict[str, str] = field(default_factory=lambda: {
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Connection": "keep-alive",
    })


@dataclass
class HttpResponse:
    status_code: int
    headers: dict[str, str]
    content: bytes
    text: str
    url: str
    elapsed_ms: int
    http_version: str = ""

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 400

    def preview(self, limit: int = 4000) -> str:
        return sanitize_text(self.text, max_len=limit)


class HttpClient:
    def __init__(self, proxy: Proxy | None, settings: HttpSettings | None = None):
        self.proxy = proxy
        self.settings = settings or HttpSettings()
        self._session: AsyncSession | None = None
        self._lock = asyncio.Lock()

    @property
    def proxy_url(self) -> str | None:
        return self.proxy.url if self.proxy else None

    @property
    def proxies(self) -> dict[str, str] | None:
        if not self.proxy:
            return None
        url = self.proxy.url
        # libcurl 对 socks5h 使用远端 DNS；显式同时设置 http/https
        return {"http": url, "https": url, "all": url}

    async def start(self) -> None:
        async with self._lock:
            if self._session is None:
                self._session = AsyncSession(
                    timeout=self.settings.timeout,
                    max_clients=4,
                    default_headers=True,
                    trust_env=False,
                )

    async def close(self) -> None:
        async with self._lock:
            if self._session is not None:
                try:
                    await self._session.close()
                finally:
                    self._session = None

    async def clear_cookies(self) -> None:
        if self._session is not None:
            self._session.cookies.clear()

    def _timeout_value(self, total: float) -> float | tuple[float, float]:
        total = max(0.1, float(total))
        connect = max(0.0, float(self.settings.connect_timeout or 0.0))
        if connect and connect < total:
            return (connect, total)
        return total

    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        body: Any = None,
        body_type: str = "auto",
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
        verify_tls: bool | None = None,
        follow_redirects: bool | None = None,
        impersonate: str | None = None,
        http_version: str | None = None,
        max_body: int | None = None,
    ) -> HttpResponse:
        await self.start()
        assert self._session is not None

        final_headers = dict(self.settings.default_headers)
        for key, value in (headers or {}).items():
            if value is not None:
                final_headers[str(key)] = str(value)
        if not any(key.lower() == "user-agent" for key in final_headers):
            final_headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

        request_kwargs: dict[str, Any] = {
            "headers": final_headers,
            "timeout": self._timeout_value(self.settings.timeout if timeout is None else timeout),
            "allow_redirects": self.settings.follow_redirects if follow_redirects is None else follow_redirects,
            "verify": self.settings.verify_tls if verify_tls is None else verify_tls,
        }
        if params:
            request_kwargs["params"] = params
        if self.proxies:
            request_kwargs["proxies"] = self.proxies
        selected_impersonate = impersonate or self.settings.impersonate
        if selected_impersonate:
            request_kwargs["impersonate"] = selected_impersonate
        selected_http_version = http_version or self.settings.http_version
        if selected_http_version:
            request_kwargs["http_version"] = _normalize_http_version(selected_http_version)

        body_type = (body_type or "auto").lower()
        if body is not None:
            if body_type == "json":
                request_kwargs["json"] = body
            elif body_type == "form":
                request_kwargs["data"] = body
            elif body_type == "raw":
                request_kwargs["content"] = body if isinstance(body, bytes) else str(body).encode("utf-8")
            else:
                if isinstance(body, (dict, list)):
                    request_kwargs["data"] = body
                elif isinstance(body, bytes):
                    request_kwargs["content"] = body
                else:
                    request_kwargs["content"] = str(body).encode("utf-8")

        started = time.perf_counter()
        try:
            response = await self._session.request(method.upper(), url, **request_kwargs)
        except asyncio.CancelledError:
            raise
        except RequestsError as exc:
            raise HttpError(_classify_error(exc), kind=_error_kind(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HttpError(str(exc), kind="network") from exc
        elapsed_ms = int((time.perf_counter() - started) * 1000)

        content = response.content or b""
        limit = max_body or self.settings.max_body
        if len(content) > limit:
            content = content[:limit]
        try:
            text = response.text
        except Exception:  # noqa: BLE001
            text = content.decode("utf-8", errors="replace")
        return HttpResponse(
            status_code=int(response.status_code),
            headers={str(k).lower(): str(v) for k, v in dict(response.headers).items()},
            content=content,
            text=text,
            url=str(response.url),
            elapsed_ms=elapsed_ms,
            http_version=str(getattr(response, "http_version", "") or ""),
        )


def _normalize_http_version(value: str) -> str | None:
    text = str(value).strip().lower()
    if text in ("", "auto", "0", "none"):
        return None
    if text in ("2", "v2", "http2", "h2"):
        return "v2"
    if text in ("3", "v3", "http3", "h3"):
        return "v3"
    if text in ("1.1", "v1.1", "http1.1", "http/1.1"):
        return "v1.1"
    return text


def _classify_error(exc: Exception) -> str:
    message = str(exc)
    lowered = message.lower()
    if "timeout" in lowered or "timed out" in lowered:
        return f"请求超时: {message}"
    if "proxy" in lowered or "socks" in lowered or "connect" in lowered:
        return f"代理/连接失败: {message}"
    if "ssl" in lowered or "tls" in lowered or "certificate" in lowered:
        return f"TLS 失败: {message}"
    return f"请求失败: {message}"


def _error_kind(exc: Exception) -> str:
    lowered = str(exc).lower()
    if "timeout" in lowered or "timed out" in lowered:
        return "timeout"
    if "proxy" in lowered or "socks" in lowered:
        return "proxy"
    if "ssl" in lowered or "tls" in lowered or "certificate" in lowered:
        return "tls"
    return "network"


async def check_proxy(
    proxy: Proxy,
    check_url: str = "https://api.ipify.org?format=json",
    timeout: float = 15.0,
) -> dict[str, Any]:
    """检测代理连通性并尽量返回出口 IP。"""
    client = HttpClient(proxy, HttpSettings(timeout=timeout, verify_tls=False))
    started = time.perf_counter()
    try:
        response = await client.request("GET", check_url, headers={"Accept": "application/json, text/plain, */*"})
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        result: dict[str, Any] = {
            "ok": 200 <= response.status_code < 400,
            "status": response.status_code,
            "latency_ms": elapsed_ms,
            "ip": _extract_ip(response.text),
            "error": "" if 200 <= response.status_code < 400 else response.preview(200),
        }
        return result
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "status": 0,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "ip": "",
            "error": str(exc)[:300],
        }
    finally:
        await client.close()


def _extract_ip(text: str) -> str:
    text = text or ""
    import json

    try:
        data = json.loads(text)
        if isinstance(data, dict):
            for key in ("origin", "ip", "query", "address"):
                value = data.get(key)
                if value:
                    return str(value).split(",")[0].strip()
    except (ValueError, TypeError):
        pass
    match = _IP_RE.search(text)
    return match.group(0) if match else text.strip()[:64]
