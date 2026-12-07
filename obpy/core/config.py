"""配置模型、加载、校验与可视化编辑文档模型。

配置同时支持"规范键"和一组常见别名，便于手写 YAML、老配置迁移和可视化编辑器
统一读写。例如 `assertions`/`checks`、`parsing`/`extract`、
`classification`/`classify` 可以混用；加载/保存时会归一化为规范键。
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .template import EvalError, _compile
from .util import read_text, safe_filename

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

VALID_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
VALID_RESULTS = {"paid", "free", "invalid", "retry", "error", "valid", "hit"}
VALID_BODY_TYPES = {"auto", "form", "json", "raw"}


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
    output: dict[str, Any] = field(default_factory=dict)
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

    def to_dict(self) -> dict[str, Any]:
        """返回可再次加载的规范配置字典（深拷贝）。"""
        return copy.deepcopy(self.raw)

    def to_summary(self) -> str:
        lines = [
            f"名称: {self.name}",
            f"版本: {self.version}  |  作者: {self.author or '-'}",
            f"标签: {', '.join(self.tags) if self.tags else '-'}",
            f"请求数: {len(self.requests)}  |  结果规则: {len(self.classify)}",
            f"SHA256: {self.sha256[:16]}...",
        ]
        if self.output:
            lines.append(f"结果输出: {self.output.get('format', 'json')}")
        if self.description:
            lines += ["", self.description]
        return "\n".join(lines)


# --------------------------------------------------------------------------- #
# 归一化：让"手写配置"与"可视化编辑器"使用同一套结构
# --------------------------------------------------------------------------- #


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def _normalize_pairs(value: Any) -> dict[str, Any]:
    """把 headers/params 的 dict 或 [{name,value}] / [[k,v]] 统一成 dict。"""
    if isinstance(value, dict):
        return {str(key): item for key, item in value.items()}
    result: dict[str, Any] = {}
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                key = item.get("name", item.get("key"))
                if key is not None:
                    result[str(key)] = item.get("value", item.get("val", ""))
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                result[str(item[0])] = item[1]
            elif isinstance(item, str) and ":" in item:
                key, val = item.split(":", 1)
                result[key.strip()] = val.strip()
    return result


def _normalize_extract(value: Any) -> dict[str, Any]:
    """extract 支持映射，也支持带 name 的规则列表。"""
    if isinstance(value, dict):
        return {str(key): item for key, item in value.items()}
    result: dict[str, Any] = {}
    if isinstance(value, list):
        for index, item in enumerate(value):
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or item.get("id") or f"field_{index + 1}")
            spec = {key: val for key, val in item.items() if key not in ("name", "id")}
            rule_type = str(spec.pop("type", "") or "").lower()
            if rule_type in ("json", "jsonpath", "path") and "path" not in spec:
                spec["path"] = spec.pop("value", "")
            elif rule_type in ("regex", "regexp") and "regex" not in spec:
                spec["regex"] = spec.pop("pattern", spec.get("value", ""))
            elif rule_type in ("expr", "expression", "eval") and "expr" not in spec:
                spec["expr"] = spec.pop("value", "")
            if len(spec) == 1 and "path" in spec:
                result[name] = spec["path"]
            else:
                result[name] = spec
    return result


def _normalize_checks(value: Any) -> list[dict[str, Any]]:
    items = _as_list(value)
    return [dict(item) for item in items if isinstance(item, dict)]


def _normalize_decode(value: Any) -> list[dict[str, Any]]:
    items = _as_list(value)
    return [dict(item) for item in items if isinstance(item, dict)]


def normalize_config_data(data: dict[str, Any]) -> dict[str, Any]:
    """原地/深拷贝归一化配置，返回新字典；未知字段原样保留。"""
    if not isinstance(data, dict):
        raise ConfigError("配置根节点必须是对象")
    data = copy.deepcopy(data)

    # 顶层别名
    if "requests" not in data:
        for alias in ("steps", "request", "http_requests"):
            if alias in data:
                data["requests"] = data.pop(alias)
                break
    if "name" not in data and data.get("title"):
        data["name"] = data["title"]
    if "shared_variables" not in data:
        for alias in ("globals", "global_variables", "shared"):
            if alias in data:
                data["shared_variables"] = data.pop(alias)
                break
    if "variables" not in data and "vars" in data:
        data["variables"] = data.pop("vars")
    if "classify" not in data:
        for alias in ("classification", "result_rules", "results"):
            if alias in data:
                data["classify"] = data.pop(alias)
                break
    if "defaults" not in data and "options" in data:
        data["defaults"] = data.pop("options")

    raw_output = data.get("output")
    if raw_output is None:
        raw_output = data.pop("result_output", None)
    if raw_output:
        if not isinstance(raw_output, dict):
            raise ConfigError("output 必须是对象")
        output = dict(raw_output)
        fmt = str(output.get("format") or "json").strip().lower()
        if fmt not in ("json", "text"):
            raise ConfigError("output.format 只支持 json 或 text")
        output["format"] = fmt
        fields = output.get("fields")
        if fields is not None:
            if isinstance(fields, str):
                fields = [item.strip() for item in fields.split(",") if item.strip()]
            if not isinstance(fields, list) or any(not isinstance(item, str) for item in fields):
                raise ConfigError("output.fields 必须是字段名列表")
            output["fields"] = [item.strip() for item in fields if item.strip()]
        template = output.get("template")
        if template is not None and not isinstance(template, str):
            raise ConfigError("output.template 必须是字符串")
        if template:
            _check_template_variables(template, "output.template")
        data["output"] = output
    else:
        data.pop("output", None)

    metadata = _as_dict(data.get("metadata"))
    if metadata:
        for key in ("author", "version", "tags", "description"):
            if not data.get(key) and metadata.get(key) is not None:
                data[key] = metadata[key]

    data.setdefault("schema", "obpy/v1")
    data.setdefault("version", "1.0")
    data.setdefault("author", "")
    data.setdefault("description", "")
    data.setdefault("tags", [])
    data.setdefault("shared_variables", {})
    data.setdefault("variables", {})
    data.setdefault("defaults", {})
    data.setdefault("classify", [])
    data.setdefault("default_result", "valid")
    data.setdefault("default_label", "有效")
    data.setdefault("hit_statuses", ["paid"])
    if isinstance(data["tags"], str):
        data["tags"] = [item.strip() for item in data["tags"].split(",") if item.strip()]
    if isinstance(data["hit_statuses"], str):
        data["hit_statuses"] = [item.strip() for item in data["hit_statuses"].split(",") if item.strip()]
    if not isinstance(data["shared_variables"], dict):
        data["shared_variables"] = {}
    if not isinstance(data["variables"], dict):
        data["variables"] = {}
    if not isinstance(data["defaults"], dict):
        data["defaults"] = {}
    if not isinstance(data["classify"], list):
        data["classify"] = _as_list(data["classify"])
    data["classify"] = [dict(item) for item in data["classify"] if isinstance(item, dict)]

    raw_requests = data.get("requests")
    if not isinstance(raw_requests, list):
        raw_requests = _as_list(raw_requests)
    requests: list[dict[str, Any]] = []
    used_ids: set[str] = set()
    for index, item in enumerate(raw_requests):
        if not isinstance(item, dict):
            continue
        request = copy.deepcopy(item)
        # 请求别名
        if "headers" not in request and "header" in request:
            request["headers"] = request.pop("header")
        if "params" not in request and "query" in request:
            request["params"] = request.pop("query")
        if "body" not in request:
            for alias in ("data", "payload", "request_body"):
                if alias in request:
                    request["body"] = request.pop(alias)
                    break
        if "body_type" not in request and "body_format" in request:
            request["body_type"] = request.pop("body_format")
        if "checks" not in request:
            for alias in ("assertions", "assert", "validations"):
                if alias in request:
                    request["checks"] = request.pop(alias)
                    break
        if "extract" not in request:
            for alias in ("parsing", "parse", "extractors"):
                if alias in request:
                    request["extract"] = request.pop(alias)
                    break
        if "decode" not in request:
            for alias in ("parsers", "transforms", "decoders"):
                if alias in request:
                    request["decode"] = request.pop(alias)
                    break

        req_id = str(request.get("id") or request.get("name") or f"request_{index + 1}").strip()
        base_id = req_id
        suffix = 2
        while req_id in used_ids:
            req_id = f"{base_id}_{suffix}"
            suffix += 1
        used_ids.add(req_id)
        request["id"] = req_id
        request["method"] = str(request.get("method") or "GET").upper().strip()
        request["url"] = str(request.get("url") or "")
        request["headers"] = _normalize_pairs(request.get("headers"))
        request["params"] = _normalize_pairs(request.get("params"))
        request["body_type"] = str(request.get("body_type") or "auto").lower()
        request["decode"] = _normalize_decode(request.get("decode"))
        request["extract"] = _normalize_extract(request.get("extract"))
        request["checks"] = _normalize_checks(request.get("checks"))
        for key in ("timeout", "retries", "retry_delay", "max_body"):
            if key in request and request[key] in ("", None):
                request.pop(key)
        requests.append(request)
    data["requests"] = requests

    return data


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


def load_config_data(path: str | Path) -> dict[str, Any]:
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
    return data


def dump_config_data(data: dict[str, Any], path: str | Path) -> None:
    """把配置写入 YAML/JSON，使用人类可读的格式。"""
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    canonical = normalize_config_data(data)
    if file_path.suffix.lower() == ".json":
        text = json.dumps(canonical, ensure_ascii=False, indent=2, default=str)
    else:
        if yaml is None:
            raise ConfigError("缺少 PyYAML，无法写入 YAML 配置")
        text = yaml.safe_dump(
            canonical,
            allow_unicode=True,
            sort_keys=False,
            default_flow_style=False,
            width=120,
        )
    file_path.write_text(text, encoding="utf-8")


def load_config(path: str | Path) -> Config:
    file_path = Path(path)
    return config_from_dict(load_config_data(file_path), source_path=str(file_path))


def config_from_dict(data: dict[str, Any], source_path: str = "") -> Config:
    data = normalize_config_data(data)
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
        req_id = str(item.get("id") or f"request_{index + 1}").strip()
        if not req_id or req_id in seen_ids:
            raise ConfigError(f"requests[{index}] 的 id 为空或重复: {req_id}")
        seen_ids.add(req_id)
        method = str(item.get("method") or "GET").upper().strip()
        if method not in VALID_METHODS:
            raise ConfigError(f"requests[{index}] 方法不支持: {method}")
        url = item.get("url")
        if not isinstance(url, str) or not url.strip():
            raise ConfigError(f"requests[{index}] 缺少 url")
        headers = _normalize_pairs(item.get("headers"))
        body = item.get("body")
        body_type = str(item.get("body_type") or defaults.get("body_type") or "auto").lower()
        if body_type not in VALID_BODY_TYPES:
            raise ConfigError(f"requests[{index}].body_type 不支持: {body_type}")
        params = _normalize_pairs(item.get("params"))
        decode = _normalize_decode(item.get("decode"))
        extract = _normalize_extract(item.get("extract"))
        checks = _normalize_checks(item.get("checks"))
        for check in checks:
            _check_expr(check.get("if"), f"requests[{index}].checks.if")
            result = str(check.get("result") or "invalid").lower()
            if result not in VALID_RESULTS:
                raise ConfigError(f"requests[{index}].checks 的结果类型不支持: {result}")
        for key in ("url", "body"):
            _check_template_variables(item.get(key), f"requests[{index}].{key}")
        _check_template_variables(headers, f"requests[{index}].headers")
        try:
            retries = int(item["retries"]) if item.get("retries") not in (None, "") else None
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"requests[{index}].retries 必须是整数") from exc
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
                retries=retries,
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

    shared_variables = _as_dict(data.get("shared_variables"))
    variables = _as_dict(data.get("variables"))
    for label, value in (("shared_variables", shared_variables), ("variables", variables)):
        _check_template_variables(value, label)

    classify = data.get("classify") or []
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

    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, default=str)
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
        output=_as_dict(data.get("output")),
        source_path=source_path,
        sha256=hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        raw=data,
    )


@dataclass
class ConfigDocument:
    """可视化编辑器使用的配置文档：保留未知字段，支持 YAML/JSON 往返。"""

    path: Path
    data: dict[str, Any]
    original_text: str = ""
    dirty: bool = False

    @classmethod
    def load(cls, path: str | Path) -> "ConfigDocument":
        file_path = Path(path).resolve()
        raw = load_config_data(file_path)
        document = cls(path=file_path, data=raw, original_text=read_text(file_path))
        document.validate(opened=False)
        return document

    @classmethod
    def create(cls, path: str | Path, name: str) -> "ConfigDocument":
        file_path = Path(path).resolve()
        data = new_config_data(name)
        document = cls(path=file_path, data=data)
        return document

    def validate(self, *, opened: bool = True) -> Config:
        try:
            config = config_from_dict(copy.deepcopy(self.data), source_path=str(self.path))
        except ConfigError:
            raise
        if opened:
            self.data = normalize_config_data(self.data)
        return config

    def normalize(self) -> None:
        self.data = normalize_config_data(self.data)

    def to_yaml(self) -> str:
        self.normalize()
        if yaml is None:
            return json.dumps(self.data, ensure_ascii=False, indent=2)
        return yaml.safe_dump(
            self.data,
            allow_unicode=True,
            sort_keys=False,
            default_flow_style=False,
            width=120,
        )

    def save(self, path: str | Path | None = None) -> Path:
        target = Path(path).resolve() if path else self.path
        config = self.validate()
        dump_config_data(self.data, target)
        self.path = target
        self.original_text = read_text(target)
        self.dirty = False
        return target

    def summary(self) -> str:
        config = self.validate()
        return config.to_summary()


def new_config_data(name: str) -> dict[str, Any]:
    return {
        "schema": "obpy/v1",
        "name": name,
        "description": "",
        "author": "",
        "version": "1.0",
        "tags": [],
        "hit_statuses": ["paid"],
        "defaults": {
            "timeout": 20,
            "retries": 1,
            "retry_delay": 1.0,
            "follow_redirects": True,
            "verify_tls": True,
            "impersonate": None,
            "http_version": None,
        },
        "shared_variables": {},
        "variables": {},
        "requests": [
            {
                "id": "request_1",
                "method": "GET",
                "url": "https://example.com/api",
                "headers": {"User-Agent": "ScanAccountTool/1.0"},
                "params": {},
                "body_type": "auto",
                "decode": [],
                "extract": {},
                "checks": [],
            }
        ],
        "classify": [
            {"result": "valid", "label": "有效", "reason": "请求成功"}
        ],
        "default_result": "valid",
        "default_label": "有效",
    }


def default_config_path(name: str, directory: str | Path) -> Path:
    from ..paths import CONFIG_DIR

    base = Path(directory) if directory else CONFIG_DIR
    return base / f"{safe_filename(name, 'config')}.yaml"
