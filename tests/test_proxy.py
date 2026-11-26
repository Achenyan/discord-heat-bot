from __future__ import annotations

import socket
import threading

from heatbot.proxy import build_proxy_url, detect_proxy_scheme


class FakeProxyServer:
    """本机假代理：同时接受 SOCKS5 握手和 HTTP CONNECT 探测。"""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(8)
        self.port = int(self._sock.getsockname()[1])
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            with conn:
                try:
                    data = conn.recv(256)
                    if data.startswith(b"\x05"):
                        if self.kind == "socks5":
                            conn.sendall(b"\x05\x00")
                        else:
                            conn.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
                    else:
                        conn.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                except OSError:
                    pass

    def close(self) -> None:
        self._sock.close()


def test_detect_socks5() -> None:
    server = FakeProxyServer("socks5")
    try:
        assert detect_proxy_scheme("127.0.0.1", server.port, timeout=0.5) == "socks5"
    finally:
        server.close()


def test_detect_http() -> None:
    server = FakeProxyServer("http")
    try:
        assert detect_proxy_scheme("127.0.0.1", server.port, timeout=0.5) == "http"
    finally:
        server.close()


def test_detect_closed_port() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    assert detect_proxy_scheme("127.0.0.1", port, timeout=0.3) is None


def test_detect_invalid_port() -> None:
    assert detect_proxy_scheme("127.0.0.1", 0) is None
    assert detect_proxy_scheme("127.0.0.1", 70000) is None


def test_build_proxy_url() -> None:
    assert build_proxy_url("socks5", "127.0.0.1", 10808) == "socks5://127.0.0.1:10808"
    assert build_proxy_url("http", "127.0.0.1", 10809) == "http://127.0.0.1:10809"
