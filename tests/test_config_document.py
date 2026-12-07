from __future__ import annotations

import json
import tempfile
from pathlib import Path

import yaml

from obpy.core.config import (
    ConfigDocument,
    config_from_dict,
    dump_config_data,
    load_config_data,
    new_config_data,
)


def test_aliases_are_normalized():
    data = {
        "name": "alias",
        "globals": {"host": "https://x"},
        "vars": {"ua": "u"},
        "steps": [
            {
                "id": "r1",
                "method": "post",
                "url": "https://x/login",
                "assertions": [{"if": "not token", "result": "invalid"}],
                "parsing": [
                    {"name": "token", "type": "json", "path": "result.token"},
                    {"name": "email", "type": "regex", "pattern": "([a-z]+)@", "group": 1},
                ],
                "parsers": [{"type": "json"}],
                "body_format": "json",
                "payload": {"user": "${username}"},
            }
        ],
        "classification": [{"result": "paid", "label": "VIP"}],
    }
    config = config_from_dict(data)
    assert config.shared_variables == {"host": "https://x"}
    assert config.variables == {"ua": "u"}
    assert len(config.requests) == 1
    request = config.requests[0]
    assert request.method == "POST"
    assert request.checks == [{"if": "not token", "result": "invalid"}]
    assert request.extract["token"] == "result.token"
    assert request.extract["email"]["regex"] == "([a-z]+)@"
    assert request.decode == [{"type": "json"}]
    assert request.body == {"user": "${username}"}
    assert config.classify[0]["result"] == "paid"


def test_document_roundtrip_preserves_unknown_fields():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.yaml"
        data = new_config_data("文档测试")
        data["ui"] = {"order": 3, "collapsed": ["requests"]}
        data["requests"][0]["custom_extension"] = {"a": 1}
        dump_config_data(data, path)
        document = ConfigDocument.load(path)
        document.normalize()
        assert document.data["ui"]["order"] == 3
        assert document.data["requests"][0]["custom_extension"] == {"a": 1}
        document.data["description"] = "更新后的描述"
        document.save()
        loaded = load_config_data(path)
        assert loaded["description"] == "更新后的描述"
        assert loaded["ui"]["collapsed"] == ["requests"]


def test_dump_uses_yaml_and_json():
    with tempfile.TemporaryDirectory() as tmp:
        data = new_config_data("格式测试")
        yaml_path = Path(tmp) / "a.yaml"
        json_path = Path(tmp) / "a.json"
        dump_config_data(data, yaml_path)
        dump_config_data(data, json_path)
        assert yaml.safe_load(yaml_path.read_text(encoding="utf-8"))["name"] == "格式测试"
        assert json.loads(json_path.read_text(encoding="utf-8"))["name"] == "格式测试"
