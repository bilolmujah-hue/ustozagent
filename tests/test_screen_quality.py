"""2-bosqich: tiniq ekran — katta ko'rinish 1920px q80 4:4:4, kartochka 480px, faol oyna sarlavhasi.

Barcha rasmlar sintetik (Pillow bilan chiziladi) va faqat xotirada — hech narsa diskka yozilmaydi.
"""
import io

from PIL import Image, ImageDraw, ImageFilter, ImageStat

from agent.capture import encode
from agent.client import visible_windows
from server.auth import Teacher, hash_token
from shared import protocol as P

from .conftest import FakePeer


def _ide() -> Image.Image:
    from PIL import ImageFont
    try:
        f = ImageFont.truetype("consola.ttf", 14)
    except OSError:
        f = ImageFont.load_default()
    img = Image.new("RGB", (1920, 1080), (30, 30, 30))
    d = ImageDraw.Draw(img)
    colors = [(86, 156, 214), (206, 145, 120), (78, 201, 176), (212, 212, 212)]
    for i in range(52):
        d.text((300, 40 + i * 19), f"{i:>3}  def funksiya_{i}(x, y): return x * {i} + y  # izoh",
               font=f, fill=colors[i % 4])
    return img


def _sharpness(img: Image.Image) -> float:
    return ImageStat.Stat(img.convert("L").filter(ImageFilter.FIND_EDGES)).var[0]


def _seen_by_teacher(jpeg: bytes, view=(1700, 956)) -> Image.Image:
    return Image.open(io.BytesIO(jpeg)).convert("RGB").resize(view, Image.BILINEAR)


def test_big_view_is_sharp_and_fits_frame_limit():
    src = _ide()
    ref = _sharpness(src.resize((1700, 956), Image.LANCZOS))
    old, *_ = encode(src, 1024, 60)  # 1-bosqichgacha bo'lgan sozlama
    new, w, h = encode(src, P.BIG_WIDTH, P.BIG_QUALITY, P.BIG_SUBSAMPLING)
    old_s, new_s = _sharpness(_seen_by_teacher(old)) / ref, _sharpness(_seen_by_teacher(new)) / ref
    assert (w, h) == (1920, 1080)
    assert old_s < 0.35 and new_s > 0.8, (old_s, new_s)  # o'lchangan: 20% → 88%
    assert len(new) + P.FRAME_HEADER_SIZE < P.MAX_FRAME_BYTES


def test_thumbnail_sharper_but_small():
    src = _ide()
    jpeg, w, h = encode(src, P.THUMB_WIDTH, P.THUMB_QUALITY, P.THUMB_SUBSAMPLING)
    assert (w, h) == (480, 270) and len(jpeg) < 40_000  # 24 noutbuk × 40 KB / 2.5 s ≈ 3 Mbit/s eng yomon holatda


def test_hidpi_screen_downscaled_to_1920():
    jpeg, w, h = encode(Image.new("RGB", (2560, 1600), (20, 20, 20)), P.BIG_WIDTH, P.BIG_QUALITY, P.BIG_SUBSAMPLING)
    assert (w, h) == (1920, 1200)


async def test_big_frame_reaches_viewing_teacher(hub):
    did = await hub.enroll("Aziz", hash_token("1"), "windows")
    ap = FakePeer()
    s = hub.agent_connected(did, ap)
    tp = FakePeer()
    ts = hub.teacher_connected(tp, Teacher(111, "Ustoz"))
    await hub.start_lesson("Ustoz")
    await hub.teacher_command(ts, {"type": "view", "device_id": did})
    assert ap.last("mode")["mode"] == "big"
    jpeg, w, h = encode(_ide(), P.BIG_WIDTH, P.BIG_QUALITY, P.BIG_SUBSAMPLING)
    assert hub.agent_frame(s, P.pack_frame(P.KIND_BIG, 0, w, h, jpeg)) == "ok"
    assert len(tp.frames) == 1 and P.unpack_header(tp.frames[0]).width == 1920


async def test_activity_only_in_lesson_and_only_own_room(hub):
    await hub.add_staff(501, "Ali ustoz")
    g, _ = await hub.create_group("7A", 501)
    mine = await hub.enroll("Aziz", hash_token("1"), "windows", class_id=g["id"])
    other = await hub.enroll("Sardor", hash_token("2"), "windows")
    sa, so = hub.agent_connected(mine, FakePeer()), hub.agent_connected(other, FakePeer())
    pa, padm = FakePeer(), FakePeer()
    ta = hub.teacher_connected(pa, Teacher(501, "Ali ustoz"))
    hub.teacher_connected(padm, Teacher(111, "Admin"))
    msg = {"type": "activity", "app": "chrome.exe", "title": "YouTube — Google Chrome", "windows": ["A", "B"]}
    await hub.agent_text(sa, msg)  # dars yo'q — qabul qilinmaydi
    assert pa.last("activity") is None and mine not in hub.activity
    await hub.teacher_command(ta, {"type": "lesson_start", "members": "all"})
    await hub.agent_text(sa, msg)
    got = pa.last("activity")
    assert got["device_id"] == mine and got["app"] == "chrome.exe" and got["windows"] == ["A", "B"]
    assert padm.last("activity") is None  # boshqa xona ko'rmaydi
    await hub.agent_text(so, msg)  # admin xonasida dars yo'q
    assert padm.last("activity") is None
    # yangi ochilgan panel ham ko'radi (state ichida)
    assert [d for d in hub.device_list(501) if d["id"] == mine][0]["activity"]["app"] == "chrome.exe"
    await hub.teacher_command(ta, {"type": "lesson_stop"})
    assert mine not in hub.activity  # dars tugashi bilan o'chadi


def test_visible_windows_filter():
    assert visible_windows(["Program Manager", "Code", "Code", "", "  YouTube   —  Chrome "]) == ["Code", "YouTube — Chrome"]
    assert len(visible_windows([f"w{i}" for i in range(30)])) == 12


async def test_big_frames_latest_only_on_slow_teacher():
    """Sekin ulanishda katta kadrlar navbatda yig'ilmaydi: faqat eng oxirgisi yuboriladi."""
    from server.peers import WsPeer

    sent: list[bytes] = []

    class SlowWs:
        async def send_bytes(self, data):
            sent.append(data)

        async def send_text(self, text):
            pass

    peer = WsPeer(SlowWs())
    for i in range(5):
        peer.send_big(bytes([i]) * 10)
    assert peer.queue.qsize() == 1 and peer.dropped_frames == 4
    peer.close()
    await peer.writer()
    assert sent == [bytes([4]) * 10]
