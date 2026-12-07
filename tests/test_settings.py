from __future__ import annotations

import tempfile
from pathlib import Path

from obpy.settings import AppSettings


def test_settings_sidebar_state_roundtrip():
    with tempfile.TemporaryDirectory() as tmp:
        settings_path = Path(tmp) / "settings.json"
        settings = AppSettings(db_path=str(Path(tmp) / "results.db"), sidebar_collapsed=True)
        settings.save(settings_path)
        loaded = AppSettings.load(settings_path)
        assert loaded.sidebar_collapsed is True
        assert loaded.db_path.endswith("results.db")
