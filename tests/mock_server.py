"""本地白鲸VPN协议模拟服务器（仅用于测试，不连接真实服务）。"""

from __future__ import annotations

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from obpy.core.crypto import des_crypt


def _encrypt(payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return des_crypt(raw, "google.c", mode="ecb", decrypt=False, padding="pkcs5").hex()


class MockWhaleHandler(BaseHTTPRequestHandler):
    server_version = "MockWhale/1.0"
    requests: list[dict] = []

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        return

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = _encrypt(payload).encode("ascii")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> str:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length).decode("utf-8", errors="replace") if length else ""

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        body = parse_qs(self._read_body())
        self.requests.append({"method": "POST", "path": parsed.path, "query": query, "body": body})
        if parsed.path != "/account/login":
            self._send_json({"ts": 1, "status": 0, "result": {"code": 404, "msg": "not found"}})
            return
        if "pkg" not in query:
            self._send_json({"ts": 1, "status": 0, "result": {"code": 101, "msg": "Missing request parameter",
                                                                "datas": {}, "arg": "pkg"}})
            return
        account = (body.get("account") or [""])[0]
        passwd = (body.get("passwd") or [""])[0]
        if account.startswith("paid") and passwd == hashlib.md5(b"paidpass").hexdigest():
            key, uid = "key-paid", 1
        elif account.startswith("free") and passwd == hashlib.md5(b"freepass").hexdigest():
            key, uid = "key-free", 2
        else:
            self._send_json({"ts": 1, "status": 0,
                             "result": {"code": 104, "msg": "账号或密码错误", "datas": {}}})
            return
        self._send_json({
            "ts": 1,
            "status": 1,
            "result": {
                "_key": key,
                "msg": "登录成功",
                "user": {"email": account, "nick": account.split("@")[0], "userID": uid},
            },
        })

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        self.requests.append({"method": "GET", "path": parsed.path, "query": query})
        if parsed.path != "/pack/info/me":
            self.send_error(404)
            return
        key = (query.get("_key") or [""])[0]
        if key == "key-paid":
            result = {
                "myPack": [{"id": "pack", "title": "套餐", "content": "VIP会员 30 天", "val": "vip"}],
                "abstractInfo": "VIP会员 30 天",
                "noticeNewId": 0,
                "latestTicketTime": 0,
                "warningType": 0,
                "warningMsg": "",
                "latestBuy": "2026-11-30 12:00:00",
            }
        elif key == "key-free":
            result = {
                "myPack": [{"id": "traffic", "title": "流量", "content": "免费流量 1GB", "val": ""}],
                "abstractInfo": "免费用户",
                "noticeNewId": 0,
                "latestTicketTime": 0,
                "warningType": 2,
                "warningMsg": "升级 VIP 解锁更多节点",
                "latestBuy": "",
            }
        else:
            result = {
                "myPack": [],
                "abstractInfo": "未登录（点击此处登录或注册）",
                "noticeNewId": 0,
                "latestTicketTime": 0,
                "warningTip": None,
                "warningType": 2,
                "warningMsg": "马上注册享免费VPN流量",
                "latestBuy": "",
            }
        self._send_json({"ts": 1, "status": 1, "result": result})


class MockWhaleServer:
    def __init__(self) -> None:
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), MockWhaleHandler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        MockWhaleHandler.requests = []

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self) -> "MockWhaleServer":
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
