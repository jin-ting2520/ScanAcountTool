from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from obpy.core.custom_methods import (
    DEFAULT_METHOD_CODE,
    CustomMethod,
    CustomMethodError,
    CustomMethodStore,
    compile_method,
)
from obpy.core.template import EvalError, eval_expr


def test_custom_method_lifecycle():
    with tempfile.TemporaryDirectory() as tmp:
        store = CustomMethodStore(Path(tmp) / "custom_methods.json")
        store.load()
        method = store.add(
            "upper_x", "文本", "转大写",
            "def run(value):\n    return str(value).upper()\n",
            "${upper_x(username)}",
        )
        assert eval_expr("upper_x('abc')", {}) == "ABC"
        assert "upper_x" in __import__("obpy.core.template", fromlist=["helper_names"]).helper_names()
        store.update(method.id, "upper_x", "文本", "加前缀",
                     "def run(value):\n    return 'X-' + str(value)\n")
        assert eval_expr("upper_x('abc')", {}) == "X-abc"
        store.delete(method.id)
        with pytest.raises(EvalError):
            eval_expr("upper_x('abc')", {})
        assert not store.methods


def test_custom_method_name_collision():
    with tempfile.TemporaryDirectory() as tmp:
        store = CustomMethodStore(Path(tmp) / "custom_methods.json")
        with pytest.raises(CustomMethodError):
            store.add("md5", "哈希", "冲突", "def run(v):\n    return v\n")
        with pytest.raises(CustomMethodError):
            store.add("bad-name", "文本", "非法名", "def run(v):\n    return v\n")


def test_custom_method_rejects_missing_run():
    with tempfile.TemporaryDirectory() as tmp:
        store = CustomMethodStore(Path(tmp) / "custom_methods.json")
        with pytest.raises(CustomMethodError):
            store.add("no_run", "文本", "缺少 run", "x = 1\n")


def test_custom_method_supports_import():
    with tempfile.TemporaryDirectory() as tmp:
        store = CustomMethodStore(Path(tmp) / "custom_methods.json")
        store.add(
            "import_demo", "示例", "使用 import",
            "import math\nfrom statistics import mean\n\n"
            "def run(a, b, c):\n"
            "    return round(math.sqrt(a), 2), mean([b, c])\n",
            "${import_demo(9, 2, 4)}",
        )
        assert eval_expr("import_demo(9, 2, 4)", {}) == (3.0, 3)


def test_default_method_example_compiles_and_runs():
    import json

    method = CustomMethod(
        id="example", name="example_digest", category="示例",
        description="默认示例", code=DEFAULT_METHOD_CODE,
    )
    result = compile_method(method)("hello", "salt", False)
    data = json.loads(result)
    assert data["value"] == "hello"
    assert len(data["digest"]) == 64
    assert data["length"] == 5
