from __future__ import annotations

import asyncio
import sys

import pytest

from obpy.core.compat import install_asyncio_policy

install_asyncio_policy()


@pytest.fixture(autouse=True)
def _selector_policy_on_windows():
    install_asyncio_policy()
    yield
