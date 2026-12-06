"""配置模型、加载与校验（OpenBullet 风格请求脚本）。"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .template import EvalError, _compile
from .util import read_text

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

VALID_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
VALID_RESULTS = {"paid", "free", "invalid", "retry", "error", "valid", "hit"}


class ConfigError(ValueError):
    pass


@dataclass
class RequestSpec:
    id: str
    method: str
    url: str
    headers: dict[str, Any] = field(default_factory=dict)
    body: Any = None
    body_type: str = "auto"  # auto / form / json / raw
    params: dict[str, Any] = field(default_factory=dict)
    decode: list[dict[str, Any]] = field(default_factory=list)
    extract: dict[str, Any] = field(default_factory=dict)
    checks: list[dict[str, Any]] = field(default_factory=list)
    timeout: float | None = None
    retries: int | None = None
    retry_delay: float | None = None
    follow_redirects: bool | None = None
    verify_tls: bool | None = None
    impersonate: str | None = None
    http_version: str | None = None
    on_decode_error: str = "error"
    save_response: bool = False
    max_body: int = 2_000_000


@dataclass
class Config:
    name: str
    requests: list[RequestSpec]
    schema: str = "obpy/v1"
    description: str = ""
    author: str = ""
    version: str = "1.0"
    tags: list[str] = field(default_factory=list)
    hit_statuses: list[str] = field(default_factory=lambda: ["paid"])
    defaults: dict[str, Any] = field(default_factory=dict)
    shared_variables: dict[str, Any] = field(default_factory=dict)
    variables: dict[str, Any] = field(default_factory=dict)
    classify: list[dict[str, Any]] = field(default_factory=list)
    default_result: str = "valid"
    default_label: str = "有效"
    source_path: str = ""
    sha256: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def request_defaults(self) -> dict[str, Any]:
        return {
            "timeout": 20.0,
            "retries": 1,
            "retry_delay": 1.0,
            "follow_redirects": True,
            "verify_tls": True,
            "impersonate": None,
            "http_version": None,
            **self.defaults,
        }

    def to_summary(self) -> str:
        lines = [
            f"名称: {self.name}",
            f"版本: {self.version}  |  作者: {self.author or '-'}",
            f"标签: {', '.join(self.tags) if self.tags else '-'}",
            f"请求数: {len(self.requests)}  |  结果规则: {len(self.classify)}",
            f"SHA256: {self.sha256[:16]}...",
        ]
        if self.description:
            lines += ["", self.description]
        return "\n".join(lines)


def _check_expr(expr: Any, where: str) -> None:
    if expr is None:
        return
    if not isinstance(expr, str):
        raise ConfigError(f"{where} 中的表达式必须是字符串")
    try:
        _compile(expr)
    except EvalError as exc:
        raise ConfigError(f"{where} 表达式错误: {exc}") from exc


def _check_template_variables(value: Any, where: str) -> None:
    """只对 ${...} 里的表达式做语法检查，避免运行到一半才发现手误。"""
    if isinstance(value, str):
        import re

        for match in re.finditer(r"\$\{([^{}]+)\}", value):
            _check_expr(match.group(1), where)
    elif isinstance(value, dict):
        for item in value.values():
            _check_template_variables(item, where)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _check_template_variables(item, where)


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "y", "on", "是")


def _as_float(value: Any, default: float | None = None) -> float | None:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"无法转换为数字: {value!r}") from exc


def load_config(path: str | Path) -> Config:
    file_path = Path(path)
    if not file_path.exists():
        raise ConfigError(f"配置文件不存在: {file_path}")
    text = read_text(file_path)
    if file_path.suffix.lower() == ".json" or text.lstrip().startswith("{"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ConfigError(f"JSON 解析失败: {exc}") from exc
    else:
        if yaml is None:
            raise ConfigError("缺少 PyYAML，无法读取 YAML 配置")
        try:
            data = yaml.safe_load(text)
        except Exception as exc:  # noqa: BLE001
            raise ConfigError(f"YAML 解析失败: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError("配置根节点必须是对象")
    return config_from_dict(data, source_path=str(file_path))


def config_from_dict(data: dict[str, Any], source_path: str = "") -> Config:
    name = str(data.get("name") or "").strip()
    if not name:
        raise ConfigError("配置缺少 name")

    defaults = data.get("defaults") or {}
    if not isinstance(defaults, dict):
        raise ConfigError("defaults 必须是对象")

    raw_requests = data.get("requests")
    if not isinstance(raw_requests, list) or not raw_requests:
        raise ConfigError("配置至少需要一个 requests 项")

    requests: list[RequestSpec] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(raw_requests):
        if not isinstance(item, dict):
            raise ConfigError(f"requests[{index}] 必须是对象")
        req_id = str(item.get("id") or item.get("name") or f"request_{index + 1}").strip()
        if not req_id or req_id in seen_ids:
            raise ConfigError(f"requests[{index}] 的 id 为空或重复: {req_id}")
        seen_ids.add(req_id)
        method = str(item.get("method") or "GET").upper().strip()
        if method not in VALID_METHODS:
            raise ConfigError(f"requests[{index}] 方法不支持: {method}")
        url = item.get("url")
        if not isinstance(url, str) or not url.strip():
            raise ConfigError(f"requests[{index}] 缺少 url")
        headers = item.get("headers") or {}
        if not isinstance(headers, dict):
            raise ConfigError(f"requests[{index}].headers 必须是对象")
        body = item.get("body")
        body_type = str(item.get("body_type") or defaults.get("body_type") or "auto").lower()
        if body_type not in ("auto", "form", "json", "raw"):
            raise ConfigError(f"requests[{index}].body_type 不支持: {body_type}")
        params = item.get("params") or {}
        if not isinstance(params, dict):
            raise ConfigError(f"requests[{index}].params 必须是对象")
        decode = item.get("decode") or []
        if isinstance(decode, dict):
            decode = [decode]
        if not isinstance(decode, list) or any(not isinstance(step, dict) for step in decode):
            raise ConfigError(f"requests[{index}].decode 必须是对象或对象列表")
        extract = item.get("extract") or {}
        if not isinstance(extract, dict):
            raise ConfigError(f"requests[{index}].extract 必须是对象")
        checks = item.get("checks") or []
        if isinstance(checks, dict):
            checks = [checks]
        if not isinstance(checks, list) or any(not isinstance(check, dict) for check in checks):
            raise ConfigError(f"requests[{index}].checks 必须是对象列表")
        for check in checks:
            _check_expr(check.get("if"), f"requests[{index}].checks.if")
            result = str(check.get("result") or "invalid").lower()
            if result not in VALID_RESULTS:
                raise ConfigError(f"requests[{index}].checks 的结果类型不支持: {result}")
        for key in ("url", "body"):
            _check_template_variables(item.get(key), f"requests[{index}].{key}")
        _check_template_variables(headers, f"requests[{index}].headers")
        requests.append(
            RequestSpec(
                id=req_id,
                method=method,
                url=url,
                headers=headers,
                body=body,
                body_type=body_type,
                params=params,
                decode=decode,
                extract=extract,
                checks=checks,
                timeout=_as_float(item.get("timeout")),
                retries=int(item["retries"]) if item.get("retries") is not None else None,
                retry_delay=_as_float(item.get("retry_delay")),
                follow_redirects=_as_bool(item["follow_redirects"], True) if "follow_redirects" in item else None,
                verify_tls=_as_bool(item["verify_tls"], True) if "verify_tls" in item else None,
                impersonate=(str(item["impersonate"]) if item.get("impersonate") else None),
                http_version=(str(item["http_version"]) if item.get("http_version") else None),
                on_decode_error=str(item.get("on_decode_error") or "error").lower(),
                save_response=_as_bool(item.get("save_response"), False),
                max_body=int(item.get("max_body") or 2_000_000),
            )
        )

    shared_variables = data.get("shared_variables") or {}
    variables = data.get("variables") or {}
    for label, value in (("shared_variables", shared_variables), ("variables", variables)):
        if not isinstance(value, dict):
            raise ConfigError(f"{label} 必须是对象")
        _check_template_variables(value, label)

    classify = data.get("classify") or data.get("result_rules") or []
    if isinstance(classify, dict):
        classify = [classify]
    if not isinstance(classify, list) or any(not isinstance(rule, dict) for rule in classify):
        raise ConfigError("classify 必须是对象列表")
    for index, rule in enumerate(classify):
        _check_expr(rule.get("if"), f"classify[{index}].if")
        result = str(rule.get("result") or "").lower()
        if result not in VALID_RESULTS:
            raise ConfigError(f"classify[{index}] 的结果类型不支持: {result or '(空)'}")

    hit_statuses = data.get("hit_statuses") or ["paid"]
    if not isinstance(hit_statuses, list):
        raise ConfigError("hit_statuses 必须是列表")

    default_result = str(data.get("default_result") or "valid").lower()
    if default_result not in VALID_RESULTS:
        raise ConfigError(f"default_result 不支持: {default_result}")

    tags = data.get("tags") or []
    if not isinstance(tags, list):
        tags = [str(tags)]

    raw_for_hash = dict(data)
    canonical = json.dumps(raw_for_hash, ensure_ascii=False, sort_keys=True, default=str)
    return Config(
        name=name,
        requests=requests,
        schema=str(data.get("schema") or "obpy/v1"),
        description=str(data.get("description") or ""),
        author=str(data.get("author") or ""),
        version=str(data.get("version") or "1.0"),
        tags=[str(tag) for tag in tags],
        hit_statuses=[str(item).lower() for item in hit_statuses],
        defaults=defaults,
        shared_variables=shared_variables,
        variables=variables,
        classify=classify,
        default_result=default_result,
        default_label=str(data.get("default_label") or "有效"),
        source_path=source_path,
        sha256=hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        raw=raw_for_hash,
    )
