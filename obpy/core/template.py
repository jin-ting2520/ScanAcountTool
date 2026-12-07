"""配置模板与受限表达式求值。

模板支持 `${expression}` 插值；如果整个字符串只有一个表达式，会保留原生类型
（dict/list/int/bool），否则拼接为字符串。表达式在受限命名空间中执行：
无 import、无文件/网络访问、禁止下划线开头的属性/名称。
配置本身仍应视为可信文件，这里的限制是纵深防御而不是完整沙箱。
"""

from __future__ import annotations

import ast
import base64
import hashlib
import json
import random
import re
import secrets
import time
import uuid as _uuid
import zlib
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Callable
from urllib.parse import parse_qsl, quote, unquote, urljoin as _urljoin

from . import crypto
from .extractor import json_get

_EXPR_RE = re.compile(r"\$\{([^{}]+)\}")
_BARE_RE = re.compile(r"(?<!\$)\{([A-Za-z_][A-Za-z0-9_]*)\}")


class EvalError(ValueError):
    pass


class _SafetyVisitor(ast.NodeVisitor):
    def visit_Import(self, node: ast.Import) -> None:  # noqa: N802
        raise EvalError("表达式禁止 import")

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:  # noqa: N802
        raise EvalError("表达式禁止 import")

    def visit_Name(self, node: ast.Name) -> None:  # noqa: N802
        if node.id.startswith("_"):
            raise EvalError(f"表达式禁止访问私有名称: {node.id}")
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:  # noqa: N802
        if node.attr.startswith("_"):
            raise EvalError(f"表达式禁止访问私有属性: {node.attr}")
        self.generic_visit(node)


@lru_cache(maxsize=512)
def _compile(expr: str) -> Any:
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise EvalError(f"表达式语法错误: {expr!r}: {exc}") from exc
    _SafetyVisitor().visit(tree)
    return compile(tree, "<obpy-expr>", "eval")


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def _as_bytes(value: Any, encoding: str = "utf8") -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, bytearray):
        return bytes(value)
    return _as_text(value).encode(encoding or "utf8")


def _decode_input(value: Any, encoding: str = "text") -> bytes:
    encoding = (encoding or "text").lower()
    if encoding == "hex":
        return bytes.fromhex(_as_text(value).strip())
    if encoding in ("base64", "b64"):
        return base64.b64decode(_as_text(value).strip())
    if encoding in ("raw", "bytes"):
        return _as_bytes(value)
    return _as_bytes(value, "utf8")


def _encode_output(value: bytes, encoding: str = "text") -> Any:
    encoding = (encoding or "text").lower()
    if encoding == "hex":
        return value.hex()
    if encoding in ("base64", "b64"):
        return base64.b64encode(value).decode("ascii")
    if encoding in ("raw", "bytes"):
        return value
    return value.decode("utf-8", errors="replace")


def md5(value: Any) -> str:
    return crypto.hash_hex(value, "md5")


def sha1(value: Any) -> str:
    return crypto.hash_hex(value, "sha1")


def sha256(value: Any) -> str:
    return crypto.hash_hex(value, "sha256")


def sha384(value: Any) -> str:
    return crypto.hash_hex(value, "sha384")


def sha512(value: Any) -> str:
    return crypto.hash_hex(value, "sha512")


def hmac_sha1(key: Any, value: Any) -> str:
    return crypto.hmac_hex(value, key, "sha1")


def hmac_sha256(key: Any, value: Any) -> str:
    return crypto.hmac_hex(value, key, "sha256")


def hmac_md5(key: Any, value: Any) -> str:
    return crypto.hmac_hex(value, key, "md5")


def hmac_sha512(key: Any, value: Any) -> str:
    return crypto.hmac_hex(value, key, "sha512")


def base64_encode(value: Any) -> str:
    return base64.b64encode(_as_bytes(value)).decode("ascii")


def base64_decode(value: Any) -> str:
    return base64.b64decode(_as_text(value).strip()).decode("utf-8", errors="replace")


def base64url_encode(value: Any) -> str:
    return base64.urlsafe_b64encode(_as_bytes(value)).decode("ascii").rstrip("=")


def base64url_decode(value: Any) -> str:
    text = _as_text(value).strip()
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding).decode("utf-8", errors="replace")


def hex_encode(value: Any) -> str:
    return _as_bytes(value).hex()


def hex_decode(value: Any) -> str:
    return bytes.fromhex(_as_text(value).strip()).decode("utf-8", errors="replace")


def urlencode(value: Any) -> str:
    return quote(_as_text(value), safe="")


def urldecode(value: Any) -> str:
    return unquote(_as_text(value))


def des_decrypt(
    data: Any,
    key: Any,
    mode: str = "ecb",
    iv: Any = None,
    input_encoding: str = "hex",
    output_encoding: str = "text",
    padding: str = "pkcs5",
) -> Any:
    raw = crypto.des_crypt(_decode_input(data, input_encoding), key, mode=mode, iv=iv,
                           decrypt=True, padding=padding)
    return _encode_output(raw, output_encoding)


def des_encrypt(
    data: Any,
    key: Any,
    mode: str = "ecb",
    iv: Any = None,
    input_encoding: str = "text",
    output_encoding: str = "hex",
    padding: str = "pkcs5",
) -> Any:
    raw = crypto.des_crypt(_decode_input(data, input_encoding), key, mode=mode, iv=iv,
                           decrypt=False, padding=padding)
    return _encode_output(raw, output_encoding)


def triple_des_decrypt(
    data: Any,
    key: Any,
    mode: str = "ecb",
    iv: Any = None,
    input_encoding: str = "hex",
    output_encoding: str = "text",
    padding: str = "pkcs5",
) -> Any:
    raw = crypto.triple_des_crypt(_decode_input(data, input_encoding), key, mode=mode, iv=iv,
                                  decrypt=True, padding=padding)
    return _encode_output(raw, output_encoding)


def triple_des_encrypt(
    data: Any,
    key: Any,
    mode: str = "ecb",
    iv: Any = None,
    input_encoding: str = "text",
    output_encoding: str = "hex",
    padding: str = "pkcs5",
) -> Any:
    raw = crypto.triple_des_crypt(_decode_input(data, input_encoding), key, mode=mode, iv=iv,
                                  decrypt=False, padding=padding)
    return _encode_output(raw, output_encoding)


def aes_decrypt(
    data: Any,
    key: Any,
    mode: str = "cbc",
    iv: Any = None,
    input_encoding: str = "hex",
    output_encoding: str = "text",
    padding: str = "pkcs5",
) -> Any:
    raw = crypto.aes_crypt(_decode_input(data, input_encoding), key, mode=mode, iv=iv,
                           decrypt=True, padding=padding)
    return _encode_output(raw, output_encoding)


def aes_encrypt(
    data: Any,
    key: Any,
    mode: str = "cbc",
    iv: Any = None,
    input_encoding: str = "text",
    output_encoding: str = "hex",
    padding: str = "pkcs5",
) -> Any:
    raw = crypto.aes_crypt(_decode_input(data, input_encoding), key, mode=mode, iv=iv,
                           decrypt=False, padding=padding)
    return _encode_output(raw, output_encoding)


def aes_gcm_decrypt(
    data: Any,
    key: Any,
    nonce: Any,
    tag: Any,
    input_encoding: str = "base64",
    output_encoding: str = "text",
) -> Any:
    raw = crypto.aes_gcm_crypt(_decode_input(data, input_encoding), key, nonce=nonce,
                               tag=_decode_input(tag, "hex" if str(tag).strip().lower().startswith(("0x",)) else "base64"),
                               decrypt=True)
    return _encode_output(raw, output_encoding)


def xor_crypt(data: Any, key: Any, key_hex: bool = False, input_encoding: str = "text",
              output_encoding: str = "text") -> Any:
    raw = crypto.xor_crypt(_decode_input(data, input_encoding), key, key_hex=key_hex)
    return _encode_output(raw, output_encoding)


def rsa_decrypt(data: Any, key: Any, padding: str = "pkcs1", input_encoding: str = "base64",
                output_encoding: str = "text", hash_name: str = "sha1") -> Any:
    result = crypto.rsa_crypt(data, key, decrypt=True, padding=padding, hash_name=hash_name,
                              input_encoding=input_encoding, output_encoding="raw")
    return _encode_output(result, output_encoding) if isinstance(result, bytes) else result


def rsa_encrypt(data: Any, key: Any, padding: str = "pkcs1", input_encoding: str = "text",
                output_encoding: str = "base64", hash_name: str = "sha1") -> Any:
    result = crypto.rsa_crypt(data, key, decrypt=False, padding=padding, hash_name=hash_name,
                              input_encoding=input_encoding, output_encoding="raw")
    return _encode_output(result, output_encoding) if isinstance(result, bytes) else result


def rc4_crypt(data: Any, key: Any, input_encoding: str = "text",
              output_encoding: str = "text") -> Any:
    raw = crypto.rc4_crypt(_decode_input(data, input_encoding), key)
    return _encode_output(raw, output_encoding)


def gzip_decompress(value: Any, input_encoding: str = "raw", output_encoding: str = "text") -> Any:
    raw = crypto.gzip_decompress(_decode_input(value, input_encoding))
    return _encode_output(raw, output_encoding)


def zlib_decompress(value: Any, input_encoding: str = "raw", output_encoding: str = "text") -> Any:
    raw = crypto.zlib_decompress(_decode_input(value, input_encoding))
    return _encode_output(raw, output_encoding)


def hash_hex(value: Any, algorithm: str = "sha256") -> str:
    return crypto.hash_hex(value, algorithm)


def hmac_hex(key: Any, value: Any, algorithm: str = "sha256") -> str:
    return crypto.hmac_hex(value, key, algorithm)


def pbkdf2_hmac(password: Any, salt: Any, iterations: int = 10000,
                hash_name: str = "sha256", length: int = 32,
                output_encoding: str = "hex") -> str:
    raw = hashlib.pbkdf2_hmac(
        str(hash_name), _as_bytes(password), _as_bytes(salt),
        max(1, int(iterations)), dklen=max(1, int(length)),
    )
    if (output_encoding or "hex").lower() == "base64":
        return base64.b64encode(raw).decode("ascii")
    return raw.hex()


def jwt_decode(value: Any) -> dict[str, Any]:
    return crypto.jwt_decode(_as_text(value))


def now_ms() -> int:
    return int(time.time() * 1000)


def now_ts() -> float:
    return time.time()


def random_hex(length: int = 16) -> str:
    length = max(1, int(length))
    return secrets.token_hex((length + 1) // 2)[:length]


def random_int(start: int = 0, end: int = 999999) -> int:
    return random.randint(int(start), int(end))


def uuid4() -> str:
    return str(_uuid.uuid4())


def json_loads(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    return json.loads(_as_text(value))


def json_dumps(value: Any, indent: int | None = None) -> str:
    return json.dumps(value, ensure_ascii=False, indent=indent, default=str)


def regex(value: Any, pattern: str, group: int | str = 1, default: Any = None) -> Any:
    match = re.search(pattern, _as_text(value), re.S)
    if not match:
        return default
    try:
        return match.group(group)
    except (IndexError, KeyError):
        return default


def regex_all(value: Any, pattern: str, group: int = 0) -> list[Any]:
    matches = re.findall(pattern, _as_text(value), re.S)
    if group <= 0:
        return list(matches)
    result: list[Any] = []
    for item in matches:
        if isinstance(item, tuple):
            result.append(item[group - 1] if group <= len(item) else None)
        else:
            result.append(item)
    return result


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


USER_AGENTS: tuple[str, ...] = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36 Edg/122.0.0.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36 Edg/121.0.0.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) Gecko/20100101 Firefox/124.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_4_1) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4.1 Safari/605.1.15",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:125.0) Gecko/20100101 Firefox/125.0",
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 13; SM-S918B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 14; V2309A) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_3_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3.1 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (iPad; CPU OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:125.0) Gecko/20100101 Firefox/125.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 OPR/110.0.0.0",
    "Mozilla/5.0 (Linux; Android 14; SM-S928B) AppleWebKit/537.36 (KHTML, like Gecko) SamsungBrowser/25.0 Chrome/121.0.0.0 Mobile Safari/537.36",
)


def random_ua() -> str:
    return secrets.choice(USER_AGENTS)


def crc32(value: Any) -> int:
    return zlib.crc32(_as_bytes(value)) & 0xFFFFFFFF


def urljoin(base: Any, path: Any) -> str:
    return _urljoin(_as_text(base), _as_text(path))


def query_params(value: Any) -> dict[str, str]:
    return dict(parse_qsl(_as_text(value), keep_blank_values=True))


def coalesce(*values: Any) -> Any:
    for value in values:
        if value is not None and value != "":
            return value
    return None


def default(value: Any, fallback: Any) -> Any:
    return fallback if value is None or value == "" else value


def lower(value: Any) -> str:
    return _as_text(value).lower()


def upper(value: Any) -> str:
    return _as_text(value).upper()


def strip(value: Any) -> str:
    return _as_text(value).strip()


def contains(value: Any, needle: Any) -> bool:
    return _as_text(needle) in _as_text(value)


def startswith(value: Any, prefix: Any) -> bool:
    return _as_text(value).startswith(_as_text(prefix))


def endswith(value: Any, suffix: Any) -> bool:
    return _as_text(value).endswith(_as_text(suffix))


def split(value: Any, separator: Any = ":", maxsplit: int = -1) -> list[str]:
    return _as_text(value).split(_as_text(separator), int(maxsplit))


def join(value: Any, separator: Any = ",") -> str:
    if isinstance(value, (list, tuple)):
        return _as_text(separator).join(_as_text(item) for item in value)
    return _as_text(value)


def int_or(value: Any, fallback: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(fallback)


def has_item(items: Any, key: str, value: Any) -> bool:
    """判断 list[dict] 中是否有某项 key 的值（忽略大小写）等于 value。"""
    if not isinstance(items, (list, tuple)):
        return False
    needle = _as_text(value).strip().lower()
    for item in items:
        if isinstance(item, dict):
            if _as_text(item.get(key)).strip().lower() == needle:
                return True
    return False


_SAFE_BUILTINS: dict[str, Any] = {
    "abs": abs,
    "all": all,
    "any": any,
    "bool": bool,
    "dict": dict,
    "enumerate": enumerate,
    "float": float,
    "int": int,
    "isinstance": isinstance,
    "len": len,
    "list": list,
    "max": max,
    "min": min,
    "range": range,
    "repr": repr,
    "round": round,
    "set": set,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
    "zip": zip,
}

_HELPERS: dict[str, Any] = {
    "md5": md5,
    "sha1": sha1,
    "sha256": sha256,
    "sha384": sha384,
    "sha512": sha512,
    "hash_hex": hash_hex,
    "hmac_md5": hmac_md5,
    "hmac_sha1": hmac_sha1,
    "hmac_sha256": hmac_sha256,
    "hmac_sha512": hmac_sha512,
    "hmac_hex": hmac_hex,
    "pbkdf2_hmac": pbkdf2_hmac,
    "base64_encode": base64_encode,
    "base64_decode": base64_decode,
    "base64url_encode": base64url_encode,
    "base64url_decode": base64url_decode,
    "b64e": base64_encode,
    "b64d": base64_decode,
    "hex_encode": hex_encode,
    "hex_decode": hex_decode,
    "urlencode": urlencode,
    "urldecode": urldecode,
    "des_decrypt": des_decrypt,
    "des_encrypt": des_encrypt,
    "triple_des_decrypt": triple_des_decrypt,
    "triple_des_encrypt": triple_des_encrypt,
    "aes_decrypt": aes_decrypt,
    "aes_encrypt": aes_encrypt,
    "aes_gcm_decrypt": aes_gcm_decrypt,
    "rsa_decrypt": rsa_decrypt,
    "rsa_encrypt": rsa_encrypt,
    "rc4_crypt": rc4_crypt,
    "gzip_decompress": gzip_decompress,
    "zlib_decompress": zlib_decompress,
    "xor_crypt": xor_crypt,
    "jwt_decode": jwt_decode,
    "now_ms": now_ms,
    "now_ts": now_ts,
    "now_iso": now_iso,
    "random_ua": random_ua,
    "crc32": crc32,
    "random_hex": random_hex,
    "random_int": random_int,
    "uuid4": uuid4,
    "urljoin": urljoin,
    "query_params": query_params,
    "json_loads": json_loads,
    "json_dumps": json_dumps,
    "json_get": json_get,
    "regex": regex,
    "regex_all": regex_all,
    "coalesce": coalesce,
    "default": default,
    "lower": lower,
    "upper": upper,
    "strip": strip,
    "contains": contains,
    "startswith": startswith,
    "endswith": endswith,
    "split": split,
    "join": join,
    "int_or": int_or,
    "has_item": has_item,
}

_GLOBALS: dict[str, Any] = {"__builtins__": {}, **_SAFE_BUILTINS, **_HELPERS}


def eval_expr(expression: str, context: dict[str, Any]) -> Any:
    expression = (expression or "").strip()
    if not expression:
        return None
    code = _compile(expression)
    try:
        return eval(code, _GLOBALS, dict(context))  # noqa: S307 - 受控表达式
    except EvalError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise EvalError(f"表达式执行失败: {expression!r}: {exc}") from exc


def eval_condition(expression: str, context: dict[str, Any]) -> bool:
    value = eval_expr(expression, context)
    return bool(value)


def render_string(value: str, context: dict[str, Any]) -> Any:
    has_expr = "${" in value
    has_bare = bool(_BARE_RE.search(value))
    if not has_expr and not has_bare:
        return value
    if has_expr:
        matches = list(_EXPR_RE.finditer(value))
        if matches and len(matches) == 1 and matches[0].span() == (0, len(value)) and not has_bare:
            return eval_expr(matches[0].group(1), context)
        value = _EXPR_RE.sub(lambda m: _as_text(eval_expr(m.group(1), context)), value)
    if has_bare:
        # 兼容简写 {host}；只做简单变量名替换，不执行表达式。
        value = _BARE_RE.sub(
            lambda m: _as_text(context[m.group(1)]) if m.group(1) in context else m.group(0),
            value,
        )
    return value


def render(value: Any, context: dict[str, Any]) -> Any:
    if isinstance(value, str):
        return render_string(value, context)
    if isinstance(value, list):
        return [render(item, context) for item in value]
    if isinstance(value, tuple):
        return tuple(render(item, context) for item in value)
    if isinstance(value, dict):
        return {key: render(item, context) for key, item in value.items()}
    return value


def render_text(value: Any, context: dict[str, Any]) -> str:
    return _as_text(render(value, context))


def register_helper(name: str, function: Callable[..., Any]) -> None:
    """供插件/扩展注册自定义表达式函数。"""
    _HELPERS[name] = function
    _GLOBALS[name] = function


def unregister_helper(name: str) -> None:
    _HELPERS.pop(name, None)
    _GLOBALS.pop(name, None)


def helper_names() -> set[str]:
    return set(_HELPERS)
