from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import pytest

from obpy.core.config import config_from_dict
from obpy.core.engine import CheckEngine, EngineSettings
from obpy.core.http_client import HttpClient
from obpy.core.models import Combo
from obpy.core.runner import ConfigRunner
from obpy.core.storage import ResultStore
from tests.mock_server import MockWhaleServer


@pytest.fixture()
def whale_config():
    with MockWhaleServer() as server:
        raw = {
            "schema": "obpy/v1",
            "name": "Mock VPN 检测",
            "hit_statuses": ["paid"],
            "default_result": "invalid",
            "shared_variables": {"host": server.url},
            "requests": [
                {
                    "id": "login",
                    "method": "POST",
                    "url": "${host}/account/login?pkg=test",
                    "body": "account=${urlencode(username)}&passwd=${md5(password)}",
                    "body_type": "form",
                    "decode": [
                        {"type": "des", "mode": "decrypt", "cipher": "ecb",
                         "key": "google.c", "padding": "pkcs5", "input": "hex", "output": "text"},
                        {"type": "json"},
                    ],
                    "extract": {
                        "login_status": "status",
                        "login_msg": "result.msg",
                        "api_key": "result._key",
                        "email": "result.user.email",
                        "nickname": "result.user.nick",
                    },
                    "checks": [{
                        "if": "login_status != 1 or not api_key",
                        "result": "invalid", "label": "登录失败",
                        "reason": "${login_msg}", "stop": True,
                    }],
                },
                {
                    "id": "profile",
                    "method": "GET",
                    "url": "${host}/pack/info/me?_key=${urlencode(api_key)}",
                    "decode": [
                        {"type": "des", "mode": "decrypt", "cipher": "ecb",
                         "key": "google.c", "padding": "pkcs5", "input": "hex", "output": "text"},
                        {"type": "json"},
                    ],
                    "extract": {
                        "packs": "result.myPack",
                        "abstract": "result.abstractInfo",
                    },
                },
            ],
            "classify": [
                {
                    "if": "any(isinstance(p, dict) and str(p.get('id', '')).strip().lower() == 'pack' and str(p.get('val', '')).strip().lower() == 'vip' for p in (packs or []))",
                    "result": "paid", "label": "有效付费",
                },
                {"result": "free", "label": "免费无效"},
            ],
        }
        yield config_from_dict(raw), server


def _run(config, user: str, password: str):
    async def main():
        runner = ConfigRunner(config)
        shared = runner.init_shared("test-run")
        client = HttpClient(None)
        try:
            return await runner.run(Combo(user, password), client, None,
                                    shared=shared, run_id="test-run")
        finally:
            await client.close()

    return asyncio.run(main())


def test_paid_account(whale_config):
    config, _ = whale_config
    result = _run(config, "paid@test", "paidpass")
    assert result.status == "paid"
    assert result.label == "有效付费"
    assert result.hit is True
    assert len(result.requests) == 2
    assert result.details["extracted"]["abstract"] == "VIP会员 30 天"


def test_free_account(whale_config):
    config, _ = whale_config
    result = _run(config, "free@test", "freepass")
    assert result.status == "free"
    assert result.label == "免费无效"
    assert result.hit is False


def test_custom_json_and_text_output(whale_config):
    config, _ = whale_config
    config.output = {"format": "json", "fields": ["email", "nickname", "abstract"]}
    result = _run(config, "paid@test", "paidpass")
    output = result.details["output"]
    assert output["email"] == "paid@test"
    assert output["nickname"] == "paid"
    assert output["abstract"] == "VIP会员 30 天"

    config.output = {"format": "text", "template": "${email} | ${abstract}"}
    result = _run(config, "free@test", "freepass")
    assert result.details["output"] == "free@test | 免费用户"

    with tempfile.TemporaryDirectory() as tmp:
        store = ResultStore(Path(tmp) / "output.db")
        try:
            store.submit(result)
            store.flush()
            saved = store.query_results(limit=1)[0]
            assert saved["details"]["output"] == "free@test | 免费用户"
        finally:
            store.close()


def test_invalid_account(whale_config):
    config, _ = whale_config
    result = _run(config, "bad@test", "wrong")
    assert result.status == "invalid"
    assert "账号或密码错误" in result.reason
    assert len(result.requests) == 1


def test_engine_concurrency_and_storage(whale_config):
    config, _ = whale_config
    combos = []
    for index in range(45):
        if index % 3 == 0:
            combos.append(Combo(f"paid{index}@test", "paidpass", index))
        elif index % 3 == 1:
            combos.append(Combo(f"free{index}@test", "freepass", index))
        else:
            combos.append(Combo(f"bad{index}@test", "nope", index))
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "results.db"
        store = ResultStore(db_path)
        try:
            engine = CheckEngine(
                config, combos, [], EngineSettings(concurrency=15, use_proxy=False, retries=0),
                storage=store,
                on_result=lambda item: None,
                on_stats=lambda stats: None,
                on_log=lambda message: None,
            )
            summary = asyncio.run(engine.run())
            store.flush()
            assert summary["done"] == 45
            assert summary["paid"] == 15
            assert summary["free"] == 15
            assert summary["invalid"] == 15
            assert store.count_results(status="paid") == 15
            assert store.count_results(status="free") == 15
            assert store.count_results(status="invalid") == 0  # 默认只保存有效登录
            paid = store.query_results(status="paid", limit=1)[0]
            assert paid["details"]["extracted"]["api_key"] == "***"
        finally:
            store.close()
        assert db_path.exists()
