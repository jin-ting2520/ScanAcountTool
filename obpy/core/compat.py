"""平台兼容设置。"""

from __future__ import annotations

import asyncio
import sys


def install_asyncio_policy() -> None:
    """Windows 上 curl_cffi/Selector 在 Proactor 事件循环里需要额外线程，改用 Selector 更稳。"""
    if sys.platform == "win32":
        policy = getattr(asyncio, "WindowsSelectorEventLoopPolicy", None)
        if policy is not None:
            asyncio.set_event_loop_policy(policy())
