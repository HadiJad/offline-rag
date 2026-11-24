"""Offline guard: app operations must never open an outbound connection.

The guard patches ``socket.getaddrinfo``, ``socket.socket.connect`` and
``connect_ex`` for the duration of one test. Loopback and Unix-domain sockets are
allowed; any other address raises :class:`OfflineNetworkError`. The tests then
exercise a representative read path (the web UI), the retrieval/evaluation
pipeline and a local listener to prove the guard is not vacuous.
"""

from __future__ import annotations

import ipaddress
import socket
from contextlib import contextmanager
from pathlib import Path

import pytest
from django.conf import settings
from django.test import Client

from apps.evaluation.harness import EvaluationOptions, run_evaluation

ROOT = Path(__file__).resolve().parents[2]
GOLD = ROOT / "tests" / "eval" / "gold_set.json"

_LOOPBACK_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost"}


class OfflineNetworkError(RuntimeError):
    """An outbound socket/DNS operation was attempted."""


def _loopback_host(host: str) -> bool:
    value = str(host or "").strip().strip("[]").casefold()
    if not value or value in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


def _check_address(address) -> None:
    if isinstance(address, (str, bytes, Path)):
        return  # AF_UNIX path
    if isinstance(address, tuple) and address:
        if _loopback_host(str(address[0])):
            return
    raise OfflineNetworkError(f"outbound connection blocked: {address!r}")


@contextmanager
def offline_guard():
    original_getaddrinfo = socket.getaddrinfo
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def guarded_getaddrinfo(host, *args, **kwargs):
        if host is not None and not _loopback_host(str(host)):
            raise OfflineNetworkError(f"outbound DNS blocked: {host!r}")
        return original_getaddrinfo(host, *args, **kwargs)

    def guarded_connect(sock, address):
        if sock.family == socket.AF_UNIX:
            return original_connect(sock, address)
        _check_address(address)
        return original_connect(sock, address)

    def guarded_connect_ex(sock, address):
        if sock.family == socket.AF_UNIX:
            return original_connect_ex(sock, address)
        _check_address(address)
        return original_connect_ex(sock, address)

    socket.getaddrinfo = guarded_getaddrinfo
    socket.socket.connect = guarded_connect
    socket.socket.connect_ex = guarded_connect_ex
    try:
        yield
    finally:
        socket.getaddrinfo = original_getaddrinfo
        socket.socket.connect = original_connect
        socket.socket.connect_ex = original_connect_ex


def test_guard_blocks_outbound_tcp_and_dns():
    with offline_guard():
        sock = socket.socket()
        try:
            with pytest.raises(OfflineNetworkError, match="outbound connection"):
                sock.connect(("203.0.113.1", 80))
        finally:
            sock.close()
        with pytest.raises(OfflineNetworkError, match="outbound DNS"):
            socket.getaddrinfo("example.com", 443)


def test_guard_allows_loopback():
    with offline_guard():
        server = socket.socket()
        client = socket.socket()
        try:
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            client.settimeout(2.0)
            client.connect(server.getsockname())
        finally:
            client.close()
            server.close()


def test_settings_force_offline_mode():
    assert settings.OFFLINE_MODE is True


@pytest.mark.django_db
def test_web_and_evaluation_paths_make_no_network_calls():
    with offline_guard():
        client = Client()
        assert client.get("/health/").status_code == 200
        assert client.get("/").status_code == 200

        report = run_evaluation(GOLD, options=EvaluationOptions())
        metrics = report.metrics()
        assert metrics["retrieval"]["count"] == 14
        assert metrics["unanswerable"]["refusal_rate"] == pytest.approx(1.0)
        assert metrics["exam"]["unmatched_accuracy"] == pytest.approx(1.0)
