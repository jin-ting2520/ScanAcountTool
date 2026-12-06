"""SQLite 结果库（后台线程批量写入，WAL 模式）。"""

from __future__ import annotations

import csv
import json
from contextlib import closing
import queue
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable

from .models import CheckResult
from .util import iso_now, json_safe, sanitize_text

_SCHEMA = """
CREATE TABLE IF NOT EXISTS results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    config_name TEXT NOT NULL DEFAULT '',
    config_sha256 TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL,
    password TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    details_json TEXT NOT NULL DEFAULT '{}',
    requests_json TEXT NOT NULL DEFAULT '[]',
    proxy TEXT NOT NULL DEFAULT '',
    elapsed_ms INTEGER NOT NULL DEFAULT 0,
    error TEXT NOT NULL DEFAULT '',
    error_kind TEXT NOT NULL DEFAULT '',
    hit INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE(run_id, username, password)
);
CREATE INDEX IF NOT EXISTS idx_results_status ON results(status);
CREATE INDEX IF NOT EXISTS idx_results_config ON results(config_name);
CREATE INDEX IF NOT EXISTS idx_results_created ON results(created_at);
CREATE INDEX IF NOT EXISTS idx_results_user ON results(username);

CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    config_name TEXT NOT NULL DEFAULT '',
    config_sha256 TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL DEFAULT '',
    total INTEGER NOT NULL DEFAULT 0,
    paid INTEGER NOT NULL DEFAULT 0,
    free INTEGER NOT NULL DEFAULT 0,
    invalid INTEGER NOT NULL DEFAULT 0,
    error INTEGER NOT NULL DEFAULT 0,
    settings_json TEXT NOT NULL DEFAULT '{}'
);
"""

_SECRET_KEYS = {
    "password", "passwd", "pwd", "api_key", "_key", "token", "access_token",
    "refresh_token", "authorization", "secret", "cookie", "session",
}


def _sanitize_details(value: Any) -> Any:
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if str(key).lower() in _SECRET_KEYS:
                result[key] = "***"
            else:
                result[key] = _sanitize_details(item)
        return result
    if isinstance(value, list):
        return [_sanitize_details(item) for item in value]
    return value


class ResultStore:
    def __init__(self, db_path: str | Path, batch_size: int = 50, flush_interval: float = 0.5):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.batch_size = max(1, int(batch_size))
        self.flush_interval = max(0.05, float(flush_interval))
        self._queue: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._last_error = ""
        self._written = 0
        self._init_schema()
        self._start_worker()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.db_path), timeout=30.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    def _init_schema(self) -> None:
        with closing(self._connect()) as connection:
            connection.executescript(_SCHEMA)
            connection.commit()

    def _start_worker(self) -> None:
        self._thread = threading.Thread(target=self._writer_loop, name="obpy-result-writer", daemon=True)
        self._thread.start()

    def _writer_loop(self) -> None:
        connection: sqlite3.Connection | None = None
        try:
            connection = self._connect()
            while not self._stop.is_set():
                try:
                    first = self._queue.get(timeout=self.flush_interval)
                except queue.Empty:
                    continue
                if first is None:
                    self._queue.task_done()
                    break
                batch = [first]
                while len(batch) < self.batch_size:
                    try:
                        item = self._queue.get_nowait()
                    except queue.Empty:
                        break
                    if item is None:
                        self._stop.set()
                        self._queue.task_done()
                        break
                    batch.append(item)
                self._write_batch(connection, batch)
                for _ in batch:
                    self._queue.task_done()
        except Exception as exc:  # noqa: BLE001
            self._last_error = str(exc)
        finally:
            if connection is not None:
                connection.commit()
                connection.close()

    def _write_batch(self, connection: sqlite3.Connection, batch: list[dict[str, Any]]) -> None:
        if not batch:
            return
        connection.executemany(
            """
            INSERT OR IGNORE INTO results
            (run_id, config_name, config_sha256, username, password, status, label, reason,
             details_json, requests_json, proxy, elapsed_ms, error, error_kind, hit, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    row["run_id"], row["config_name"], row["config_sha256"], row["username"],
                    row["password"], row["status"], row["label"], row["reason"],
                    row["details_json"], row["requests_json"], row["proxy"], row["elapsed_ms"],
                    row["error"], row["error_kind"], 1 if row["hit"] else 0, row["created_at"],
                )
                for row in batch
            ],
        )
        connection.commit()
        self._written += len(batch)

    def submit(self, result: CheckResult) -> None:
        details = _sanitize_details(json_safe(result.details))
        row = {
            "run_id": result.run_id or "adhoc",
            "config_name": result.config_name,
            "config_sha256": result.config_sha256,
            "username": result.combo.username,
            "password": result.combo.password,
            "status": result.status,
            "label": result.label,
            "reason": sanitize_text(result.reason, 1000),
            "details_json": json.dumps(details, ensure_ascii=False),
            "requests_json": json.dumps([trace.to_dict() for trace in result.requests], ensure_ascii=False),
            "proxy": result.proxy,
            "elapsed_ms": int(result.elapsed_ms),
            "error": sanitize_text(result.error, 1000),
            "error_kind": result.error_kind,
            "hit": bool(result.hit),
            "created_at": iso_now(),
        }
        self._queue.put(row)

    def record_run_start(self, run_id: str, config_name: str, config_sha256: str,
                         total: int, settings: dict[str, Any]) -> None:
        with closing(self._connect()) as connection:
            connection.execute(
                "INSERT OR REPLACE INTO runs (id, config_name, config_sha256, started_at, total, settings_json) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (run_id, config_name, config_sha256, iso_now(), total,
                 json.dumps(json_safe(settings), ensure_ascii=False)),
            )
            connection.commit()

    def record_run_end(self, run_id: str, stats: dict[str, Any]) -> None:
        try:
            with closing(self._connect()) as connection:
                connection.execute(
                    "UPDATE runs SET finished_at=?, paid=?, free=?, invalid=?, error=? WHERE id=?",
                    (iso_now(), int(stats.get("paid", 0)), int(stats.get("free", 0)),
                     int(stats.get("invalid", 0)), int(stats.get("error", 0)), run_id),
                )
                connection.commit()
        except sqlite3.Error:
            pass

    def flush(self, timeout: float = 10.0) -> None:
        deadline = time.time() + timeout
        while self._queue.unfinished_tasks and time.time() < deadline:
            time.sleep(0.05)

    def close(self) -> None:
        self.flush(timeout=5.0)
        self._stop.set()
        self._queue.put(None)
        if self._thread is not None:
            self._thread.join(timeout=8.0)

    @property
    def written(self) -> int:
        return self._written

    @property
    def last_error(self) -> str:
        return self._last_error

    # ---------- 查询 ----------

    def _build_where(self, status: str = "all", search: str = "", config_name: str = "") -> tuple[str, list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if status and status != "all":
            if status == "valid":
                clauses.append("status IN ('paid','free','valid')")
            elif status == "hit":
                clauses.append("hit=1")
            elif status == "failed":
                clauses.append("status IN ('invalid','error','retry')")
            else:
                clauses.append("status=?")
                params.append(status)
        if config_name:
            clauses.append("config_name=?")
            params.append(config_name)
        if search:
            clauses.append("(username LIKE ? OR reason LIKE ? OR label LIKE ?)")
            needle = f"%{search}%"
            params.extend([needle, needle, needle])
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        return where, params

    def query_results(
        self,
        *,
        status: str = "all",
        search: str = "",
        config_name: str = "",
        limit: int = 1000,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        where, params = self._build_where(status, search, config_name)
        sql = (
            "SELECT id, run_id, config_name, username, password, status, label, reason, "
            "details_json, requests_json, proxy, elapsed_ms, error, error_kind, hit, created_at "
            "FROM results" + where + " ORDER BY id DESC LIMIT ? OFFSET ?"
        )
        params.extend([max(1, int(limit)), max(0, int(offset))])
        with closing(self._connect()) as connection:
            rows = connection.execute(sql, params).fetchall()
        return [_row_to_dict(row) for row in rows]

    def count_results(self, *, status: str = "all", search: str = "", config_name: str = "") -> int:
        where, params = self._build_where(status, search, config_name)
        with closing(self._connect()) as connection:
            row = connection.execute("SELECT COUNT(*) AS n FROM results" + where, params).fetchone()
        return int(row["n"] if row else 0)

    def status_counts(self, config_name: str = "") -> dict[str, int]:
        where = " WHERE config_name=?" if config_name else ""
        params = [config_name] if config_name else []
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT status, COUNT(*) AS n FROM results" + where + " GROUP BY status", params
            ).fetchall()
        counts = {row["status"]: int(row["n"]) for row in rows}
        counts["all"] = sum(counts.values())
        return counts

    def runs(self, limit: int = 50) -> list[dict[str, Any]]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (max(1, int(limit)),)
            ).fetchall()
        return [dict(row) for row in rows]

    def export_csv(self, path: str | Path, *, status: str = "all", search: str = "",
                   config_name: str = "", include_details: bool = True) -> int:
        rows = self.query_results(status=status, search=search, config_name=config_name, limit=1_000_000)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            header = ["config", "username", "password", "status", "label", "reason", "proxy",
                      "elapsed_ms", "created_at", "run_id"]
            if include_details:
                header.append("details")
            writer.writerow(header)
            for row in rows:
                values = [row["config_name"], row["username"], row["password"], row["status"],
                          row["label"], row["reason"], row["proxy"], row["elapsed_ms"],
                          row["created_at"], row["run_id"]]
                if include_details:
                    values.append(json.dumps(row["details"], ensure_ascii=False))
                writer.writerow(values)
        return len(rows)

    def export_txt(self, path: str | Path, *, status: str = "paid", search: str = "",
                   config_name: str = "") -> int:
        rows = self.query_results(status=status, search=search, config_name=config_name, limit=1_000_000)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(f"{row['username']}:{row['password']}\n")
        return len(rows)

    def clear_results(self, config_name: str = "") -> int:
        with closing(self._connect()) as connection:
            if config_name:
                cursor = connection.execute("DELETE FROM results WHERE config_name=?", (config_name,))
            else:
                cursor = connection.execute("DELETE FROM results")
            connection.commit()
            return cursor.rowcount

    def delete_rows(self, ids: Iterable[int]) -> int:
        ids = [int(item) for item in ids]
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        with closing(self._connect()) as connection:
            cursor = connection.execute(f"DELETE FROM results WHERE id IN ({placeholders})", ids)
            connection.commit()
            return cursor.rowcount

    def db_size(self) -> int:
        try:
            return self.db_path.stat().st_size
        except OSError:
            return 0


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    try:
        item["details"] = json.loads(item.pop("details_json") or "{}")
    except (TypeError, ValueError):
        item["details"] = {}
    try:
        item["requests"] = json.loads(item.pop("requests_json") or "[]")
    except (TypeError, ValueError):
        item["requests"] = []
    item["hit"] = bool(item.get("hit"))
    return item
