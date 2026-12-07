from __future__ import annotations

import gzip

import pytest

from obpy.core.config import ConfigError, config_from_dict, load_config
from obpy.core.template import (
    USER_AGENTS,
    EvalError,
    eval_condition,
    eval_expr,
    render_string,
    render_text,
)


def test_whitewhale_config_loads():
    config = load_config("configs/whitewhale_vpn.yaml")
    assert config.name.startswith("白鲸")
    assert len(config.requests) == 2
    assert config.requests[0].method == "POST"
    assert config.requests[1].method == "GET"
    assert config.hit_statuses == ["paid"]


def test_laddervpn_config_loads():
    config = load_config("configs/laddervpn_login.yaml")
    assert "LadderVPN" in config.name
    assert len(config.requests) == 2
    assert config.requests[0].method == "POST"
    assert config.output["format"] == "json"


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


def test_template_api_testing_helpers():
    assert len(eval_expr("sha384('x')", {})) == 96
    assert eval_expr("random_ua()", {}) in USER_AGENTS
    assert len(USER_AGENTS) == 20
    assert eval_expr("base64url_decode(base64url_encode('hello'))", {}) == "hello"
    assert eval_expr("crc32('abc')", {}) == 891568578
    assert eval_expr("query_params('a=1&b=2')", {}) == {"a": "1", "b": "2"}
    assert eval_expr("urljoin('https://api.example.com/v1/', '../users')", {}) == \
        "https://api.example.com/users"
    assert eval_expr("regex_all('a1 b2 c3', r'[a-z](\\d)')", {}) == ["1", "2", "3"]
    assert len(eval_expr("hash_hex('x', 'sha3_256')", {})) == 64
    assert len(eval_expr("hmac_hex('key', 'value', 'sha384')", {})) == 96
    assert len(eval_expr("pbkdf2_hmac('password', 'salt', 1000, 'sha256', 16)", {})) == 32
    assert eval_expr("gzip_decompress(data, 'raw', 'text')",
                     {"data": gzip.compress(b"hello")}) == "hello"
    rc4 = eval_expr("rc4_crypt('hello', 'key', 'text', 'hex')", {})
    assert eval_expr("rc4_crypt(cipher, 'key', 'hex', 'text')", {"cipher": rc4}) == "hello"
    ciphertext = eval_expr("triple_des_encrypt('hello', '123456789012345678901234', 'ecb')", {})
    assert eval_expr("triple_des_decrypt(ciphertext, '123456789012345678901234', 'ecb')",
                     {"ciphertext": ciphertext}) == "hello"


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
