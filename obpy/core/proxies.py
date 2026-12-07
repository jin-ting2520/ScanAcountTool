"""代理导入、解析、轮换与健康状态跟踪。"""

from __future__ import annotations

import asyncio
import json
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterable

import httpx

from .models import Proxy
from .util import read_text


@dataclass
class ProxyParseResult:
    proxies: list[Proxy] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    duplicates: int = 0


def _proxy_from_json_item(item: Any, default_scheme: str) -> Proxy | None:
    if isinstance(item, str):
        return Proxy.parse(item, default_scheme=default_scheme, source="json")
    if not isinstance(item, dict):
        return None
    line = item.get("url") or item.get("proxy") or item.get("proxy_url")
    if line:
        return Proxy.parse_url(str(line), source=str(item.get("source", "json")))
    ip = item.get("ip") or item.get("host")
    port = item.get("port")
    if ip and port:
        scheme = str(item.get("scheme") or item.get("type") or default_scheme).lower()
        if scheme not in ("http", "https", "socks4", "socks5", "socks5h"):
            scheme = default_scheme
        user = item.get("username") or item.get("user") or ""
        password = item.get("password") or item.get("pass") or ""
        auth = ""
        if user:
            from urllib.parse import quote

            auth = f"{quote(str(user), safe='')}:{quote(str(password), safe='')}@"
        return Proxy.parse(f"{scheme}://{auth}{ip}:{port}")
    return None


def _json_proxy_items(data: Any) -> list[Any]:
    if isinstance(data, (str, dict)):
        return [data]
    if isinstance(data, list):
        items: list[Any] = []
        for item in data:
            if isinstance(item, dict) and any(key in item for key in ("data", "proxies", "result")):
                items.extend(_json_proxy_items(item))
            else:
                items.append(item)
        return items
    return []


def _json_proxy_lines(data: Any) -> list[Any]:
    if isinstance(data, dict):
        for key in ("proxy", "url", "proxy_url"):
            if isinstance(data.get(key), str):
                return [data]
        if data.get("ip") and data.get("port"):
            return [data]
        for key in ("data", "proxies", "result", "list", "items"):
            if key in data:
                return _json_proxy_lines(data[key])
    if isinstance(data, list):
        return data
    if isinstance(data, str):
        return [data]
    return []


def parse_proxy_lines(text: str, default_scheme: str = "http") -> ProxyParseResult:
    result = ProxyParseResult()
    seen: set[tuple[str, str, int, str, str]] = set()
    raw = (text or "").strip()
    if not raw:
        return result

    def add_item(item: Any, label: str) -> None:
        proxy = _proxy_from_json_item(item, default_scheme)
        if proxy is None:
            result.errors.append(f"{label} 无法解析")
            return
        if proxy.key in seen:
            result.duplicates += 1
            return
        seen.add(proxy.key)
        result.proxies.append(proxy)

    # 支持 JSON 数组、单对象、{"data": [...]}、{"proxies": "..."} 等常见代理 API
    if raw.startswith("[") or raw.startswith("{"):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = None
        if data is not None:
            items = _json_proxy_lines(data)
            for index, item in enumerate(items, start=1):
                add_item(item, f"JSON 第 {index} 项")
            if result.proxies or result.errors:
                return result

    for line_no, line in enumerate(raw.splitlines(), start=1):
        text_line = line.strip()
        if not text_line or text_line.startswith("#"):
            continue
        proxy = Proxy.parse(text_line, default_scheme=default_scheme, source="text")
        if proxy is None:
            result.errors.append(f"第 {line_no} 行无法解析: {text_line[:120]}")
            continue
        if proxy.key in seen:
            result.duplicates += 1
            continue
        seen.add(proxy.key)
        result.proxies.append(proxy)
    return result


def load_proxies(path: str | Path, default_scheme: str = "http") -> ProxyParseResult:
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"代理文件不存在: {file_path}")
    return parse_proxy_lines(read_text(file_path), default_scheme=default_scheme)


async def fetch_text_async(url: str, timeout: float = 25.0, headers: dict[str, str] | None = None) -> str:
    """通过直连拉取代理/账号源文本。代理源拉取不走业务代理，避免先有鸡还是先有蛋。"""
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        response = await client.get(url, headers=headers or {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
            "Accept": "text/plain, application/json, */*",
        })
        response.raise_for_status()
        return response.text


async def fetch_proxies_from_url(
    url: str, timeout: float = 20.0, default_scheme: str = "http"
) -> list[Proxy]:
    """运行时直接请求代理 URL，兼容单条文本、列表文本、JSON 数组/对象。"""
    text = await fetch_text_async(url, timeout=timeout)
    return parse_proxy_lines(text, default_scheme=default_scheme).proxies


def fetch_text(url: str, timeout: float = 25.0, headers: dict[str, str] | None = None) -> str:
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        response = client.get(url, headers=headers or {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
            "Accept": "text/plain, application/json, */*",
        })
        response.raise_for_status()
        return response.text


@dataclass
class ProxyEntry:
    proxy: Proxy
    in_use: int = 0
    total: int = 0
    success: int = 0
    fail: int = 0
    latency_ms: int = 0
    cooldown_until: float = 0.0
    dead: bool = False
    last_error: str = ""
    egress_ip: str = ""

    @property
    def cooling(self) -> bool:
        return self.cooldown_until > time.time()

    @property
    def available(self) -> bool:
        return not self.dead and not self.cooling

    def snapshot(self) -> dict[str, Any]:
        return {
            "proxy": self.proxy,
            "display": self.proxy.masked,
            "in_use": self.in_use,
            "total": self.total,
            "success": self.success,
            "fail": self.fail,
            "latency_ms": self.latency_ms,
            "cooling": self.cooling,
            "dead": self.dead,
            "last_error": self.last_error,
            "egress_ip": self.egress_ip,
        }


class ProxyPool:
    """异步代理池。

    strategy:
      round_robin / random / sticky / least_used / least_fail
    """

    def __init__(
        self,
        proxies: Iterable[Proxy],
        strategy: str = "round_robin",
        cooldown: float = 60.0,
        max_per_proxy: int = 0,
        dead_after: int = 8,
        *,
        fetcher: Callable[[], Awaitable[list[Proxy]]] | None = None,
        fetch_each: bool = False,
        fetch_interval: float = 5.0,
    ) -> None:
        self.entries = [ProxyEntry(proxy=item) for item in proxies]
        self.strategy = strategy if strategy in {
            "round_robin", "random", "sticky", "least_used", "least_fail"
        } else "round_robin"
        self.cooldown = max(5.0, float(cooldown))
        self.max_per_proxy = max(0, int(max_per_proxy))
        self.dead_after = max(3, int(dead_after))
        self.fetcher = fetcher
        self.fetch_each = fetch_each
        self.fetch_interval = max(0.0, float(fetch_interval))
        self.last_fetch_error = ""
        self.last_fetch_added = 0
        self.last_fetch_at = 0.0
        self._last_exhausted_reset = 0.0
        self._last_fetch = 0.0
        self._fetch_lock = asyncio.Lock()
        self._index = 0
        self._lock = asyncio.Lock()

    @property
    def size(self) -> int:
        return len(self.entries)

    @property
    def alive_count(self) -> int:
        return sum(1 for entry in self.entries if entry.available)

    def stats(self) -> dict[str, Any]:
        now = time.time()
        return {
            "total": len(self.entries),
            "alive": sum(1 for e in self.entries if not e.dead and e.cooldown_until <= now),
            "cooling": sum(1 for e in self.entries if not e.dead and e.cooldown_until > now),
            "dead": sum(1 for e in self.entries if e.dead),
            "in_use": sum(e.in_use for e in self.entries),
            "last_fetch_added": self.last_fetch_added,
            "last_fetch_at": int(self.last_fetch_at),
            "last_fetch_error": self.last_fetch_error,
        }

    def snapshot(self) -> list[dict[str, Any]]:
        return [entry.snapshot() for entry in self.entries]

    def _capacity_ok(self, entry: ProxyEntry) -> bool:
        return self.max_per_proxy <= 0 or entry.in_use < self.max_per_proxy

    def _candidates(self, combo_key: str) -> list[ProxyEntry]:
        available = [e for e in self.entries if e.available and self._capacity_ok(e)]
        if not available:
            return []
        if self.strategy == "random":
            random.shuffle(available)
            return available
        if self.strategy == "sticky" and combo_key:
            start = abs(hash(combo_key)) % len(available)
            return available[start:] + available[:start]
        if self.strategy == "least_used":
            return sorted(available, key=lambda e: (e.total, e.fail))
        if self.strategy == "least_fail":
            return sorted(available, key=lambda e: (e.fail, e.total))
        # round_robin：从全局游标开始找第一个可用项
        self._index = (self._index + 1) % max(1, len(self.entries))
        start = self._index
        ordered = self.entries[start:] + self.entries[:start]
        return [e for e in ordered if e in available]

    async def acquire(
        self,
        combo_key: str = "",
        *,
        wait: bool = True,
        timeout: float = 30.0,
        stop_event: asyncio.Event | None = None,
    ) -> Proxy | None:
        if self.fetcher is not None:
            await self._refresh_dynamic(force=self.fetch_each)
        deadline = time.time() + max(0.0, timeout)
        while True:
            async with self._lock:
                candidates = self._candidates(combo_key)
                if candidates:
                    entry = candidates[0]
                    entry.in_use += 1
                    return entry.proxy
            if self.fetcher is not None and not self.fetch_each:
                await self._refresh_dynamic()
            if not wait or time.time() >= deadline:
                return None
            if stop_event is not None and stop_event.is_set():
                return None
            await asyncio.sleep(0.25)

    async def _refresh_dynamic(self, *, force: bool = False) -> None:
        if self.fetcher is None:
            return
        now = time.time()
        if not force and now - self._last_fetch < self.fetch_interval:
            return
        if self._fetch_lock.locked():
            return
        async with self._fetch_lock:
            if not force and time.time() - self._last_fetch < self.fetch_interval:
                return
            self._last_fetch = time.time()
            try:
                proxies = await self.fetcher()
                self.last_fetch_at = time.time()
                self.last_fetch_error = ""
                if proxies:
                    all_dead = bool(self.entries) and all(e.dead for e in self.entries)
                    # 池子彻底耗尽时，源往往还会返回同一批代理。若只是 add_proxies，
                    # 已知 key 会被跳过，界面就会长期停在“可用 0”。
                    if all_dead and time.time() - self._last_exhausted_reset >= 30:
                        self.entries = []
                        self._last_exhausted_reset = time.time()
                    self.last_fetch_added = self.add_proxies(proxies)
                else:
                    self.last_fetch_added = 0
            except Exception as exc:  # noqa: BLE001
                self.last_fetch_at = time.time()
                self.last_fetch_error = str(exc)[:300]
                self.last_fetch_added = 0

    async def release(
        self,
        proxy: Proxy,
        *,
        ok: bool,
        latency_ms: int = 0,
        error: str = "",
        fatal: bool = False,
    ) -> None:
        async with self._lock:
            entry = next((e for e in self.entries if e.proxy.key == proxy.key), None)
            if entry is None:
                return
            entry.in_use = max(0, entry.in_use - 1)
            entry.total += 1
            if ok:
                entry.success += 1
                entry.fail = 0
                entry.latency_ms = int(latency_ms)
                entry.last_error = ""
            else:
                entry.fail += 1
                entry.last_error = error[:300]
                if fatal or entry.fail >= self.dead_after:
                    # 连接超时/代理错误直接淘汰，避免同一个死代理被并发 worker 反复使用。
                    entry.dead = True
                else:
                    entry.cooldown_until = time.time() + self.cooldown

    async def set_egress_ip(self, proxy: Proxy, ip: str) -> None:
        async with self._lock:
            entry = next((e for e in self.entries if e.proxy.key == proxy.key), None)
            if entry is not None:
                entry.egress_ip = ip

    def reset(self) -> None:
        for entry in self.entries:
            entry.dead = False
            entry.fail = 0
            entry.cooldown_until = 0.0
            entry.last_error = ""

    def add_proxies(self, proxies: Iterable[Proxy]) -> int:
        known = {entry.proxy.key for entry in self.entries}
        added = 0
        for proxy in proxies:
            if proxy.key in known:
                continue
            known.add(proxy.key)
            self.entries.append(ProxyEntry(proxy=proxy))
            added += 1
        return added
