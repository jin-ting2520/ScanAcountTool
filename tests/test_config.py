from __future__ import annotations

import pytest

from obpy.core.config import ConfigError, config_from_dict, load_config
from obpy.core.template import EvalError, eval_condition, eval_expr, render_string, render_text


def test_whitewhale_config_loads():
    config = load_config("configs/whitewhale_vpn.yaml")
    assert config.name.startswith("白鲸")
    assert len(config.requests) == 2
    assert config.requests[0].method == "POST"
    assert config.requests[1].method == "GET"
    assert config.hit_statuses == ["paid"]


def test_config_requires_request():
    with pytest.raises(ConfigError):
        config_from_dict({"name": "bad", "requests": []})


def test_template_helpers():
    assert eval_expr("md5('Test123456')", {}) == "126cfbcd4d16ae6d25c9bfcae76d8ee4"
    assert render_text("${urlencode(username)}:${md5(password)}",
                       {"username": "a@b.com", "password": "x"}) == "a%40b.com:9dd4e461268c8034f5c8564e155c67a6"
    assert render_string("https://{host}/login", {"host": "api.example.com"}) == \
        "https://api.example.com/login"
    assert eval_condition("any(p.get('id') == 'pack' and p.get('val') == 'vip' for p in packs)",
                          {"packs": [{"id": "pack", "val": "vip"}]})


def test_template_rejects_private_access():
    with pytest.raises(EvalError):
        eval_expr("().__class__", {})
    with pytest.raises(EvalError):
        eval_expr("__import__('os')", {})


def test_classify_rules():
    config = load_config("configs/whitewhale_vpn.yaml")
    paid_context = {
        "packs": [{"id": "pack", "val": "VIP"}],
        "abstract": "VIP会员", "warning": "", "latest_buy": "", "latest_ticket": 0,
        "nickname": "n", "email": "e", "user_id": 1,
    }
    assert eval_condition(config.classify[0]["if"], paid_context)
    free_context = {**paid_context, "packs": [], "abstract": "免费用户"}
    assert not eval_condition(config.classify[0]["if"], free_context)
