"""PC tool limits (folders, programs, apps, sites) and web tool limits (private networks)."""

import os
import socket
import subprocess

import pytest

from backend import config
from backend.tools import pc, web
from backend.tools.base import ToolError, validate_args
from backend.tools.registry import all_tools

# ---------------------------------------------------------------- open_path
@pytest.fixture
def folders(tmp_path, monkeypatch):
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    (allowed / "notes.txt").write_text("hi")
    (outside / "secret.txt").write_text("no")
    monkeypatch.setattr(config, "ALLOWED_FOLDERS", [allowed])
    opened = []
    monkeypatch.setattr(pc.os, "startfile", lambda p: opened.append(str(p)), raising=False)
    return allowed, outside, opened


def test_open_file_inside_allowed_folder(folders):
    allowed, _, opened = folders
    assert "Opened" in pc.open_path(str(allowed / "notes.txt"))
    assert opened == [str((allowed / "notes.txt").resolve())]


def test_dotdot_cannot_escape(folders):
    allowed, outside, opened = folders
    sneaky = str(allowed / ".." / "outside" / "secret.txt")
    with pytest.raises(ToolError, match="outside"):
        pc.open_path(sneaky)
    assert opened == []


def test_path_outside_is_refused(folders):
    _, outside, _ = folders
    with pytest.raises(ToolError, match="outside"):
        pc.open_path(str(outside / "secret.txt"))


def test_a_sibling_folder_with_the_same_prefix_is_not_inside(folders, tmp_path):
    allowed, _, _ = folders
    lookalike = tmp_path / "allowed-evil"
    lookalike.mkdir()
    with pytest.raises(ToolError, match="outside"):
        pc.open_path(str(lookalike))


def test_junction_pointing_outside_is_resolved_and_refused(folders):
    allowed, outside, opened = folders
    link = allowed / "innocent"
    result = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                            capture_output=True, text=True)
    if result.returncode != 0:
        pytest.skip("cannot create a junction here")
    with pytest.raises(ToolError, match="outside"):
        pc.open_path(str(link / "secret.txt"))
    with pytest.raises(ToolError, match="outside"):
        pc.open_path(str(link))
    assert opened == []


def test_symlink_pointing_outside_is_resolved_and_refused(folders):
    allowed, outside, opened = folders
    link = allowed / "link.txt"
    try:
        os.symlink(outside / "secret.txt", link)
    except OSError:
        pytest.skip("symlinks need developer mode or admin on this PC")
    with pytest.raises(ToolError, match="outside"):
        pc.open_path(str(link))


@pytest.mark.parametrize("extension", sorted(pc.BLOCKED_EXTENSIONS))
def test_every_blocked_extension_is_refused(folders, extension):
    allowed, _, opened = folders
    program = allowed / f"thing{extension}"
    program.write_text("x")
    with pytest.raises(ToolError, match="never opens"):
        pc.open_path(str(program))
    assert opened == []


def test_blocked_extension_check_ignores_case(folders):
    allowed, _, _ = folders
    (allowed / "RUN.EXE").write_text("x")
    with pytest.raises(ToolError):
        pc.open_path(str(allowed / "RUN.EXE"))


def test_the_requested_blocked_extensions_are_all_present():
    wanted = ".exe .bat .cmd .ps1 .vbs .js .msi .lnk .scr .py .pyw .hta .cpl .reg .jar .com .wsf .vbe .jse .msc .appref-ms"
    assert set(wanted.split()) <= pc.BLOCKED_EXTENSIONS


def test_missing_relative_stream_and_network_paths_are_refused(folders):
    allowed, _, _ = folders
    for bad in (str(allowed / "nope.txt"), "notes.txt", "..\\..\\Windows", str(allowed / "notes.txt") + ":evil.exe",
                "\\\\server\\share\\file.txt", "", "   "):
        with pytest.raises(ToolError):
            pc.open_path(bad)


def test_shortcut_names_work_for_user_folders(monkeypatch, tmp_path):
    (tmp_path / "Downloads").mkdir()
    monkeypatch.setattr(pc.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(config, "ALLOWED_FOLDERS", [tmp_path])
    monkeypatch.setattr(pc.os, "startfile", lambda p: None, raising=False)
    assert "Downloads" in pc.open_path("Downloads")


def test_allowed_folders_setting_adds_to_the_defaults(monkeypatch):
    monkeypatch.setenv("DAS_ALLOWED_FOLDERS", 'D:/projects; "D:/notes" ;;')
    folders = config._folders_from_env()
    assert config.PROJECT_DIR in folders
    assert [str(f) for f in folders[2:]] == [str(pc.Path("D:/projects")), str(pc.Path("D:/notes"))]
    monkeypatch.delenv("DAS_ALLOWED_FOLDERS")
    assert len(config._folders_from_env()) == 2


# ---------------------------------------------------------------- apps and sites
def schema_of(name):
    return {t.name: t for t in all_tools()}[name].parameters


def test_only_the_six_apps_can_be_opened():
    assert set(pc.APPS) == {"notepad", "calculator", "explorer", "chrome", "vscode", "settings"}   # no WhatsApp app
    for bad in ("cmd", "powershell", "C:\\Windows\\System32\\cmd.exe", "chrome --remote-debugging-port=1"):
        with pytest.raises(ToolError):
            validate_args(schema_of("open_app"), {"app": bad})


def test_open_site_opens_only_the_fixed_addresses(monkeypatch):
    opened = []
    monkeypatch.setattr(pc.webbrowser, "open", lambda url: opened.append(url) or True)
    for site, url in {"google": "https://www.google.com", "youtube": "https://www.youtube.com",
                      "facebook": "https://www.facebook.com", "instagram": "https://www.instagram.com",
                      "gmail": "https://mail.google.com", "mail": "https://mail.google.com",
                      "whatsapp": "https://web.whatsapp.com"}.items():
        validate_args(schema_of("open_site"), {"site": site})
        pc.open_site(site)
        assert opened[-1] == url


def test_open_site_refuses_any_url_from_the_model():
    for bad in ("https://evil.example", "http://127.0.0.1:8765", "www.google.com", "google.com/../x",
                "javascript:alert(1)", "file:///C:/Windows/System32/calc.exe"):
        with pytest.raises(ToolError):
            validate_args(schema_of("open_site"), {"site": bad})
    with pytest.raises(ToolError):
        validate_args(schema_of("open_site"), {"site": "google", "url": "https://evil.example"})


def test_tool_risks_and_untrusted_flags():
    tools = {t.name: t for t in all_tools()}
    assert tools["web_search"].risk == "read" and tools["web_search"].untrusted_output
    assert tools["read_page"].risk == "read" and tools["read_page"].untrusted_output
    assert tools["read_clipboard"].untrusted_output
    for name in ("open_app", "open_site", "open_path", "volume", "screenshot", "write_clipboard"):
        assert tools[name].risk == "local"


# ---------------------------------------------------------------- web: private networks
@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8765/ws", "http://127.0.0.1/", "http://localhost/", "http://[::1]/",
    "http://192.168.1.1/", "http://10.0.0.5/", "http://172.16.0.1/", "http://169.254.169.254/latest/meta-data",
    "http://0.0.0.0/", "http://[::ffff:127.0.0.1]/", "http://2130706433/", "http://0x7f.1/",
    "http://100.64.0.1/", "file:///C:/Windows/win.ini", "ftp://example.com/", "gopher://x/",
    "http://user:pass@example.com/", "https://example.com:8765/", "javascript:alert(1)", "http:///nohost",
])
def test_private_and_odd_addresses_are_refused(url):
    with pytest.raises(ToolError):
        web.check_public_url(url)


@pytest.fixture
def fake_dns(monkeypatch):
    table = {"public.example": "93.184.216.34", "evil.example": "127.0.0.1",
             "router.example": "192.168.0.1", "mixed.example": ["93.184.216.34", "10.0.0.1"]}

    def getaddrinfo(host, port, *args, **kwargs):
        if host not in table:
            return socket.getaddrinfo.__wrapped__(host, port) if hasattr(socket.getaddrinfo, "__wrapped__") \
                else real(host, port, *args, **kwargs)
        addresses = table[host] if isinstance(table[host], list) else [table[host]]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in addresses]
    real = socket.getaddrinfo
    monkeypatch.setattr(web.socket, "getaddrinfo", getaddrinfo)


def test_hostname_is_resolved_and_all_addresses_must_be_public(fake_dns):
    assert web.check_public_url("https://public.example/page").hostname == "public.example"
    for host in ("evil.example", "router.example", "mixed.example"):
        with pytest.raises(ToolError, match="private network"):
            web.check_public_url(f"http://{host}/")


class FakeResponse:
    def __init__(self, status=200, headers=None, body=b"<html><body><p>Hello world page</p></body></html>"):
        self.status_code, self.headers, self.body = status, headers or {"Content-Type": "text/html"}, body
        self.encoding, self.closed = "utf-8", False
        self.is_redirect = status in (301, 302, 303, 307, 308)
        self.ok = status < 400

    def iter_content(self, size):
        yield self.body

    def close(self):
        self.closed = True


def serve(monkeypatch, responses):
    """Make requests.Session.get return these responses in order; remember the URLs asked."""
    asked = []

    def get(self, url, **kwargs):
        assert kwargs["allow_redirects"] is False          # we follow redirects ourselves
        asked.append(url)
        return responses[len(asked) - 1]
    monkeypatch.setattr(web.requests.Session, "get", get)
    return asked


def test_redirect_to_our_own_websocket_is_refused(fake_dns, monkeypatch):
    asked = serve(monkeypatch, [FakeResponse(302, {"Location": "http://127.0.0.1:8765/ws"})])
    with pytest.raises(ToolError):
        web.read_page("https://public.example/start")
    assert asked == ["https://public.example/start"]      # the second request was never made


def test_redirect_to_a_name_that_points_at_the_router_is_refused(fake_dns, monkeypatch):
    asked = serve(monkeypatch, [FakeResponse(301, {"Location": "http://router.example/admin"})])
    with pytest.raises(ToolError, match="private network"):
        web.read_page("https://public.example/start")
    assert len(asked) == 1


def test_every_hop_is_checked_and_good_redirects_work(fake_dns, monkeypatch):
    asked = serve(monkeypatch, [
        FakeResponse(302, {"Location": "/second"}),
        FakeResponse(307, {"Location": "https://public.example/third"}),
        FakeResponse(200)])
    assert "Hello world page" in web.read_page("https://public.example/first")
    assert asked == ["https://public.example/first", "https://public.example/second",
                     "https://public.example/third"]


def test_redirect_loops_stop(fake_dns, monkeypatch):
    serve(monkeypatch, [FakeResponse(302, {"Location": "/again"}) for _ in range(10)])
    with pytest.raises(ToolError, match="Too many redirects"):
        web.read_page("https://public.example/")


def test_non_text_and_error_pages_are_refused(fake_dns, monkeypatch):
    serve(monkeypatch, [FakeResponse(200, {"Content-Type": "application/zip"})])
    with pytest.raises(ToolError, match="not a text page"):
        web.read_page("https://public.example/a.zip")
    serve(monkeypatch, [FakeResponse(404)])
    with pytest.raises(ToolError, match="404"):
        web.read_page("https://public.example/missing")


def test_connection_to_a_private_peer_is_refused(fake_dns, monkeypatch):
    """The name looked public, but the connection went to a private address."""
    class Sock:
        def getpeername(self):
            return ("10.1.2.3", 443)
    response = FakeResponse(200)
    response.raw = type("Raw", (), {"_connection": type("C", (), {"sock": Sock()})()})()
    serve(monkeypatch, [response])
    with pytest.raises(ToolError, match="private network"):
        web.read_page("https://public.example/")
    assert response.closed


# ---------------------------------------------------------------- web: search
class FakePost:
    def __init__(self, status=200, payload=None):
        self.status_code, self.ok, self._payload = status, status < 400, payload or {}

    def json(self):
        return self._payload


def test_search_uses_the_key_from_env_and_formats_results(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "test-key-123")
    seen = {}

    def post(url, headers, json, timeout):
        seen.update(url=url, headers=headers, json=json)
        return FakePost(200, {"results": [{"title": f"T{i}", "url": f"https://e.example/{i}",
                                           "content": "snippet " * 100} for i in range(8)]})
    monkeypatch.setattr(web.requests, "post", post)
    text = web.web_search("kerala news")
    assert seen["headers"] == {"Authorization": "Bearer test-key-123"}
    assert seen["json"]["query"] == "kerala news" and seen["json"]["max_results"] == 5
    assert text.count("https://e.example/") == 5 and "T0" in text and "T5" not in text
    assert max(len(line) for line in text.splitlines()) < 330


def test_search_without_a_key_or_with_errors_is_a_tool_error(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.setattr(config, "get_key", lambda name: None)
    with pytest.raises(ToolError, match="TAVILY_API_KEY"):
        web.web_search("x")
    monkeypatch.setattr(config, "get_key", lambda name: "k")
    for status, message in ((401, "rejected"), (429, "limit"), (500, "500")):
        monkeypatch.setattr(web.requests, "post", lambda *a, _s=status, **k: FakePost(_s))
        with pytest.raises(ToolError, match=message):
            web.web_search("x")


def test_open_site_says_nothing_opened_when_the_browser_did_not_start(monkeypatch):
    monkeypatch.setattr(pc.webbrowser, "open", lambda url: False)
    with pytest.raises(ToolError) as error:
        pc.open_site("whatsapp")
    assert "Nothing was opened" in str(error.value)


def test_open_site_survives_a_browser_that_raises(monkeypatch):
    def boom(url):
        raise OSError("no browser")
    monkeypatch.setattr(pc.webbrowser, "open", boom)
    with pytest.raises(ToolError):
        pc.open_site("google")


def test_open_whatsapp_opens_whatsapp_web_only(monkeypatch):
    opened = []
    monkeypatch.setattr(pc.webbrowser, "open", lambda url: opened.append(url) or True)
    assert pc.open_site("whatsapp") == "Opened whatsapp in the browser."
    assert opened == ["https://web.whatsapp.com"]
    assert "whatsapp" in schema_of("open_site")["properties"]["site"]["enum"]
    assert "വാട്സ്ആപ്പ്" in next(t for t in pc.TOOLS if t.name == "open_site").description
