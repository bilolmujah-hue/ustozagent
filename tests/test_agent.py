"""Agentning platformaga bog'liq bo'lmagan qismlari."""
from PIL import Image, ImageDraw

from agent import config
from agent.capture import change_key, encode


def test_ws_url():
    assert config.ws_url("https://a.up.railway.app/") == "wss://a.up.railway.app/ws/agent"
    assert config.ws_url("http://127.0.0.1:8000") == "ws://127.0.0.1:8000/ws/agent"


def test_config_roundtrip(tmp_path):
    p = tmp_path / "SinfNazorat" / "config.json"
    assert not config.load(p).enrolled
    config.save(config.AgentConfig(server_url="https://x", device_id=5, token="t", name="Vali"), p)
    cfg = config.load(p)
    assert cfg.enrolled and cfg.device_id == 5 and cfg.effective_server == "https://x"
    config.clear_credentials(p)
    cfg = config.load(p)
    assert not cfg.enrolled and cfg.server_url == "https://x"


def test_config_corrupt(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("{buzilgan", encoding="utf-8")
    assert not config.load(p).enrolled


def _img(x: int, noise: int = 0) -> Image.Image:
    img = Image.new("RGB", (1280, 720), (30 + noise, 30, 30))
    ImageDraw.Draw(img).rectangle([x, 200, x + 300, 500], fill=(200, 50, 50))
    return img


def test_change_key_detects_change():
    assert change_key(_img(100)) == change_key(_img(100))
    assert change_key(_img(100)) != change_key(_img(600))


def _code(lines: list[str]) -> Image.Image:
    from PIL import ImageFont
    try:
        f = ImageFont.truetype("consola.ttf", 14)
    except OSError:
        f = ImageFont.load_default()
    img = Image.new("RGB", (1920, 1080), (30, 30, 30))
    d = ImageDraw.Draw(img)
    for i, t in enumerate(lines):
        d.text((300, 40 + i * 19), t, font=f, fill=(212, 212, 212))
    return img


def test_change_key_sees_single_character():
    """Ustoz katta ko'rinishda kod yozilishini kuzatadi: bitta belgi o'zgarsa ham yangi kadr ketishi kerak.
    (Eski 32×18 xesh bu holatlarning birortasini ham sezmasdi.)"""
    base = ["def foo(x): return x * 2  # izoh"] * 40
    k0 = change_key(_code(base))
    changed = 0
    for i in range(0, 40, 4):
        lines = list(base)
        lines[i] = lines[i].replace("x * 2", "x * 3")
        changed += change_key(_code(lines)) != k0
    assert changed == 10


def test_encode_resizes_and_is_jpeg():
    data, w, h = encode(_img(100), 320, 45)
    assert (w, h) == (320, 180) and data[:2] == b"\xff\xd8"
    assert len(data) < 30_000
    big, w, h = encode(_code(["print('salom')"] * 40), 1920, 80, 0)
    assert (w, h) == (1920, 1080) and len(big) < 900 * 1024  # 1920 da kichraytirilmaydi
    data, w, h = encode(Image.new("RGB", (200, 100)), 320, 45)
    assert (w, h) == (200, 100)  # kichik rasm kattalashtirilmaydi


def test_keyhook_rules():
    from agent.windows.keyhook import VK_ESCAPE, VK_F4, VK_LWIN, VK_TAB, should_block
    assert should_block(VK_LWIN, False, False)
    assert should_block(VK_TAB, alt=True, ctrl=False)       # Alt+Tab
    assert should_block(VK_F4, alt=True, ctrl=False)        # Alt+F4
    assert should_block(VK_ESCAPE, alt=True, ctrl=False)    # Alt+Esc
    assert should_block(VK_ESCAPE, alt=False, ctrl=True)    # Ctrl+Esc / Ctrl+Shift+Esc
    assert not should_block(VK_TAB, alt=False, ctrl=False)  # oddiy Tab
    assert not should_block(0x41, alt=False, ctrl=False)    # 'A'
    assert not should_block(VK_F4, alt=False, ctrl=False)


def test_drop_foreign_server(monkeypatch):
    from agent import build_info, main
    from agent.config import AgentConfig
    monkeypatch.setattr(build_info, "SERVER_URL", "https://sinf.example.uz")
    stale = AgentConfig(server_url="http://127.0.0.1:9", device_id=5, token="t", name="Ali")
    fresh = main.drop_foreign_server(stale)
    assert not fresh.enrolled and fresh.effective_server == "https://sinf.example.uz"
    same = AgentConfig(server_url="https://sinf.example.uz/", device_id=5, token="t")
    assert main.drop_foreign_server(same) is same
    plain = AgentConfig(device_id=5, token="t")              # server_url yozilmagan — .exe dagi manzil
    assert main.drop_foreign_server(plain) is plain
    monkeypatch.setattr(build_info, "SERVER_URL", "")         # dev build: config dagi manzil kerak
    assert main.drop_foreign_server(stale) is stale


def test_share_fit_and_decoder():
    """Ustoz ekrani: nisbat saqlanadi, dekoder faqat eng oxirgi kadrni ishlaydi."""
    import io
    import threading

    from PIL import Image

    from agent.ui_share import ShareDecoder, fit
    assert fit(Image.new("RGB", (1600, 900)), 1920, 1200).size == (1920, 1080)
    assert fit(Image.new("RGB", (1600, 1000)), 1366, 768).size == (1229, 768)
    got, done = [], threading.Event()
    dec = ShareDecoder(lambda imgs: (got.append([im.size for im in imgs]), done.set()))
    dec.set_sizes([(800, 450), (1024, 768)])
    buf = io.BytesIO()
    Image.new("RGB", (1600, 900), (10, 20, 30)).save(buf, "JPEG")
    dec.submit(buf.getvalue())
    assert done.wait(5)
    assert got[0] == [(800, 450), (1024, 576)]


def test_lock_background_corners_clean():
    from agent import ui_theme as th
    from agent.ui_tk import LOCK_BG, _lock_background
    img = _lock_background(640, 360, 320, 158, 1.0)
    rgb = th._rgb(LOCK_BG)
    assert img.getpixel((10, 10)) == rgb and img.getpixel((630, 350)) == rgb
    assert img.getpixel((320, 100)) != rgb  # markazda nur/belgi
