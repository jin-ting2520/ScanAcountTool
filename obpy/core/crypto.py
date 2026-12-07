"""对称/非对称加解密原语。

所有函数都只处理 bytes/str，不依赖配置层；transforms.py 负责把配置里的
hex/base64/text 编解码与这些原语串起来。
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import hmac
import json
import zlib
from typing import Any

from Crypto.Cipher import AES, ARC4, DES, DES3, PKCS1_OAEP, PKCS1_v1_5
from Crypto.Hash import SHA1, SHA256, SHA512
from Crypto.PublicKey import RSA
from Crypto.Util.Padding import pad as _pad, unpad as _unpad

CryptoError = ValueError


def to_bytes(value: Any, encoding: str = "utf8") -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, bytearray):
        return bytes(value)
    if value is None:
        return b""
    return str(value).encode(encoding or "utf8")


def normalize_key(key: Any, size: int, handling: str = "auto", encoding: str = "utf8") -> bytes:
    raw = to_bytes(key, encoding)
    if handling == "strict":
        if len(raw) != size:
            raise CryptoError(f"密钥长度应为 {size} 字节，实际 {len(raw)} 字节")
        return raw
    if len(raw) > size:
        return raw[:size]
    return raw + b"\x00" * (size - len(raw))


def _padding_bytes(padding: str, block_size: int) -> int:
    padding = (padding or "pkcs5").lower()
    if padding in ("pkcs5", "pkcs7"):
        return block_size
    if padding in ("none", "nopadding", "raw", ""):
        return 0
    if padding == "zero":
        return block_size
    raise CryptoError(f"不支持的填充方式: {padding}")


def _pad_data(data: bytes, padding: str, block_size: int) -> bytes:
    padding = (padding or "pkcs5").lower()
    if padding in ("pkcs5", "pkcs7"):
        return _pad(data, block_size)
    if padding in ("none", "nopadding", "raw", ""):
        return data
    if padding == "zero":
        remainder = len(data) % block_size
        return data if remainder == 0 else data + b"\x00" * (block_size - remainder)
    raise CryptoError(f"不支持的填充方式: {padding}")


def _unpad_data(data: bytes, padding: str, block_size: int) -> bytes:
    padding = (padding or "pkcs5").lower()
    if padding in ("pkcs5", "pkcs7"):
        try:
            return _unpad(data, block_size)
        except ValueError as exc:
            raise CryptoError(f"PKCS#5/7 去填充失败: {exc}") from exc
    if padding in ("none", "nopadding", "raw", ""):
        return data
    if padding == "zero":
        return data.rstrip(b"\x00")
    raise CryptoError(f"不支持的填充方式: {padding}")


def _mode_id(cipher: Any, mode: str) -> Any:
    mode = (mode or "ecb").lower()
    mapping = {
        "ecb": cipher.MODE_ECB,
        "cbc": cipher.MODE_CBC,
        "cfb": cipher.MODE_CFB,
        "ofb": cipher.MODE_OFB,
        "ctr": cipher.MODE_CTR,
        "gcm": getattr(cipher, "MODE_GCM", None),
    }
    if mode not in mapping or mapping[mode] is None:
        raise CryptoError(f"不支持的加密模式: {mode}")
    return mapping[mode]


def des_crypt(
    data: Any,
    key: Any,
    *,
    mode: str = "ecb",
    iv: Any = None,
    decrypt: bool = True,
    padding: str = "pkcs5",
    key_encoding: str = "utf8",
) -> bytes:
    cipher_key = normalize_key(key, 8, "auto", key_encoding)
    return _generic_block_crypt(DES, cipher_key, data, mode=mode, iv=iv,
                                decrypt=decrypt, padding=padding, block_size=8)


def triple_des_crypt(
    data: Any,
    key: Any,
    *,
    mode: str = "ecb",
    iv: Any = None,
    decrypt: bool = True,
    padding: str = "pkcs5",
    key_encoding: str = "utf8",
) -> bytes:
    cipher_key = normalize_key(key, 24, "auto", key_encoding)
    return _generic_block_crypt(DES3, cipher_key, data, mode=mode, iv=iv,
                                decrypt=decrypt, padding=padding, block_size=8)


def aes_crypt(
    data: Any,
    key: Any,
    *,
    mode: str = "cbc",
    iv: Any = None,
    decrypt: bool = True,
    padding: str = "pkcs5",
    key_encoding: str = "utf8",
) -> bytes:
    mode = (mode or "cbc").lower()
    if mode == "gcm":
        raise CryptoError("AES-GCM 请使用 aes_gcm_crypt 并显式提供 nonce/tag")
    raw_key = to_bytes(key, key_encoding)
    if len(raw_key) not in (16, 24, 32):
        raise CryptoError(f"AES 密钥长度应为 16/24/32 字节，实际 {len(raw_key)} 字节")
    return _generic_block_crypt(AES, raw_key, data, mode=mode, iv=iv,
                                decrypt=decrypt, padding=padding, block_size=16)


def _generic_block_crypt(
    algorithm: Any,
    key: bytes,
    data: Any,
    *,
    mode: str,
    iv: Any,
    decrypt: bool,
    padding: str,
    block_size: int,
) -> bytes:
    mode = (mode or "ecb").lower()
    mode_id = _mode_id(algorithm, mode)
    kwargs: dict[str, Any] = {}
    if mode_id == algorithm.MODE_CTR:
        if not iv:
            raise CryptoError("CTR 模式需要 nonce/iv")
        kwargs["nonce"] = to_bytes(iv)
    elif mode_id != algorithm.MODE_ECB:
        if not iv:
            raise CryptoError(f"{mode.upper()} 模式需要 IV")
        kwargs["iv"] = to_bytes(iv)
        if mode_id == algorithm.MODE_CFB:
            kwargs["segment_size"] = 8
    cipher = algorithm.new(key, mode_id, **kwargs)
    raw = to_bytes(data)
    if decrypt:
        plain = cipher.decrypt(raw)
        if mode_id in (algorithm.MODE_CTR, algorithm.MODE_OFB):
            return plain
        return _unpad_data(plain, padding, block_size)
    if mode_id in (algorithm.MODE_CTR,):
        return cipher.encrypt(raw)
    return cipher.encrypt(_pad_data(raw, padding, block_size))


def aes_gcm_crypt(
    data: Any,
    key: Any,
    *,
    nonce: Any,
    decrypt: bool = True,
    tag: Any = None,
    aad: Any = None,
    key_encoding: str = "utf8",
) -> bytes:
    raw_key = to_bytes(key, key_encoding)
    if len(raw_key) not in (16, 24, 32):
        raise CryptoError(f"AES-GCM 密钥长度应为 16/24/32 字节，实际 {len(raw_key)} 字节")
    if not nonce:
        raise CryptoError("AES-GCM 需要 nonce")
    cipher = AES.new(raw_key, AES.MODE_GCM, nonce=to_bytes(nonce))
    if aad:
        cipher.update(to_bytes(aad))
    if decrypt:
        if tag is None:
            raise CryptoError("AES-GCM 解密需要 tag")
        try:
            return cipher.decrypt_and_verify(to_bytes(data), to_bytes(tag))
        except ValueError as exc:
            raise CryptoError(f"AES-GCM 校验失败: {exc}") from exc
    ciphertext, tag_bytes = cipher.encrypt_and_digest(to_bytes(data))
    # 约定：GCM 加密返回 ciphertext||tag，调用方可用 output 拆出 tag
    return ciphertext + tag_bytes


def rc4_crypt(data: Any, key: Any, *, key_encoding: str = "utf8") -> bytes:
    raw_key = to_bytes(key, key_encoding)
    if not raw_key:
        raise CryptoError("RC4 密钥不能为空")
    return ARC4.new(raw_key).encrypt(to_bytes(data))


def xor_crypt(
    data: Any,
    key: Any,
    *,
    key_encoding: str = "utf8",
    key_hex: bool = False,
    offset: int = 0,
) -> bytes:
    raw = to_bytes(data)
    raw_key = bytes.fromhex(str(key).strip()) if key_hex else to_bytes(key, key_encoding)
    if not raw_key:
        raise CryptoError("XOR 密钥不能为空")
    offset = int(offset or 0) % len(raw_key)
    return bytes(byte ^ raw_key[(index + offset) % len(raw_key)] for index, byte in enumerate(raw))


def rsa_crypt(
    data: Any,
    key: Any,
    *,
    decrypt: bool = True,
    padding: str = "pkcs1",
    hash_name: str = "sha1",
    input_encoding: str = "base64",
    output_encoding: str = "base64",
) -> bytes | str:
    """RSA 加/解密。input_encoding 支持 base64/hex/raw；output 同理。"""
    raw = _decode_blob(data, input_encoding)
    try:
        rsa_key = RSA.import_key(to_bytes(key, "utf8"))
    except (ValueError, IndexError, TypeError) as exc:
        raise CryptoError(f"RSA 密钥解析失败: {exc}") from exc
    pad_mode = (padding or "pkcs1").lower()
    if pad_mode in ("oaep", "pkcs1_oaep"):
        hash_alg = {"sha1": SHA1, "sha256": SHA256, "sha512": SHA512}.get(hash_name.lower(), SHA1)
        cipher = PKCS1_OAEP.new(rsa_key, hashAlgo=hash_alg)
    elif pad_mode in ("pkcs1", "pkcs1_v1_5", "v1.5"):
        cipher = PKCS1_v1_5.new(rsa_key)
    else:
        raise CryptoError(f"不支持的 RSA 填充: {padding}")
    try:
        result = cipher.decrypt(raw) if decrypt else cipher.encrypt(raw)
    except (ValueError, TypeError, IndexError) as exc:
        raise CryptoError(f"RSA {'解密' if decrypt else '加密'}失败: {exc}") from exc
    return _encode_blob(result, output_encoding)


def _decode_blob(value: Any, encoding: str) -> bytes:
    encoding = (encoding or "raw").lower()
    if isinstance(value, bytes):
        return value
    text = str(value).strip()
    if encoding == "base64":
        return base64.b64decode(text, validate=False)
    if encoding == "hex":
        return bytes.fromhex(text)
    return to_bytes(text, "utf8")


def _encode_blob(value: bytes, encoding: str) -> bytes | str:
    encoding = (encoding or "base64").lower()
    if encoding == "hex":
        return value.hex()
    if encoding == "base64":
        return base64.b64encode(value).decode("ascii")
    return value


def gzip_decompress(data: Any) -> bytes:
    return gzip.decompress(to_bytes(data))


def zlib_decompress(data: Any) -> bytes:
    return zlib.decompress(to_bytes(data))


def jwt_decode(token: str) -> dict[str, Any]:
    parts = str(token).strip().split(".")
    if len(parts) < 2:
        raise CryptoError("JWT 格式错误")
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(payload).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise CryptoError(f"JWT payload 解析失败: {exc}") from exc


def hash_hex(value: Any, algorithm: str = "md5") -> str:
    data = to_bytes(value)
    algorithm = (algorithm or "md5").lower().replace("-", "")
    try:
        return hashlib.new(algorithm, data).hexdigest()
    except ValueError as exc:
        raise CryptoError(f"不支持的哈希算法: {algorithm}") from exc


def hmac_hex(value: Any, key: Any, algorithm: str = "sha256") -> str:
    algorithm = (algorithm or "sha256").lower().replace("-", "")
    try:
        hashlib.new(algorithm)
    except ValueError as exc:
        raise CryptoError(f"不支持的 HMAC 算法: {algorithm}") from exc
    digest = lambda data=b"": hashlib.new(algorithm, data)  # noqa: E731
    return hmac.new(to_bytes(key), to_bytes(value), digest).hexdigest()
