from __future__ import annotations

import asyncio
import hashlib

import pytest

from obpy.core import crypto
from obpy.core.checkpoints import CheckpointStore, checkpoint_key, combo_hash
from obpy.core.models import CheckResult, Combo, Proxy, RunStats
from obpy.core.proxies import ProxyPool, parse_proxy_lines
from obpy.core.transforms import apply_chain


def test_des_nist_vector():
    key = bytes.fromhex("133457799BBCDFF1")
    ciphertext = bytes.fromhex("85E813540F0AB405")
    plain = crypto.des_crypt(ciphertext, key, mode="ecb", decrypt=True, padding="none")
    assert plain.hex().upper() == "0123456789ABCDEF"


def test_aes_cbc_roundtrip():
    key = b"0123456789abcdef"
    plain = "hello-白鲸".encode()
    encrypted = crypto.aes_crypt(plain, key, mode="cbc", iv=b"0123456789abcdef", decrypt=False)
    decrypted = crypto.aes_crypt(encrypted, key, mode="cbc", iv=b"0123456789abcdef", decrypt=True)
    assert decrypted == plain


def test_hashing():
    assert crypto.hash_hex("Test123456", "md5") == hashlib.md5(b"Test123456").hexdigest()
    assert crypto.hash_hex("Test123456", "md5") == "126cfbcd4d16ae6d25c9bfcae76d8ee4"


def test_whale_decode_chain():
    plain = '{"status":1,"result":{"_key":"abc"}}'
    encrypted = crypto.des_crypt(plain, "google.c", mode="ecb", decrypt=False)
    decoded, steps = apply_chain(encrypted.hex(), b"", [
        {"type": "des", "mode": "decrypt", "key": "google.c", "input": "hex",
         "output": "text", "padding": "pkcs5"},
        {"type": "json"},
    ], {})
    assert decoded["status"] == 1
    assert decoded["result"]["_key"] == "abc"
    assert [step["type"] for step in steps] == ["des", "json"]


def test_proxy_parse_formats():
    cases = {
        "http://1.2.3.4:8080": ("http", "1.2.3.4", 8080, "", ""),
        "socks5://user:pass@5.6.7.8:1080": ("socks5", "5.6.7.8", 1080, "user", "pass"),
        "9.9.9.9:3128": ("http", "9.9.9.9", 3128, "", ""),
        "9.9.9.9:3128:user:pass": ("http", "9.9.9.9", 3128, "user", "pass"),
        "user:pass@9.9.9.9:3128": ("http", "9.9.9.9", 3128, "user", "pass"),
        "socks4://9.9.9.9:1080": ("socks4", "9.9.9.9", 1080, "", ""),
        "socks5h://9.9.9.9:1080": ("socks5h", "9.9.9.9", 1080, "", ""),
    }
    for line, expected in cases.items():
        proxy = Proxy.parse(line)
        assert proxy is not None, line
        assert (proxy.scheme, proxy.host, proxy.port, proxy.username, proxy.password) == expected


def test_proxy_rejects_invalid():
    assert Proxy.parse("") is None
    assert Proxy.parse("not-a-proxy") is None
    assert Proxy.parse("ftp://1.2.3.4:21") is None
    assert Proxy.parse("1.2.3.4:99999") is None


def test_unicode_decode_pipeline():
    encoded, _ = apply_chain("你好", b"", [{"type": "unicode_encode"}], {})
    assert encoded == "\\u4f60\\u597d"
    decoded, _ = apply_chain(encoded, b"", [{"type": "unicode_decode"}], {})
    assert decoded == "你好"


def test_proxy_json_api_formats():
    samples = [
        '{"proxy": "socks5://1.2.3.4:1080"}',
        '{"data": "http://5.6.7.8:8080"}',
        '{"data": ["socks4://9.9.9.9:1080"]}',
        '{"ip": "1.1.1.1", "port": 3128, "type": "http"}',
        '{"proxies": [{"ip": "2.2.2.2", "port": 1080, "scheme": "socks5"}]}',
    ]
    for text in samples:
        result = parse_proxy_lines(text)
        assert result.proxies, text


def test_schemeless_proxy_uses_selected_protocol():
    proxy = parse_proxy_lines("47.113.219.226:59394", default_scheme="socks5").proxies[0]
    assert proxy.scheme == "socks5"
    assert proxy.host == "47.113.219.226"
    assert proxy.port == 59394


def test_dynamic_proxy_pool_fetches_on_demand():
    import asyncio

    proxy = Proxy.parse("http://127.0.0.1:1")
    assert proxy is not None

    async def run():
        async def fetch():
            return [proxy]

        pool = ProxyPool([], fetcher=fetch, fetch_each=True)
        acquired = await pool.acquire(wait=False)
        assert acquired is not None
        assert acquired.key == proxy.key
        await pool.release(acquired, ok=True)
        assert pool.stats()["total"] == 1

    asyncio.run(run())


def test_proxy_pool_requests_url_again_after_all_dead():
    import asyncio

    first = Proxy.parse("http://127.0.0.1:1")
    second = Proxy.parse("socks5://127.0.0.1:2")
    calls = 0

    async def run():
        nonlocal calls

        async def fetch():
            nonlocal calls
            calls += 1
            return [second] if calls >= 2 else [first]

        pool = ProxyPool([first], fetcher=fetch, fetch_each=False, fetch_interval=0,
                         dead_after=3)
        acquired = await pool.acquire(wait=False)
        assert acquired is not None and acquired.key == first.key
        for _ in range(3):
            await pool.release(acquired, ok=False, error="banned")
        assert pool.stats()["dead"] == 1
        replacement = await pool.acquire(wait=False)
        assert replacement is not None
        assert replacement.key == second.key
        assert calls >= 2

    asyncio.run(run())


def test_combo_parse():
    combo = Combo.parse_line("user@example.com:pa:ss:word", line_no=3)
    assert combo is not None
    assert combo.username == "user@example.com"
    assert combo.password == "pa:ss:word"
    assert Combo.parse_line("# comment") is None
    assert Combo.parse_line("no-colon") is None


def test_retry_error_not_counted_as_checked():
    combo = Combo("user@test", "pass")
    stats = RunStats(total=2)
    stats.add(CheckResult(combo=combo, status="retry", label="无可用代理"))
    stats.add(CheckResult(combo=combo, status="error", label="网络错误"))
    assert stats.done == 0
    assert stats.retry == 1
    assert stats.error == 1
    stats.add(CheckResult(combo=combo, status="invalid", label="无效"))
    assert stats.done == 1


def test_checkpoint_resume_and_error_retry(tmp_path):
    store = CheckpointStore(tmp_path / "checkpoints")
    key = checkpoint_key("config.yaml", "cfg-sha", "combo.txt")
    paid = Combo("paid@test", "pass")
    failed = Combo("failed@test", "pass")
    store.add(key, paid, "paid")
    store.add(key, failed, "error")
    done = store.done(key)
    assert combo_hash(paid) in done
    assert combo_hash(failed) not in done
    assert store.count(key) == 1
    store.clear(key)
    assert store.done(key) == set()


def test_proxy_dead_marking_is_per_task():
    proxy = Proxy.parse("http://127.0.0.1:1")
    assert proxy is not None

    async def run():
        first = ProxyPool([proxy])
        second = ProxyPool([proxy])
        await first.release(proxy, ok=False, error="timeout", fatal=True)
        assert first.stats()["dead"] == 1
        assert second.stats()["dead"] == 0
        assert await second.acquire(wait=False) is not None

    asyncio.run(run())
