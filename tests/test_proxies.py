from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path

import pytest

from obpy.core.http_client import HttpClient, HttpSettings
from obpy.core.models import Proxy
from tests.mock_server import MockWhaleServer
from tests.proxy_servers import HttpProxy, Socks4Proxy, Socks5Proxy


@pytest.mark.parametrize("proxy_factory", [HttpProxy, Socks5Proxy, Socks4Proxy])
def test_proxy_types_transport(proxy_factory):
    old_no_proxy = os.environ.get("NO_PROXY")
    old_no_proxy_lower = os.environ.get("no_proxy")
    os.environ["NO_PROXY"] = "127.0.0.1"
    os.environ["no_proxy"] = "127.0.0.1"
    try:
        with MockWhaleServer() as server:
            with proxy_factory() as proxy_server:
                proxy = Proxy.parse(proxy_server.url)
                assert proxy is not None

                async def main():
                    client = HttpClient(proxy, HttpSettings(timeout=10, verify_tls=False))
                    try:
                        response = await client.request(
                            "GET", server.url + "/pack/info/me?_key=key-paid&pkg=com.bjchuhai"
                        )
                        return response
                    finally:
                        await client.close()

                response = asyncio.run(main())
                assert response.status_code == 200
                assert len(response.text) > 50
    finally:
        if old_no_proxy is None:
            os.environ.pop("NO_PROXY", None)
        else:
            os.environ["NO_PROXY"] = old_no_proxy
        if old_no_proxy_lower is None:
            os.environ.pop("no_proxy", None)
        else:
            os.environ["no_proxy"] = old_no_proxy_lower


def test_proxy_check_helper():
    from obpy.core.http_client import check_proxy

    with MockWhaleServer() as server:
        result = asyncio.run(check_proxy(Proxy.parse("http://127.0.0.1:1"), server.url, timeout=3))
        assert result["ok"] is False
        assert result["error"]
