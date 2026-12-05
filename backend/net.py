"""Prefer IPv4 when a host has both IPv4 and IPv6 addresses.

WHY: on this PC IPv6 connections hang (measured 5 Dec 2026: every IPv6 connect timed out, IPv4
answered in 20-80 ms). DNS lists IPv6 first for Google and Groq, so:
- the Groq SDK waited 5 s on each of 2 IPv6 addresses: the first answer took 10.9 s;
- the Google client (httplib2) gave up after the first IPv6 timeout, without trying IPv4, so the
  briefing's calendar and mail failed.

HOW: socket.getaddrinfo is wrapped once, so its answers come back with IPv4 first. Nothing is
removed: on an IPv6-only network the IPv6 addresses are still all there. Groq (httpx), requests
and httplib2 all ask socket.getaddrinfo, so one wrapper covers them all.

Switch: DAS_PREFER_IPV4 in .env (default 1). 0 leaves socket.getaddrinfo untouched.
"""

import socket

_original = None        # the real socket.getaddrinfo, once install() has wrapped it


def sort_ipv4_first(infos):
    """IPv4 entries first, then everything else, each in the order it came. Removes nothing."""
    infos = list(infos)
    ipv4 = [info for info in infos if info[0] == socket.AF_INET]
    others = [info for info in infos if info[0] != socket.AF_INET]
    return ipv4 + others


def _getaddrinfo_ipv4_first(*args, **kwargs):
    return sort_ipv4_first(_original(*args, **kwargs))


def install(enabled=True):
    """Wrap socket.getaddrinfo (once). Returns True if the wrapper is in place."""
    global _original
    if not enabled:
        return False
    if _original is None:
        _original = socket.getaddrinfo
        socket.getaddrinfo = _getaddrinfo_ipv4_first
    return True


def uninstall():
    """Put the real socket.getaddrinfo back (for tests)."""
    global _original
    if _original is not None:
        socket.getaddrinfo = _original
        _original = None
