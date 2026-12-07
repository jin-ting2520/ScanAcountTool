from __future__ import annotations

import tempfile
from pathlib import Path

from obpy.settings import AppSettings


def test_settings_roundtrip():
    with tempfile.TemporaryDirectory() as tmp:
        settings_path = Path(tmp) / "settings.json"
        settings = AppSettings(
            db_path=str(Path(tmp) / "results.db"),
            concurrency=37,
            default_proxy_url="http://127.0.0.1:5010/get/",
            remote_proxy_sources=[
                {"url": "http://source.invalid/http", "protocol": "http", "enabled": True},
                {"url": "http://source.invalid/socks5", "protocol": "socks5", "enabled": False},
            ],
        )
        settings.save(settings_path)
        loaded = AppSettings.load(settings_path)
        assert loaded.concurrency == 37
        assert loaded.default_proxy_url == "http://127.0.0.1:5010/get/"
        assert len(loaded.remote_proxy_sources) == 2
        assert loaded.remote_proxy_sources[1]["protocol"] == "socks5"
        assert loaded.remote_proxy_sources[1]["enabled"] is False
        assert loaded.db_path.endswith("results.db")
