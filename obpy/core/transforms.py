"""响应解码/加解密流水线。

一个 decode 步骤示例：

  - type: des
    mode: decrypt
    cipher: ecb
    key: google.c
    input: hex
    output: text
    padding: pkcs5

多个步骤按顺序执行，最终结果可以是 str/dict/list/bytes。
"""

from __future__ import annotations

import base64
import codecs
import json
import re
from typing import Any
from urllib.parse import quote, unquote

from . import crypto
from .template import render, render_text


class DecodeError(ValueError):
    pass


def _as_text(data: Any) -> str:
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    if isinstance(data, (dict, list)):
        return json.dumps(data, ensure_ascii=False, default=str)
    return "" if data is None else str(data)


def _as_bytes(data: Any) -> bytes:
    if isinstance(data, bytes):
        return data
    if isinstance(data, bytearray):
        return bytes(data)
    return _as_text(data).encode("utf-8")


def _looks_hex(text: str) -> bool:
    text = text.strip()
    return bool(text) and len(text) % 2 == 0 and all(ch in "0123456789abcdefABCDEF" for ch in text)


def _decode_input(data: Any, encoding: str) -> bytes:
    encoding = (encoding or "auto").lower()
    if encoding in ("auto", ""):
        if isinstance(data, bytes):
            return data
        text = _as_text(data)
        if _looks_hex(text):
            return bytes.fromhex(text)
        return text.encode("utf-8")
    if encoding == "hex":
        return bytes.fromhex(_as_text(data).strip())
    if encoding in ("base64", "b64"):
        return base64.b64decode(_as_text(data).strip(), validate=False)
    if encoding in ("raw", "bytes"):
        return _as_bytes(data)
    return _as_text(data).encode(encoding, errors="replace")


def _encode_output(data: bytes, encoding: str, default: str = "text") -> Any:
    encoding = (encoding or default).lower()
    if encoding == "hex":
        return data.hex()
    if encoding in ("base64", "b64"):
        return base64.b64encode(data).decode("ascii")
    if encoding in ("raw", "bytes"):
        return data
    return data.decode("utf-8", errors="replace")


def _spec_type(spec: dict[str, Any]) -> str:
    return str(spec.get("type") or spec.get("op") or "").strip().lower()


def apply_chain(raw_text: str, raw_bytes: bytes, specs: Any, context: dict[str, Any]) -> tuple[Any, list[dict[str, Any]]]:
    """执行 decode 链，返回 (结果, 步骤日志)。"""
    if not specs:
        return raw_text, []
    if isinstance(specs, dict):
        specs = [specs]
    data: Any = raw_text if raw_text is not None else raw_bytes
    steps: list[dict[str, Any]] = []
    for index, spec in enumerate(specs):
        if not isinstance(spec, dict):
            raise DecodeError(f"decode 第 {index + 1} 步必须是对象")
        try:
            data = apply_one(data, spec, context)
        except DecodeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise DecodeError(f"decode 第 {index + 1} 步({_spec_type(spec)})失败: {exc}") from exc
        steps.append({"step": index + 1, "type": _spec_type(spec), "preview": _step_preview(data)})
        save_as = spec.get("save_as")
        if save_as:
            context[str(save_as)] = data
    return data, steps


def _step_preview(data: Any) -> str:
    if isinstance(data, bytes):
        return data[:120].hex()
    return _as_text(data)[:300]


def apply_one(data: Any, spec: dict[str, Any], context: dict[str, Any]) -> Any:
    kind = _spec_type(spec)
    if not kind:
        raise DecodeError("decode 步骤缺少 type")

    if kind in ("hex", "hex_decode", "unhex", "from_hex"):
        return bytes.fromhex(_as_text(data).strip())
    if kind in ("hex_encode", "to_hex"):
        return _as_bytes(data).hex()
    if kind in ("base64", "b64", "base64_decode"):
        text = _as_text(data).strip()
        if spec.get("urlsafe"):
            text += "=" * (-len(text) % 4)
            return base64.urlsafe_b64decode(text)
        return base64.b64decode(text, validate=False)
    if kind in ("base64_encode", "b64_encode"):
        result = base64.b64encode(_as_bytes(data)).decode("ascii")
        if spec.get("urlsafe"):
            result = result.replace("+", "-").replace("/", "_").rstrip("=")
        return result
    if kind in ("url", "url_decode", "urldecode"):
        return unquote(_as_text(data))
    if kind in ("url_encode", "urlencode"):
        return quote(_as_text(data), safe="")
    if kind in ("unicode_encode", "unicode_escape_encode"):
        return _as_text(data).encode("unicode_escape").decode("ascii")
    if kind in ("unicode_decode", "unicode_escape_decode"):
        return codecs.decode(_as_text(data), "unicode_escape")
    if kind in ("json", "json_parse", "parse_json"):
        text = _as_text(data).strip().lstrip("\ufeff")
        if not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise DecodeError(f"JSON 解析失败: {exc}; 内容前 200 字符: {text[:200]!r}") from exc
    if kind in ("gzip", "gunzip"):
        return crypto.gzip_decompress(_as_bytes(data))
    if kind == "zlib":
        return crypto.zlib_decompress(_as_bytes(data))
    if kind == "jwt":
        return crypto.jwt_decode(_as_text(data))

    if kind in ("des", "des-ecb", "des_decrypt"):
        return _crypt_symmetric("des", data, spec, context)
    if kind in ("des_encrypt",):
        spec = {**spec, "mode": "encrypt"}
        return _crypt_symmetric("des", data, spec, context)
    if kind in ("3des", "des3", "tripledes", "3des_decrypt"):
        return _crypt_symmetric("3des", data, spec, context)
    if kind in ("aes", "aes_decrypt"):
        return _crypt_symmetric("aes", data, spec, context)
    if kind == "aes_encrypt":
        spec = {**spec, "mode": "encrypt"}
        return _crypt_symmetric("aes", data, spec, context)
    if kind == "rc4":
        key = render_text(spec.get("key", ""), context)
        return crypto.rc4_crypt(_decode_input(data, str(spec.get("input", "raw"))), key,
                                key_encoding=str(spec.get("key_encoding", "utf8")))
    if kind == "xor":
        key = render_text(spec.get("key", ""), context)
        return crypto.xor_crypt(
            _decode_input(data, str(spec.get("input", "raw"))),
            key,
            key_encoding=str(spec.get("key_encoding", "utf8")),
            key_hex=bool(spec.get("key_hex", False)),
            offset=int(spec.get("offset", 0) or 0),
        )
    if kind in ("rsa", "rsa_decrypt"):
        result = crypto.rsa_crypt(
            data,
            render_text(spec.get("key", ""), context),
            decrypt=True,
            padding=str(spec.get("padding", "pkcs1")),
            hash_name=str(spec.get("hash", "sha1")),
            input_encoding=str(spec.get("input", "base64")),
            output_encoding="raw",
        )
        assert isinstance(result, bytes)
        return _encode_output(result, str(spec.get("output", "text")))
    if kind == "rsa_encrypt":
        result = crypto.rsa_crypt(
            data,
            render_text(spec.get("key", ""), context),
            decrypt=False,
            padding=str(spec.get("padding", "pkcs1")),
            hash_name=str(spec.get("hash", "sha1")),
            input_encoding=str(spec.get("input", "raw")),
            output_encoding="raw",
        )
        assert isinstance(result, bytes)
        return _encode_output(result, str(spec.get("output", "base64")))
    if kind == "regex":
        text = _as_text(data)
        pattern = render_text(spec.get("pattern", ""), context)
        group = spec.get("group", 1)
        match = re.search(pattern, text, re.S)
        if not match:
            return spec.get("default")
        try:
            return match.group(group)
        except (IndexError, KeyError):
            return spec.get("default")
    if kind == "replace":
        old = render_text(spec.get("old", ""), context)
        new = render_text(spec.get("new", ""), context)
        return _as_text(data).replace(old, new)
    if kind == "substr":
        text = _as_text(data)
        start = int(spec.get("start", 0) or 0)
        end = spec.get("end")
        return text[start:int(end)] if end is not None else text[start:]
    if kind == "trim":
        return _as_text(data).strip()
    raise DecodeError(f"不支持的 decode 类型: {kind}")


def _crypt_symmetric(algorithm: str, data: Any, spec: dict[str, Any], context: dict[str, Any]) -> Any:
    mode = str(spec.get("mode", "decrypt")).lower()
    decrypt = mode not in ("encrypt", "enc", "加密")
    if mode in ("ecb", "cbc", "cfb", "ofb", "ctr", "gcm"):
        # 兼容 mode 字段直接写模式、默认解密的写法
        cipher_mode = mode
    else:
        cipher_mode = str(spec.get("cipher", spec.get("cipher_mode", "ecb"))).lower()
    input_encoding = str(spec.get("input", "auto"))
    output_encoding = str(spec.get("output", "text" if decrypt else "hex"))
    padding = str(spec.get("padding", "pkcs5"))
    key = render_text(spec.get("key", ""), context)
    iv = render_text(spec.get("iv", ""), context) if spec.get("iv") is not None else None
    key_encoding = str(spec.get("key_encoding", "utf8"))

    raw = _decode_input(data, input_encoding)
    if algorithm == "des":
        out = crypto.des_crypt(raw, key, mode=cipher_mode, iv=iv, decrypt=decrypt,
                               padding=padding, key_encoding=key_encoding)
    elif algorithm == "3des":
        out = crypto.triple_des_crypt(raw, key, mode=cipher_mode, iv=iv, decrypt=decrypt,
                                      padding=padding, key_encoding=key_encoding)
    else:
        if cipher_mode == "gcm":
            nonce = render_text(spec.get("nonce", spec.get("iv", "")), context)
            tag = render_text(spec.get("tag", ""), context) if spec.get("tag") else None
            aad = render_text(spec.get("aad", ""), context) if spec.get("aad") else None
            out = crypto.aes_gcm_crypt(raw, key, nonce=nonce, decrypt=decrypt, tag=tag, aad=aad,
                                       key_encoding=key_encoding)
            if not decrypt:
                # 加密时约定最后 16 字节为 tag，配置可用 save_as/tag_split 处理
                if spec.get("split_tag"):
                    return _encode_output(out[:-16], output_encoding)
        else:
            out = crypto.aes_crypt(raw, key, mode=cipher_mode, iv=iv, decrypt=decrypt,
                                   padding=padding, key_encoding=key_encoding)
    return _encode_output(out, output_encoding)
