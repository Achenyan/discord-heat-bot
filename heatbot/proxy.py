"""本地代理探测。

很多本地代理客户端（如 v2rayN）的 10808 端口是 SOCKS5，而有些客户端用 HTTP。
启动时如果 ``proxy.scheme: auto``，这里用一次轻量握手判断端口上跑的是哪种协议，
避免用户手动猜类型。探测只连接本机代理，不会绕过或改变代理规则。
"""

from __future__ import annotations

import socket

SUPPORTED_SCHEMES = ("auto", "http", "socks5")


class ProxyError(RuntimeError):
    """代理配置或连接失败。"""


def build_proxy_url(scheme: str, host: str, port: int) -> str:
    return f"{scheme}://{host}:{port}"


def _connect(host: str, port: int, timeout: float) -> socket.socket:
    return socket.create_connection((host, port), timeout=timeout)


def _looks_like_socks5(host: str, port: int, timeout: float) -> bool:
    """发送 SOCKS5 无认证握手，看是否回 ``05 00``。"""
    try:
        with _connect(host, port, timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(b"\x05\x01\x00")  # VER=5, NMETHODS=1, NO AUTH
            response = sock.recv(2)
    except OSError:
        return False
    return response == b"\x05\x00"


def _looks_like_http(host: str, port: int, timeout: float) -> bool:
    """发送 HTTP CONNECT，看是否返回 HTTP 状态行。"""
    request = b"CONNECT discord.com:443 HTTP/1.1\r\nHost: discord.com:443\r\n\r\n"
    try:
        with _connect(host, port, timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(request)
            response = sock.recv(64)
    except OSError:
        return False
    return response.startswith(b"HTTP/")


def detect_proxy_scheme(host: str, port: int, *, timeout: float = 1.5) -> str | None:
    """返回 ``"socks5"`` / ``"http"``；端口不通或无法识别时返回 ``None``。"""
    if not host or port <= 0 or port > 65535:
        return None
    if _looks_like_socks5(host, port, timeout):
        return "socks5"
    if _looks_like_http(host, port, timeout):
        return "http"
    return None
