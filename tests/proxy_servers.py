"""测试用的极简 HTTP / SOCKS4 / SOCKS5 代理服务器（仅本机，无认证）。"""

from __future__ import annotations

import select
import socket
import socketserver
import struct
import threading


def _relay(a: socket.socket, b: socket.socket) -> None:
    sockets = [a, b]
    try:
        while True:
            readable, _, _ = select.select(sockets, [], [], 10)
            if not readable:
                break
            for source in readable:
                data = source.recv(65536)
                if not data:
                    return
                (b if source is a else a).sendall(data)
    finally:
        try:
            a.close()
        except OSError:
            pass
        try:
            b.close()
        except OSError:
            pass


def _pipe(target_host: str, target_port: int, client: socket.socket) -> None:
    upstream = socket.create_connection((target_host, target_port), timeout=10)
    upstream.settimeout(None)
    client.settimeout(None)
    _relay(client, upstream)


class _BaseServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class Socks5Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        client: socket.socket = self.request
        try:
            head = self._recv_exact(2)
            if head[0] != 5:
                return
            methods = self._recv_exact(head[1])
            if 0 not in methods:
                client.sendall(b"\x05\xff")
                return
            client.sendall(b"\x05\x00")
            request = self._recv_exact(4)
            if request[0] != 5 or request[1] != 1:
                return
            atyp = request[3]
            if atyp == 1:
                host = socket.inet_ntoa(self._recv_exact(4))
            elif atyp == 3:
                length = self._recv_exact(1)[0]
                host = self._recv_exact(length).decode("idna")
            elif atyp == 4:
                host = socket.inet_ntop(socket.AF_INET6, self._recv_exact(16))
            else:
                return
            port = struct.unpack("!H", self._recv_exact(2))[0]
            upstream = socket.create_connection((host, port), timeout=10)
            client.sendall(b"\x05\x00\x00\x01" + socket.inet_aton("0.0.0.0") + b"\x00\x00")
            client.settimeout(None)
            upstream.settimeout(None)
            _relay(client, upstream)
        except (OSError, ValueError):
            return

    def _recv_exact(self, count: int) -> bytes:
        data = b""
        while len(data) < count:
            chunk = self.request.recv(count - len(data))
            if not chunk:
                raise OSError("closed")
            data += chunk
        return data


class Socks4Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        client: socket.socket = self.request
        try:
            head = self._recv_exact(8)
            if head[0] != 4 or head[1] != 1:
                return
            port = struct.unpack("!H", head[2:4])[0]
            host = socket.inet_ntoa(head[4:8])
            # userid 以 NUL 结尾
            while True:
                byte = self._recv_exact(1)
                if byte == b"\x00":
                    break
            upstream = socket.create_connection((host, port), timeout=10)
            client.sendall(b"\x00\x5a\x00\x00\x00\x00\x00\x00")
            client.settimeout(None)
            upstream.settimeout(None)
            _relay(client, upstream)
        except (OSError, ValueError):
            return

    def _recv_exact(self, count: int) -> bytes:
        data = b""
        while len(data) < count:
            chunk = self.request.recv(count - len(data))
            if not chunk:
                raise OSError("closed")
            data += chunk
        return data


class HttpProxyHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        client: socket.socket = self.request
        try:
            buffer = b""
            while b"\r\n\r\n" not in buffer:
                chunk = client.recv(4096)
                if not chunk:
                    return
                buffer += chunk
            head = buffer.split(b"\r\n", 1)[0].decode("latin-1")
            parts = head.split()
            if len(parts) < 2:
                return
            method, target = parts[0], parts[1]
            if method.upper() == "CONNECT":
                host, _, port = target.partition(":")
                upstream = socket.create_connection((host, int(port or 443)), timeout=10)
                client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                client.settimeout(None)
                upstream.settimeout(None)
                _relay(client, upstream)
                return
            from urllib.parse import urlsplit

            parsed = urlsplit(target)
            host = parsed.hostname or ""
            port = parsed.port or 80
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            upstream = socket.create_connection((host, port), timeout=10)
            rest = buffer.split(b"\r\n", 1)[1]
            upstream.sendall(
                f"{method} {path} HTTP/1.1\r\n".encode() + rest
            )
            client.settimeout(None)
            upstream.settimeout(None)
            _relay(client, upstream)
        except (OSError, ValueError):
            return


class _ThreadedProxy:
    handler = None

    def __init__(self) -> None:
        self.server = _BaseServer(("127.0.0.1", 0), self.handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


class Socks5Proxy(_ThreadedProxy):
    handler = Socks5Handler

    @property
    def url(self) -> str:
        return f"socks5://127.0.0.1:{self.port}"


class Socks4Proxy(_ThreadedProxy):
    handler = Socks4Handler

    @property
    def url(self) -> str:
        return f"socks4://127.0.0.1:{self.port}"


class HttpProxy(_ThreadedProxy):
    handler = HttpProxyHandler
