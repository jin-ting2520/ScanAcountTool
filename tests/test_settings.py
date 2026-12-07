from __future__ import annotations

import tempfile
from pathlib import Path

from obpy.settings import AppSettings


def test_settings_roundtrip():
    with tempfile.TemporaryDirectory() as tmp:
        settings_path = Path(tmp) / "settings.json"
        settings = AppSettings(db_path=str(Path(tmp) / "results.db"), concurrency=37,
                               default_proxy_url="http://127.0.0.1:5010/get/")
        settings.save(settings_path)
        loaded = AppSettings.load(settings_path)
        assert loaded.concurrency == 37
        assert loaded.default_proxy_url == "http://127.0.0.1:5010/get/"
        assert loaded.db_path.endswith("results.db")
