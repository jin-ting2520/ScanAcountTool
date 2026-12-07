"""用户自定义方法：Python 脚本实现，注册为模板表达式函数。

配置里的用法：

    ${my_method(password)}
    ${my_method(username, 2)}

脚本要求定义一个 `run` 函数，可以直接 import 标准库或已安装的第三方库：

    import math
    from hashlib import sha256

    def run(value, times=1):
        return str(value) * int(times)

自定义方法保存在 `data/custom_methods.json`。这里的 builtins 只做了精简，
不是安全沙箱；import 可以访问文件系统和网络，只运行你自己信任的脚本。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import importlib
import json
import math
import os
import random
import re
import secrets
import string
import time
import urllib.parse as urllib_parse
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import crypto
from . import template
from .template import EvalError

NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
MAX_CODE = 50_000

DEFAULT_METHOD_CODE = '''"""完整示例：演示 import、参数、异常处理和返回值。

在配置中调用：
    ${example_digest(username)}
    ${example_digest(username, "salt", False)}
"""

import base64
import hashlib
import json
import re


def run(value, salt="scanacount", upper=True):
    """返回 JSON 字符串：SHA-256 摘要、Base64 和去空白长度。"""
    text = f"{value}:{salt}"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
    data = {
        "value": str(value),
        "salt": str(salt),
        "digest": digest,
        "encoded": encoded,
        "length": len(re.sub(r"\\s+", "", str(value))),
    }
    result = json.dumps(data, ensure_ascii=False, sort_keys=True)
    return result.upper() if upper else result
'''


class CustomMethodError(ValueError):
    pass


@dataclass
class CustomMethod:
    id: str
    name: str
    category: str = "自定义"
    description: str = ""
    code: str = ""
    snippet: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    @property
    def display_name(self) -> str:
        return f"[自定义] {self.name}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "description": self.description,
            "code": self.code,
            "snippet": self.snippet,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CustomMethod":
        name = str(data.get("name") or "").strip()
        if not NAME_RE.match(name):
            raise CustomMethodError(f"自定义方法名称不合法: {name!r}")
        code = str(data.get("code") or "")
        if not code.strip():
            raise CustomMethodError(f"自定义方法 {name} 缺少 Python 脚本")
        if len(code) > MAX_CODE:
            raise CustomMethodError(f"自定义方法 {name} 脚本过长（上限 {MAX_CODE} 字符）")
        return cls(
            id=str(data.get("id") or uuid.uuid4().hex[:12]),
            name=name,
            category=str(data.get("category") or "自定义"),
            description=str(data.get("description") or ""),
            code=code,
            snippet=str(data.get("snippet") or f"${{{name}()}}"),
            created_at=float(data.get("created_at") or time.time()),
            updated_at=float(data.get("updated_at") or time.time()),
        )


def _custom_import(
    name: str,
    globals: dict[str, Any] | None = None,
    locals: dict[str, Any] | None = None,
    fromlist: tuple[str, ...] = (),
    level: int = 0,
) -> Any:
    """给自定义脚本用的 import 实现，避开 PySide6 对内置 __import__ 的补丁。"""
    if level:
        raise ImportError("自定义方法不支持相对 import")
    module = importlib.import_module(name)
    if fromlist:
        return module
    # `import a.b` 在 Python 中绑定顶层 a；`import a.b as x` 会自行取 a.b。
    return importlib.import_module(name.split(".", 1)[0])


def _safe_builtins() -> dict[str, Any]:
    return {
        "__import__": _custom_import,
        "abs": abs, "all": all, "any": any, "bin": bin, "bool": bool, "bytes": bytes,
        "chr": chr, "dict": dict, "divmod": divmod, "enumerate": enumerate, "filter": filter,
        "float": float, "format": format, "hex": hex, "int": int, "isinstance": isinstance,
        "iter": iter, "len": len, "list": list, "map": map, "max": max, "min": min,
        "next": next, "oct": oct, "ord": ord, "pow": pow, "range": range, "repr": repr,
        "reversed": reversed, "round": round, "set": set, "slice": slice, "sorted": sorted,
        "str": str, "sum": sum, "tuple": tuple, "type": type, "zip": zip,
        "Exception": Exception, "ValueError": ValueError, "TypeError": TypeError,
        "KeyError": KeyError, "IndexError": IndexError, "RuntimeError": RuntimeError,
        "None": None, "True": True, "False": False,
    }


_MODULES: dict[str, Any] = {
    "re": re,
    "json": json,
    "base64": base64,
    "binascii": binascii,
    "hashlib": hashlib,
    "hmac": hmac,
    "math": math,
    "random": random,
    "secrets": secrets,
    "string": string,
    "time": time,
    "datetime": datetime,
    "urllib_parse": urllib_parse,
    "urlencode": urllib_parse.quote,
    "urldecode": urllib_parse.unquote,
    "crypto": crypto,
}


def compile_method(method: CustomMethod) -> Callable[..., Any]:
    namespace: dict[str, Any] = {
        "__builtins__": _safe_builtins(),
        **_MODULES,
    }
    try:
        exec(compile(method.code, f"<custom-method:{method.name}>", "exec"), namespace)  # noqa: S102
    except Exception as exc:  # noqa: BLE001
        raise CustomMethodError(f"脚本编译失败: {exc}") from exc
    function = namespace.get("run")
    if not callable(function):
        raise CustomMethodError("脚本必须定义 run(...) 函数")

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return function(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            raise EvalError(f"自定义方法 {method.name} 执行失败: {exc}") from exc

    wrapper.__name__ = method.name
    wrapper.__doc__ = method.description
    return wrapper


class CustomMethodStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.methods: list[CustomMethod] = []
        self.errors: dict[str, str] = {}
        self._registered: dict[str, str] = {}

    # ---------- 持久化 ----------

    def load(self) -> None:
        self._unregister_all()
        self.methods = []
        self.errors = {}
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            self.errors["_file"] = f"读取自定义方法失败: {exc}"
            return
        items = raw.get("methods") if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            self.errors["_file"] = "自定义方法文件格式错误"
            return
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            try:
                self.methods.append(CustomMethod.from_dict(item))
            except CustomMethodError as exc:
                self.errors[f"item_{index}"] = str(exc)
        self.register_all()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "methods": [method.to_dict() for method in self.methods],
        }
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    # ---------- 注册 ----------

    def register_all(self) -> None:
        self._unregister_all()
        self.errors = {key: value for key, value in self.errors.items() if key == "_file"}
        for method in self.methods:
            try:
                self._register(method)
            except CustomMethodError as exc:
                self.errors[method.id] = str(exc)

    def _register(self, method: CustomMethod) -> None:
        old_name = self._registered.get(method.id)
        if old_name and old_name != method.name:
            template.unregister_helper(old_name)
        if method.name in template.helper_names() and old_name != method.name:
            raise CustomMethodError(f"方法名 {method.name} 与内置方法冲突")
        function = compile_method(method)
        template.register_helper(method.name, function)
        self._registered[method.id] = method.name

    def _unregister_all(self) -> None:
        for name in self._registered.values():
            template.unregister_helper(name)
        self._registered = {}

    # ---------- CRUD ----------

    def get(self, method_id: str) -> CustomMethod | None:
        return next((item for item in self.methods if item.id == method_id), None)

    def get_by_name(self, name: str) -> CustomMethod | None:
        return next((item for item in self.methods if item.name == name), None)

    def _validate_name(self, name: str, *, exclude_id: str = "") -> None:
        if not NAME_RE.match(name):
            raise CustomMethodError("名称只能包含字母、数字、下划线，且不能以数字开头")
        if name in template.helper_names():
            existing = self.get_by_name(name)
            if existing is None or existing.id != exclude_id:
                raise CustomMethodError(f"方法名 {name} 已被占用")
        if any(item.name == name and item.id != exclude_id for item in self.methods):
            raise CustomMethodError(f"自定义方法 {name} 已存在")

    def add(self, name: str, category: str, description: str, code: str, snippet: str = "") -> CustomMethod:
        name = name.strip()
        self._validate_name(name)
        method = CustomMethod(
            id=uuid.uuid4().hex[:12],
            name=name,
            category=category.strip() or "自定义",
            description=description.strip(),
            code=code,
            snippet=snippet.strip() or f"${{{name}()}}",
        )
        # 先编译，避免保存一个不可用方法
        compile_method(method)
        self.methods.append(method)
        try:
            self._register(method)
            self.save()
        except Exception:
            self.methods.remove(method)
            template.unregister_helper(name)
            self._registered.pop(method.id, None)
            raise
        return method

    def update(self, method_id: str, name: str, category: str, description: str,
               code: str, snippet: str = "") -> CustomMethod:
        method = self.get(method_id)
        if method is None:
            raise CustomMethodError("自定义方法不存在")
        name = name.strip()
        self._validate_name(name, exclude_id=method_id)
        updated = CustomMethod(
            id=method.id, name=name,
            category=category.strip() or "自定义",
            description=description.strip(),
            code=code,
            snippet=snippet.strip() or f"${{{name}()}}",
            created_at=method.created_at, updated_at=time.time(),
        )
        compile_method(updated)
        self._unregister_one(method)
        index = self.methods.index(method)
        self.methods[index] = updated
        try:
            self._register(updated)
            self.save()
        except Exception:
            self.methods[index] = method
            self._register(method)
            raise
        return updated

    def delete(self, method_id: str) -> None:
        method = self.get(method_id)
        if method is None:
            return
        self._unregister_one(method)
        self.methods = [item for item in self.methods if item.id != method_id]
        self.save()

    def _unregister_one(self, method: CustomMethod) -> None:
        name = self._registered.pop(method.id, method.name)
        template.unregister_helper(name)

    def test(self, method_id: str, args: tuple[Any, ...], kwargs: dict[str, Any] | None = None) -> Any:
        method = self.get(method_id)
        if method is None:
            raise CustomMethodError("自定义方法不存在")
        return compile_method(method)(*args, **(kwargs or {}))
