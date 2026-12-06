"""代理导入、解析、轮换与健康状态跟踪。"""

from __future__ import annotations

import asyncio
import json
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import httpx

from .models import Proxy
from .util import read_text


@dataclass
class ProxyParseResult:
    proxies: list[Proxy] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    duplicates: int = 0


def parse_proxy_lines(text: str, default_scheme: str = "http") -> ProxyParseResult:
    result = ProxyParseResult()
    seen: set[tuple[str, str, int, str, str]] = set()
    raw = (text or "").strip()
    if not raw:
        return result
    # 支持 JSON 数组（很多代理 API 直接返回 JSON）
    if raw.startswith("["):
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                for index, item in enumerate(data, start=1):
                    if isinstance(item, dict):
                        line = item.get("url") or item.get("proxy") or ""
                        proxy = Proxy.parse_url(str(line), source=str(item.get("source", "json")))
                    else:
                        proxy = Proxy.parse(str(item), default_scheme=default_scheme, source="json")
                    if proxy is None:
                        result.errors.append(f"JSON 第 {index} 项无法解析")
                        continue
                    if proxy.key in seen:
                        result.duplicates += 1
                        continue
                    seen.add(proxy.key)
                    result.proxies.append(proxy)
                return result
        except json.JSONDecodeError:
            pass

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
    ) -> None:
        self.entries = [ProxyEntry(proxy=item) for item in proxies]
        self.strategy = strategy if strategy in {
            "round_robin", "random", "sticky", "least_used", "least_fail"
        } else "round_robin"
        self.cooldown = max(5.0, float(cooldown))
        self.max_per_proxy = max(0, int(max_per_proxy))
        self.dead_after = max(3, int(dead_after))
        self._index = 0
        self._lock = asyncio.Lock()

    @property
    def size(self) -> int:
        return len(self.entries)

    @property
    def alive_count(self) -> int:
        return sum(1 for entry in self.entries if entry.available)

    def stats(self) -> dict[str, int]:
        now = time.time()
        return {
            "total": len(self.entries),
            "alive": sum(1 for e in self.entries if not e.dead and e.cooldown_until <= now),
            "cooling": sum(1 for e in self.entries if not e.dead and e.cooldown_until > now),
            "dead": sum(1 for e in self.entries if e.dead),
            "in_use": sum(e.in_use for e in self.entries),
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
        deadline = time.time() + max(0.0, timeout)
        while True:
            async with self._lock:
                candidates = self._candidates(combo_key)
                if candidates:
                    entry = candidates[0]
                    entry.in_use += 1
                    return entry.proxy
            if not wait or time.time() >= deadline:
                return None
            if stop_event is not None and stop_event.is_set():
                return None
            await asyncio.sleep(0.25)

    async def release(
        self,
        proxy: Proxy,
        *,
        ok: bool,
        latency_ms: int = 0,
        error: str = "",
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
                entry.cooldown_until = time.time() + self.cooldown
                if entry.fail >= self.dead_after:
                    entry.dead = True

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
