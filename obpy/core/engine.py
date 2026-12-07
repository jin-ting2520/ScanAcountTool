"""并发调度引擎：combo 队列、代理轮换、速率限制、统计与落库。"""

from __future__ import annotations

import asyncio
import random
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from .config import Config
from .http_client import HttpClient, HttpSettings
from .models import CheckResult, Combo, Proxy, RequestTrace, RunStats
from .proxies import ProxyPool, fetch_proxies_from_url
from .runner import ConfigRunner
from .storage import ResultStore
from .util import human_duration, iso_now

ResultCallback = Callable[[dict[str, Any]], None]
StatsCallback = Callable[[dict[str, Any]], None]
LogCallback = Callable[[str], None]
DoneCallback = Callable[[dict[str, Any]], None]


class EngineError(RuntimeError):
    pass


@dataclass
class EngineSettings:
    concurrency: int = 20
    use_proxy: bool = False
    proxy_strategy: str = "round_robin"
    max_per_proxy: int = 3
    proxy_cooldown: float = 60.0
    retries: int = 1
    retry_delay: float = 1.0
    rate_limit: float = 0.0
    delay_min: float = 0.0
    delay_max: float = 0.0
    stop_on_hit: bool = False
    save_invalid: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "concurrency": self.concurrency,
            "use_proxy": self.use_proxy,
            "proxy_strategy": self.proxy_strategy,
            "max_per_proxy": self.max_per_proxy,
            "proxy_cooldown": self.proxy_cooldown,
            "retries": self.retries,
            "retry_delay": self.retry_delay,
            "rate_limit": self.rate_limit,
            "delay_min": self.delay_min,
            "delay_max": self.delay_max,
            "stop_on_hit": self.stop_on_hit,
            "save_invalid": self.save_invalid,
        }


class RateLimiter:
    """全局请求速率限制（每秒请求数），0 表示不限制。"""

    def __init__(self, requests_per_second: float = 0.0):
        self.rate = max(0.0, float(requests_per_second))
        self._lock = asyncio.Lock()
        self._next = 0.0

    async def wait(self) -> None:
        if self.rate <= 0:
            return
        async with self._lock:
            now = time.monotonic()
            if self._next < now:
                self._next = now
            delay = self._next - now
            self._next += 1.0 / self.rate
        if delay > 0:
            await asyncio.sleep(delay)


class CheckEngine:
    def __init__(
        self,
        config: Config,
        combos: list[Combo],
        proxies: list[Proxy] | None = None,
        settings: EngineSettings | None = None,
        *,
        storage: ResultStore | None = None,
        on_result: ResultCallback | None = None,
        on_stats: StatsCallback | None = None,
        on_log: LogCallback | None = None,
        on_done: DoneCallback | None = None,
        proxy_api_url: str = "",
        proxy_fetch_each: bool = True,
        proxy_default_scheme: str = "http",
        proxy_sources: list[tuple[str, str]] | None = None,
    ) -> None:
        self.config = config
        self.combos = list(combos)
        self.proxies = list(proxies or [])
        self.settings = settings or EngineSettings()
        self.storage = storage
        self.on_result = on_result
        self.on_stats = on_stats
        self.on_log = on_log
        self.on_done = on_done
        self.proxy_api_url = proxy_api_url
        self.proxy_default_scheme = proxy_default_scheme
        self.proxy_sources = list(proxy_sources or [])
        if proxy_api_url and not self.proxy_sources:
            self.proxy_sources = [(proxy_api_url, proxy_default_scheme)]

        self.run_id = uuid.uuid4().hex
        self.runner = ConfigRunner(config)
        self.stats = RunStats(total=len(self.combos))
        fetcher = None
        if self.proxy_sources:
            async def _fetch() -> list[Proxy]:
                collected: list[Proxy] = []
                for source_url, scheme in self.proxy_sources:
                    try:
                        collected.extend(
                            await fetch_proxies_from_url(
                                source_url, default_scheme=scheme
                            )
                        )
                    except Exception:  # noqa: BLE001
                        continue
                return collected

            fetcher = _fetch
        self.pool = ProxyPool(
            self.proxies,
            strategy=self.settings.proxy_strategy,
            cooldown=self.settings.proxy_cooldown,
            max_per_proxy=self.settings.max_per_proxy,
            fetcher=fetcher,
            fetch_each=proxy_fetch_each,
        )
        self._stop_event: asyncio.Event | None = None
        self._pause_event: asyncio.Event | None = None
        self._worker_tasks: list[asyncio.Task[Any]] = []
        self._dead_proxy_keys: set[tuple[str, str, int, str, str]] = set()
        self._stop_reason = ""
        self._running = False
        self._finished = False
        self._started_monotonic = 0.0

    def _proxy_start_label(self) -> str:
        if not self.settings.use_proxy:
            return "，直连"
        parts: list[str] = []
        if self.proxies:
            parts.append(f"代理 {len(self.proxies)} 个")
        if self.proxy_sources:
            parts.append(f"代理源 {len(self.proxy_sources)} 个（按需获取）")
        return "，" + " + ".join(parts) if parts else "，代理 0"

    # ---------- 生命周期控制（可从其他线程经 loop.call_soon_threadsafe 调用） ----------

    def request_stop(self, reason: str = "manual") -> None:
        self._stop_reason = reason
        if self._stop_event is not None:
            self._stop_event.set()
        if self._pause_event is not None:
            self._pause_event.set()
        # 立即取消 worker，避免停止按钮被 20 秒网络超时拖住。
        for task in self._worker_tasks:
            if not task.done():
                task.cancel()

    def request_pause(self) -> None:
        if self._pause_event is not None:
            self._pause_event.clear()
        self._log("已暂停（当前进行中的请求会完成）")

    def request_resume(self) -> None:
        if self._pause_event is not None:
            self._pause_event.set()
        self._log("已继续")

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_paused(self) -> bool:
        return self._pause_event is not None and not self._pause_event.is_set()

    # ---------- 主流程 ----------

    async def run(self) -> dict[str, Any]:
        if not self.combos:            raise EngineError("没有可检测的账号")
        if self.settings.use_proxy and not self.proxies and not self.proxy_sources:
            raise EngineError("已启用代理，但代理列表和代理 URL 都为空")

        self._running = True
        self._started_monotonic = time.monotonic()
        self._stop_event = asyncio.Event()
        if self._stop_reason:
            self._stop_event.set()
        self._pause_event = asyncio.Event()
        self._pause_event.set()
        self.stats.started_at = time.time()

        self._log(f"开始运行：配置「{self.config.name}」，账号 {len(self.combos)}，并发 {self.settings.concurrency}"
                  + self._proxy_start_label())
        if self.storage:
            try:
                self.storage.record_run_start(self.run_id, self.config.name, self.config.sha256,
                                              len(self.combos), self.settings.to_dict())
            except Exception as exc:  # noqa: BLE001
                self._log(f"写入运行记录失败: {exc}")

        shared = self.runner.init_shared(self.run_id)
        limiter = RateLimiter(self.settings.rate_limit)
        queue: asyncio.Queue[Combo | None] = asyncio.Queue()
        for combo in self.combos:
            queue.put_nowait(combo)
        worker_count = max(1, min(int(self.settings.concurrency), len(self.combos)))
        for _ in range(worker_count):
            queue.put_nowait(None)

        workers = [
            asyncio.create_task(self._worker(index, queue, shared, limiter), name=f"obpy-worker-{index}")
            for index in range(worker_count)
        ]
        self._worker_tasks = workers
        monitor = asyncio.create_task(self._monitor(), name="obpy-stats")

        try:
            await asyncio.gather(*workers, return_exceptions=True)
        except asyncio.CancelledError:
            self.request_stop("cancelled")
        finally:
            self._worker_tasks = []
            monitor.cancel()
            try:
                await monitor
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self.stats.finished_at = time.time()
            self._running = False
            self._finished = True
            self._emit_stats()
            if self.storage:
                try:
                    self.storage.record_run_end(self.run_id, self.stats.as_dict())
                except Exception:  # noqa: BLE001
                    pass
            summary = self.summary()
            self._log(f"运行结束：完成 {summary['done']}/{summary['total']}，付费 {summary['paid']}，"
                      f"免费 {summary['free']}，无效 {summary['invalid']}，错误 {summary['error']}，"
                      f"耗时 {human_duration(summary['elapsed'])}")
            self._safe(self.on_done, summary)
        return self.summary()

    async def _worker(self, index: int, queue: asyncio.Queue[Combo | None],
                      shared: dict[str, Any], limiter: RateLimiter) -> None:
        client: HttpClient | None = None
        current_proxy_key: tuple[str, str, int, str, str] | None = None
        try:
            while True:
                if self._stop_event is not None and self._stop_event.is_set():
                    break
                await self._wait_if_paused()
                if self._stop_event is not None and self._stop_event.is_set():
                    break
                combo = await queue.get()
                if combo is None:
                    break
                if self._stop_event is not None and self._stop_event.is_set():
                    break
                try:
                    result, used_proxy = await self._check_combo(combo, shared, limiter,
                                                                 client, current_proxy_key)
                    if used_proxy is not None:
                        new_key = used_proxy.key
                        if current_proxy_key != new_key:
                            if client is not None:
                                await client.close()
                            client = None
                            current_proxy_key = new_key
                    if client is None:
                        client = HttpClient(used_proxy, self._http_settings())
                        await client.start()
                    # 注意：_check_combo 内部会创建临时 client 的情况由下方处理
                    self._record_result(result)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    result = CheckResult(
                        combo=combo,
                        status="error",
                        label="引擎异常",
                        reason=str(exc),
                        error=str(exc),
                        error_kind="engine",
                        config_name=self.config.name,
                        config_sha256=self.config.sha256,
                        run_id=self.run_id,
                    )
                    self._record_result(result)
                finally:
                    queue.task_done()
                if self.settings.delay_max > 0 or self.settings.delay_min > 0:
                    low = min(self.settings.delay_min, self.settings.delay_max)
                    high = max(self.settings.delay_min, self.settings.delay_max)
                    await asyncio.sleep(random.uniform(low, high))
                if self.settings.stop_on_hit and self.stats.paid > 0:
                    self.request_stop("hit")
                    break
        finally:
            if client is not None:
                await client.close()

    async def _check_combo(
        self,
        combo: Combo,
        shared: dict[str, Any],
        limiter: RateLimiter,
        client: HttpClient | None,
        current_proxy_key: tuple[str, str, int, str, str] | None,
    ) -> tuple[CheckResult, Proxy | None]:
        """在一个 combo 上执行配置；返回 (结果, 使用的代理)。"""
        attempts = max(0, int(self.settings.retries)) + 1
        last_result: CheckResult | None = None
        proxy: Proxy | None = None
        proxy_acquired = False
        temp_client = client

        try:
            for attempt in range(attempts):
                if self._stop_event is not None and self._stop_event.is_set():
                    break
                if self.settings.use_proxy:
                    proxy = await self.pool.acquire(
                        combo.username,
                        stop_event=self._stop_event,
                        timeout=max(5.0, self.settings.proxy_cooldown),
                    )
                    if proxy is None:
                        if self._stop_event is not None and self._stop_event.is_set():
                            break
                        reason = "所有代理都在冷却或不可用"
                        if self.pool.last_fetch_error:
                            reason += f"；代理源错误：{self.pool.last_fetch_error}"
                        last_result = self._make_result(combo, "retry", "无可用代理",
                                                        reason, proxy=None,
                                                        error_kind="proxy")
                        continue
                    proxy_acquired = True
                    if temp_client is None or current_proxy_key != proxy.key:
                        if temp_client is not None and temp_client is not client:
                            await temp_client.close()
                        temp_client = HttpClient(proxy, self._http_settings())
                        await temp_client.start()
                else:
                    proxy = None
                    if temp_client is None:
                        temp_client = HttpClient(None, self._http_settings())
                        await temp_client.start()

                await temp_client.clear_cookies()
                result = await self.runner.run(
                    combo,
                    temp_client,
                    proxy,
                    shared=shared,
                    run_id=self.run_id,
                    rate_limiter=limiter,
                )
                last_result = result

                if proxy is not None:
                    latency = result.requests[-1].elapsed_ms if result.requests else 0
                    ok = result.status not in ("retry",) and result.error_kind not in (
                        "network", "proxy", "timeout"
                    )
                    fatal = result.error_kind in ("proxy", "timeout")
                    if fatal and proxy.key not in self._dead_proxy_keys:
                        self._dead_proxy_keys.add(proxy.key)
                        self._log(
                            f"[代理淘汰] {proxy.masked} | "
                            f"{result.error_kind or 'proxy'} | {result.error[:120]}"
                        )
                    await self.pool.release(proxy, ok=ok, latency_ms=latency,
                                            error=result.error, fatal=fatal)
                    proxy_acquired = False

                if result.status == "retry" and attempt < attempts - 1:
                    await asyncio.sleep(max(0.0, self.settings.retry_delay) * (attempt + 1))
                    continue
                return result, proxy
            if last_result is None:
                last_result = self._make_result(combo, "error", "已停止", "运行被手动停止", proxy=proxy)
            return last_result, proxy
        finally:
            if proxy is not None and proxy_acquired:
                await self.pool.release(proxy, ok=False, error="aborted")
            if temp_client is not None and temp_client is not client:
                await temp_client.close()

    def _record_result(self, result: CheckResult) -> None:
        self.stats.add(result)
        self.stats.requests += len(result.requests)
        self.stats.finished_at = 0.0
        if self.storage:
            should_save = result.status in ("paid", "free", "valid") or (
                self.settings.save_invalid and result.status in ("invalid", "error")
            )
            if should_save:
                try:
                    self.storage.submit(result)
                except Exception as exc:  # noqa: BLE001
                    self._log(f"结果入库失败: {exc}")
        self._safe(self.on_result, result.to_dict())
        self._log(result.display_line())

    async def _monitor(self) -> None:
        while True:
            await asyncio.sleep(0.5)
            self._emit_stats()

    async def _wait_if_paused(self) -> None:
        if self._pause_event is None:
            return
        while not self._pause_event.is_set():
            if self._stop_event is not None and self._stop_event.is_set():
                return
            await asyncio.sleep(0.2)

    def _http_settings(self) -> HttpSettings:
        defaults = self.config.request_defaults
        total_timeout = float(defaults.get("timeout", 20))
        connect_timeout = float(defaults.get("connect_timeout", 6.0) or 6.0)
        return HttpSettings(
            timeout=total_timeout,
            connect_timeout=min(connect_timeout, total_timeout),
            verify_tls=bool(defaults.get("verify_tls", True)),
            follow_redirects=bool(defaults.get("follow_redirects", True)),
            impersonate=(str(defaults["impersonate"]) if defaults.get("impersonate") else None),
            http_version=(str(defaults["http_version"]) if defaults.get("http_version") else None),
        )

    def _make_result(self, combo: Combo, status: str, label: str, reason: str,
                     proxy: Proxy | None, error_kind: str = "") -> CheckResult:
        return CheckResult(
            combo=combo,
            status=status,
            label=label,
            reason=reason,
            proxy=proxy.masked if proxy else "",
            config_name=self.config.name,
            config_sha256=self.config.sha256,
            run_id=self.run_id,
            error_kind=error_kind,
        )

    def _emit_stats(self) -> None:
        data = self.stats.as_dict()
        if self.settings.use_proxy:
            data["proxy_stats"] = self.pool.stats()
        self._safe(self.on_stats, data)

    def summary(self) -> dict[str, Any]:
        data = self.stats.as_dict()
        data.update({
            "run_id": self.run_id,
            "config": self.config.name,
            "stopped": self._stop_reason,
            "db_written": self.storage.written if self.storage else 0,
            "proxy_stats": self.pool.stats() if self.settings.use_proxy else {},
        })
        return data

    def _log(self, message: str) -> None:
        if self.on_log:
            self._safe(self.on_log, message)

    @staticmethod
    def _safe(callback: Callable[..., Any] | None, *args: Any) -> None:
        if callback is None:
            return
        try:
            callback(*args)
        except Exception:  # noqa: BLE001
            pass
