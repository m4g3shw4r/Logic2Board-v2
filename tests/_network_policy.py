"""Offline pytest boundary: block external sockets and proxy child HTTP clients locally."""
from __future__ import annotations

import ipaddress
import socket


def _loopback(host: str | bytes | None) -> bool:
    """Accept only explicit loopback addresses or localhost, without resolving DNS."""
    if isinstance(host, bytes):
        host = host.decode("ascii")
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def enforce_offline(monkeypatch) -> None:
    """Confine test sockets to loopback and child HTTP clients to a local closed port."""
    resolve = socket.getaddrinfo
    connect = socket.socket.connect
    connect_ex = socket.socket.connect_ex

    def local_resolve(host, *args, **kwargs):
        if not _loopback(host):
            raise RuntimeError("External network disabled for tests; use network marker and --allow-network")
        return resolve(host, *args, **kwargs)

    def local_connect(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and not _loopback(address[0]):
            raise RuntimeError("External network disabled for tests; use network marker and --allow-network")
        return connect(sock, address)

    def local_connect_ex(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and not _loopback(address[0]):
            raise RuntimeError("External network disabled for tests; use network marker and --allow-network")
        return connect_ex(sock, address)

    monkeypatch.setattr(socket, "getaddrinfo", local_resolve)
    monkeypatch.setattr(socket.socket, "connect", local_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", local_connect_ex)
    # Child processes do not inherit monkeypatches. The repository's HTTP clients
    # honor proxy variables; arbitrary non-HTTP child networking is not sandboxed.
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(name, "")
    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        monkeypatch.setenv(name, "1")
