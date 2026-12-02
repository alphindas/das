"""Web tools: search with Tavily (free tier), and read a page as plain text.

Everything these return is untrusted text from the internet. The executor wraps it with
the guard and sets the turn's "untrusted" flag.
"""

import ipaddress
import re
import socket
import time
from urllib.parse import urljoin, urlsplit

import requests

from backend import config
from backend.tools.base import Tool, ToolError

TAVILY_URL = "https://api.tavily.com/search"
USER_AGENT = "DAS-personal-assistant/0.4"
MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 5
TOTAL_SECONDS = 15
ALLOWED_PORTS = (None, 80, 443)
TEXT_TYPES = ("text/", "application/xhtml+xml", "application/xml", "application/json")


# ---------- search ----------
def format_results(results):
    lines = []
    for number, item in enumerate(results[:5], start=1):
        snippet = " ".join(str(item.get("content", "")).split())[:300]
        lines.append(f"{number}. {item.get('title', '(no title)')}\n   {item.get('url', '')}\n   {snippet}")
    return "\n".join(lines) or "(no results)"


def web_search(query):
    key = config.get_key("TAVILY_API_KEY")
    if not key:
        raise ToolError("Web search is not set up: TAVILY_API_KEY is missing in .env.")
    try:
        r = requests.post(
            TAVILY_URL,
            headers={"Authorization": f"Bearer {key}"},
            json={"query": query, "max_results": 5, "search_depth": "basic"},
            timeout=15,
        )
    except requests.RequestException as e:
        raise ToolError(f"Web search failed: {type(e).__name__}.") from None
    if r.status_code in (401, 403):
        raise ToolError("Web search key was rejected.")
    if r.status_code == 429 or r.status_code == 432:
        raise ToolError("The monthly free search limit is used up.")
    if not r.ok:
        raise ToolError(f"Web search failed (HTTP {r.status_code}).")
    return format_results(r.json().get("results", []))


# ---------- reading a page, without letting it reach our own network ----------
def _is_public(address):
    address = address.split("%")[0]                  # IPv6 zone id
    ip = ipaddress.ip_address(address)
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped                          # ::ffff:127.0.0.1 is just 127.0.0.1
    return ip.is_global                              # False for private, loopback, link-local, CGNAT...


def check_public_url(url):
    """Raise ToolError unless the URL is plain http(s) to a host whose addresses are ALL
    public. The hostname is resolved here, so "localhost", "127.1" or a name that points
    to 192.168.x.x is refused too."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise ToolError("Only http and https addresses can be read.")
    if not parts.hostname or parts.username or parts.password:
        raise ToolError("That address is not allowed.")
    try:
        port = parts.port
    except ValueError:
        raise ToolError("That address is not allowed.") from None
    if port not in ALLOWED_PORTS:
        raise ToolError("Only the normal web ports can be read.")
    try:
        infos = socket.getaddrinfo(parts.hostname, port or (443 if parts.scheme == "https" else 80),
                                   type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise ToolError("Could not find that website.") from None
    addresses = {info[4][0] for info in infos}
    if not addresses or not all(_is_public(a) for a in addresses):
        raise ToolError("That address points to this PC or a private network, so it is not allowed.")
    return parts


def _peer_is_public(response):
    """After connecting, check who we really reached (guards against a name that changed
    between our check and the connection). Best effort: skipped if urllib3 hides the socket."""
    try:
        peer = response.raw._connection.sock.getpeername()[0]
    except Exception:
        return True
    return _is_public(peer)


def fetch(url):
    """GET a page, following redirects by hand so every hop is checked. Returns (final_url, html)."""
    deadline = time.monotonic() + TOTAL_SECONDS
    session = requests.Session()
    for _ in range(MAX_REDIRECTS + 1):
        check_public_url(url)
        try:
            response = session.get(url, headers={"User-Agent": USER_AGENT}, timeout=(5, 10),
                                   stream=True, allow_redirects=False)
        except requests.RequestException as e:
            raise ToolError(f"Could not load the page: {type(e).__name__}.") from None
        try:
            if not _peer_is_public(response):
                raise ToolError("That address points to this PC or a private network, so it is not allowed.")
            if response.is_redirect or response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("Location")
                if not location:
                    raise ToolError("The page redirected nowhere.")
                url = urljoin(url, location)
                continue
            if not response.ok:
                raise ToolError(f"The page returned HTTP {response.status_code}.")
            kind = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
            if not kind.startswith(TEXT_TYPES):
                raise ToolError(f"That is not a text page ({kind or 'unknown type'}).")
            data = b""
            for chunk in response.iter_content(16384):
                data += chunk
                if len(data) >= MAX_DOWNLOAD_BYTES or time.monotonic() > deadline:
                    break
            encoding = response.encoding or "utf-8"
            return url, data.decode(encoding, errors="replace")
        finally:
            response.close()
    raise ToolError("Too many redirects.")


def page_to_text(html):
    import trafilatura
    text = trafilatura.extract(html, include_comments=False, include_tables=True)
    if not text:   # trafilatura found no article: crude fallback
        text = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
        text = re.sub(r"(?s)<[^>]+>", " ", text)
    return re.sub(r"\s+\n", "\n", re.sub(r"[ \t]+", " ", text)).strip()


def read_page(url):
    final_url, html = fetch(url)
    text = page_to_text(html)
    return text or "(the page has no readable text)"


TOOLS = [
    Tool(
        name="web_search", group="web", risk="read", icon="browser", func=web_search,
        description=("Search the web. Use it for news, current events, prices, scores, weather, who "
                     "holds an office, or anything that may have changed since your training."),
        parameters={"type": "object", "properties": {
            "query": {"type": "string", "maxLength": 300}}, "required": ["query"]},
        describe=lambda a: f"Search the web for {a['query']}",
        untrusted_output=True, source=lambda a: "web search results", sends_out=True,
    ),
    Tool(
        name="read_page", group="web", risk="read", icon="browser", func=read_page,
        description="Download a web page (http or https address) and read its text.",
        parameters={"type": "object", "properties": {
            "url": {"type": "string", "maxLength": 500}}, "required": ["url"]},
        describe=lambda a: f"Read the page {a['url']}",
        untrusted_output=True, source=lambda a: f"web page {a['url']}", sends_out=True,
    ),
]
