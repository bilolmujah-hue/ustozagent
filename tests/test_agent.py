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


def test_change_key_detects_change_ignores_noise():
    assert change_key(_img(100)) == change_key(_img(100))
    assert change_key(_img(100)) == change_key(_img(100, noise=1))  # mayda shovqin
    assert change_key(_img(100)) != change_key(_img(600))


def test_encode_resizes_and_is_jpeg():
    data, w, h = encode(_img(100), 320, 45)
    assert (w, h) == (320, 180) and data[:2] == b"\xff\xd8"
    assert len(data) < 30_000
    data, w, h = encode(Image.new("RGB", (200, 100)), 320, 45)
    assert (w, h) == (200, 100)  # kichik rasm kattalashtirilmaydi
