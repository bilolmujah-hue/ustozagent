"""/download: GitHub Releases dan .exe olish va keshlash (soxta GitHub — tarmoqsiz), QR, /api/invite."""
import httpx
from fastapi.testclient import TestClient

from server import download as D
from server.main import create_app

from .conftest import FakeNotifier, make_init_data, make_settings

EXE_V1 = b"MZ" + b"1" * 5000
EXE_V2 = b"MZ" + b"2" * 6000


class FakeGitHub:
    def __init__(self):
        self.tag, self.exe, self.calls, self.fail = "v1.0.0", EXE_V1, [], False

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request.url.path)
        if self.fail:
            return httpx.Response(502)
        assert request.headers["authorization"] == "Bearer tok"
        if request.url.path.endswith("/releases/latest"):
            return httpx.Response(200, json={"tag_name": self.tag, "assets": [
                {"id": 7, "name": "SinfNazorat-windows.zip", "size": 10},
                {"id": 9, "name": "SinfNazorat.exe", "size": len(self.exe)}]})
        if request.url.path.endswith("/releases/assets/9"):
            assert request.headers["accept"] == "application/octet-stream"
            return httpx.Response(200, content=self.exe)
        return httpx.Response(404)


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


async def test_fetch_cache_and_update(tmp_path):
    gh, clock = FakeGitHub(), Clock()
    dl = D.AgentDownloads(make_settings(github_token="tok"), tmp_path / "agent", httpx.MockTransport(gh.handler), clock)
    c = await dl.latest()
    assert c.tag == "v1.0.0" and c.path.read_bytes() == EXE_V1
    n = len(gh.calls)
    await dl.latest()  # 10 daqiqa ichida GitHub qayta so'ralmaydi
    assert len(gh.calls) == n
    clock.t += D.CHECK_EVERY_S + 1
    await dl.latest()  # tag o'zgarmagan — qayta yuklanmaydi
    assert gh.calls[-1].endswith("/releases/latest")
    gh.tag, gh.exe = "v1.1.0", EXE_V2
    clock.t += D.CHECK_EVERY_S + 1
    c = await dl.latest()
    assert c.tag == "v1.1.0" and c.path.read_bytes() == EXE_V2
    assert [p.name for p in (tmp_path / "agent").iterdir()] == ["SinfNazorat-v1.1.0.exe"]
    # GitHub ishlamasa — keshdagisi
    gh.fail = True
    clock.t += D.CHECK_EVERY_S + 1
    c = await dl.latest()
    assert c.tag == "v1.1.0" and dl.last_error
    # server qayta ishga tushdi, GitHub yo'q — Volume dagi kesh
    dl2 = D.AgentDownloads(make_settings(github_token="tok"), tmp_path / "agent", httpx.MockTransport(gh.handler))
    assert (await dl2.latest()).tag == "v1.1.0"


async def test_not_configured(tmp_path):
    dl = D.AgentDownloads(make_settings(github_token=""), tmp_path / "agent")
    assert not dl.configured and await dl.latest() is None


def test_invite_text_and_qr():
    s = make_settings(public_url="https://ustozagent-production.up.railway.app")
    text = D.invite_text(s)
    assert "https://ustozagent-production.up.railway.app/download" in text
    assert "More info" in text and "Run anyway" in text and len(text) <= 1024
    assert D.qr_png(D.download_url(s))[:8] == b"\x89PNG\r\n\x1a\n"


def test_endpoints(tmp_path):
    gh = FakeGitHub()
    settings = make_settings(database_path=str(tmp_path / "x.db"), github_token="tok",
                             public_url="https://example.up.railway.app")
    app = create_app(settings, notifier=FakeNotifier(), start_bot=False)
    with TestClient(app) as c:
        app.state.downloads.transport = httpx.MockTransport(gh.handler)
        r = c.get("/download")
        assert r.status_code == 200 and r.content == EXE_V1
        assert 'filename="SinfNazorat.exe"' in r.headers["content-disposition"]
        assert c.get("/d", follow_redirects=False).headers["location"] == "/download"
        assert c.get("/download/qr.png").headers["content-type"] == "image/png"
        assert c.get("/api/invite").status_code == 401
        inv = c.get("/api/invite", headers={"X-Telegram-Init-Data": make_init_data()}).json()
        assert inv["ready"] and inv["version"] == "v1.0.0" and inv["url"].endswith("/download")
        # kesh Volume (DATABASE_PATH yonida) da
        assert (tmp_path / "agent" / "SinfNazorat-v1.0.0.exe").exists()
        assert r.headers["x-agent-version"] == "v1.0.0"
        info = c.get("/download/info").json()  # ochiq: qaysi versiya tarqatilyapti
        assert info == {"version": "v1.0.0", "ready": True, "configured": True, "error": None}


def test_safe_error_hides_urls():
    assert D.safe_error("") is None
    out = D.safe_error("Client error '404' for url 'https://api.github.com/repos/a/b/releases/latest'")
    assert "github.com" not in out and "<url>" in out


def test_download_not_configured(tmp_path):
    app = create_app(make_settings(database_path=str(tmp_path / "x.db"), github_token=""),
                     notifier=FakeNotifier(), start_bot=False)
    with TestClient(app) as c:
        r = c.get("/download")
        assert r.status_code == 503 and "GITHUB_TOKEN" in r.text
