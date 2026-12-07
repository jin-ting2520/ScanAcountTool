"""把 asyncio 引擎/检测任务放进 QThread，避免阻塞界面。"""

from __future__ import annotations

import asyncio
import time
import traceback
from typing import Any

from PySide6.QtCore import QThread, Signal

from ..core.config import Config
from ..core.compat import install_asyncio_policy
from ..core.engine import CheckEngine, EngineSettings
from ..core.http_client import HttpClient, check_proxy
from ..core.models import Combo, Proxy
from ..core.proxies import fetch_text_async, parse_proxy_lines
from ..core.runner import ConfigRunner
from ..core.storage import ResultStore


class RunnerThread(QThread):
    result_ready = Signal(dict)
    stats_ready = Signal(dict)
    log_ready = Signal(str)
    run_finished = Signal(dict)
    run_failed = Signal(str)
    run_started = Signal(str)

    def __init__(
        self,
        config: Config,
        combos: list[Combo],
        proxies: list[Proxy],
        settings: EngineSettings,
        storage: ResultStore,
        proxy_api_url: str = "",
        proxy_fetch_each: bool = True,
        proxy_default_scheme: str = "http",
        proxy_sources: list[tuple[str, str]] | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.config = config
        self.combos = combos
        self.proxies = proxies
        self.settings = settings
        self.storage = storage
        self.proxy_api_url = proxy_api_url
        self.proxy_fetch_each = proxy_fetch_each
        self.proxy_default_scheme = proxy_default_scheme
        self.proxy_sources = list(proxy_sources or [])
        self.engine: CheckEngine | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pending_stop = False

    def run(self) -> None:  # noqa: D401
        install_asyncio_policy()
        try:
            self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self._loop)
            self.engine = CheckEngine(
                self.config,
                self.combos,
                self.proxies,
                self.settings,
                storage=self.storage,
                on_result=self.result_ready.emit,
                on_stats=self.stats_ready.emit,
                on_log=self.log_ready.emit,
                on_done=lambda summary: None,
                proxy_api_url=self.proxy_api_url,
                proxy_fetch_each=self.proxy_fetch_each,
                proxy_default_scheme=self.proxy_default_scheme,
                proxy_sources=self.proxy_sources,
            )
            self.run_started.emit(self.engine.run_id)
            if self._pending_stop:
                self._pending_stop = False
                self.engine.request_stop("manual")
            summary = self._loop.run_until_complete(self.engine.run())
            try:
                self.storage.flush(timeout=10.0)
            except Exception:  # noqa: BLE001
                pass
            self.run_finished.emit(summary)
        except Exception as exc:  # noqa: BLE001
            self.run_failed.emit(f"{exc}\n\n{traceback.format_exc(limit=8)}")
        finally:
            if self._loop is not None:
                try:
                    self._loop.close()
                except Exception:  # noqa: BLE001
                    pass
                self._loop = None

    def stop(self) -> None:
        if self.engine is not None and self._loop is not None:
            self._loop.call_soon_threadsafe(self.engine.request_stop, "manual")
        else:
            self._pending_stop = True

    def pause(self) -> None:
        if self.engine is not None and self._loop is not None:
            self._loop.call_soon_threadsafe(self.engine.request_pause)

    def resume(self) -> None:
        if self.engine is not None and self._loop is not None:
            self._loop.call_soon_threadsafe(self.engine.request_resume)


class FetchTextThread(QThread):
    fetched = Signal(str)
    failed = Signal(str)

    def __init__(self, url: str, parent=None):
        super().__init__(parent)
        self.url = url

    def run(self) -> None:
        try:
            text = asyncio.run(fetch_text_async(self.url))
            self.fetched.emit(text)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class ConfigDebugThread(QThread):
    """在后台执行一个 combo，调试可视化配置，不写入结果库。"""

    debug_finished = Signal(object)
    debug_failed = Signal(str)

    def __init__(self, config: Config, combo: Combo,
                 shared_extra: dict[str, Any] | None = None, parent=None):
        super().__init__(parent)
        self.config = config
        self.combo = combo
        self.shared_extra = dict(shared_extra or {})

    async def _run(self) -> Any:
        client = HttpClient(None)
        await client.start()
        try:
            runner = ConfigRunner(self.config)
            shared = runner.init_shared()
            shared.update(self.shared_extra)
            return await runner.run(self.combo, client, shared=shared)
        finally:
            await client.close()

    def run(self) -> None:
        install_asyncio_policy()
        try:
            result = asyncio.run(self._run())
            self.debug_finished.emit(result)
        except Exception as exc:  # noqa: BLE001
            import traceback

            self.debug_failed.emit(f"{exc}\n\n{traceback.format_exc(limit=8)}")


class RemoteSourcesThread(QThread):
    """按行抓取多个远程代理源，并按每行协议解析无 scheme 的 ip:port。"""

    source_done = Signal(int, str, int, int)  # row, error, parsed, invalid
    completed = Signal(object)  # list[Proxy]

    def __init__(self, sources: list[tuple[int, str, str]], parent=None):
        super().__init__(parent)
        self.sources = sources

    def run(self) -> None:
        imported: list[Proxy] = []
        for row, url, protocol in self.sources:
            try:
                text = asyncio.run(fetch_text_async(url, timeout=25.0))
                result = parse_proxy_lines(text, default_scheme=protocol)
                imported.extend(result.proxies)
                self.source_done.emit(row, "", len(result.proxies), len(result.errors))
            except Exception as exc:  # noqa: BLE001
                self.source_done.emit(row, str(exc), 0, 0)
        self.completed.emit(imported)


class ProxyCheckThread(QThread):
    checked = Signal(object, dict)  # 兼容单条消费者；主界面优先使用 checked_batch
    checked_batch = Signal(list)  # [(Proxy, result), ...]
    check_finished = Signal(int, int)
    check_failed = Signal(str)

    def __init__(self, proxies: list[Proxy], check_url: str, timeout: float = 15.0,
                 concurrency: int = 20, parent=None):
        super().__init__(parent)
        self.proxies = list(proxies)
        self.check_url = check_url
        self.timeout = timeout
        self.concurrency = max(1, int(concurrency))
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        async def main() -> None:
            semaphore = asyncio.Semaphore(self.concurrency)
            ok_count = 0
            batch: list[tuple[Proxy, dict]] = []
            last_flush = time.monotonic()

            def flush() -> None:
                nonlocal batch, last_flush
                if batch:
                    self.checked_batch.emit(batch)
                    batch = []
                last_flush = time.monotonic()

            async def one(proxy: Proxy) -> None:
                nonlocal ok_count, batch, last_flush
                if self._cancel:
                    return
                async with semaphore:
                    if self._cancel:
                        return
                    result = await check_proxy(proxy, self.check_url, self.timeout)
                    if result.get("ok"):
                        ok_count += 1
                    batch.append((proxy, result))
                    if len(batch) >= 50 or time.monotonic() - last_flush >= 0.1:
                        flush()

            try:
                await asyncio.gather(*(one(proxy) for proxy in self.proxies))
                flush()
                self.check_finished.emit(ok_count, len(self.proxies))
            except Exception as exc:  # noqa: BLE001
                self.check_failed.emit(str(exc))

        try:
            asyncio.run(main())
        except Exception as exc:  # noqa: BLE001
            self.check_failed.emit(str(exc))
