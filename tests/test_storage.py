from __future__ import annotations

import tempfile
from pathlib import Path

from obpy.core.models import CheckResult, Combo
from obpy.core.storage import ResultStore


def _result(username: str, status: str, hit: bool = False) -> CheckResult:
    return CheckResult(
        combo=Combo(username, "pw", 1),
        status=status,
        label=status,
        reason=f"reason {status}",
        details={"extracted": {"api_key": "secret", "email": username}},
        proxy="socks5://***",
        elapsed_ms=12,
        config_name="cfg",
        config_sha256="abc",
        run_id="run1",
        hit=hit,
    )


def test_storage_roundtrip_and_export():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "results.db"
        store = ResultStore(db)
        try:
            store.submit(_result("paid@test", "paid", hit=True))
            store.submit(_result("free@test", "free"))
            store.submit(_result("bad@test", "invalid"))
            store.flush()
            assert store.count_results() == 3
            assert store.count_results(status="paid") == 1
            paid = store.query_results(status="paid")[0]
            assert paid["username"] == "paid@test"
            assert paid["hit"] is True
            assert paid["details"]["extracted"]["api_key"] == "***"
            csv_path = Path(tmp) / "out.csv"
            txt_path = Path(tmp) / "paid.txt"
            assert store.export_csv(csv_path) == 3
            assert store.export_txt(txt_path, status="paid") == 1
            assert txt_path.read_text(encoding="utf-8").strip() == "paid@test:pw"
            assert store.delete_rows([paid["id"]]) == 1
            assert store.count_results() == 2
        finally:
            store.close()
        assert db.exists()
