"""backend/net.py: IPv4 first, IPv6 never removed. No real network: a fake getaddrinfo."""

import socket

import pytest

from backend import net

V4A = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 443))
V4B = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("2.2.2.2", 443))
V6A = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:db8::1", 443, 0, 0))
V6B = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:db8::2", 443, 0, 0))


@pytest.fixture
def fake_dns(monkeypatch):
    answers = {"both": [V6A, V6B, V4A, V4B], "v6only": [V6A, V6B]}
    net.uninstall()
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: list(answers[host]))
    yield
    net.uninstall()


def test_ipv4_comes_first_and_each_family_keeps_its_order(fake_dns):
    assert net.install(True)
    assert socket.getaddrinfo("both", 443) == [V4A, V4B, V6A, V6B]


def test_an_ipv6_only_host_still_gets_all_its_addresses(fake_dns):
    net.install(True)
    assert socket.getaddrinfo("v6only", 443) == [V6A, V6B]


def test_switched_off_changes_nothing(fake_dns):
    before = socket.getaddrinfo
    assert not net.install(False)
    assert socket.getaddrinfo is before
    assert socket.getaddrinfo("both", 443) == [V6A, V6B, V4A, V4B]


def test_installing_twice_wraps_once(fake_dns):
    net.install(True)
    wrapped = socket.getaddrinfo
    net.install(True)
    assert socket.getaddrinfo is wrapped
    assert socket.getaddrinfo("both", 443) == [V4A, V4B, V6A, V6B]


def test_sort_removes_nothing():
    assert net.sort_ipv4_first([]) == []
    assert sorted(map(str, net.sort_ipv4_first([V6A, V4A]))) == sorted(map(str, [V6A, V4A]))
