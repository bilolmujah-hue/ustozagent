"""Soxta agentlar uchun sintetik "ekran" sahnalari (IDE, brauzer, slayd, Scratch, hujjat, YouTube).

Faqat Pillow bilan chiziladi — haqiqiy ekran olinmaydi. Harakatlanuvchi element (soat, kursor) bor, shuning uchun
o'zgarishni aniqlash ishlaydi; static=True bo'lsa kadr har doim bir xil.
"""
from __future__ import annotations

import math
import random
import time

from PIL import Image, ImageChops, ImageDraw, ImageFont

W, H = 1280, 720
_fonts: dict = {}


def font(size: int, mono: bool = False):
    key = (size, mono)
    if key not in _fonts:
        names = (["consola.ttf", "DejaVuSansMono.ttf"] if mono else ["segoeui.ttf", "DejaVuSans.ttf", "arial.ttf"])
        for n in names:
            for base in ("C:/Windows/Fonts/", "/usr/share/fonts/truetype/dejavu/", ""):
                try:
                    _fonts[key] = ImageFont.truetype(base + n, size)
                    break
                except OSError:
                    continue
            if key in _fonts:
                break
        else:
            _fonts[key] = ImageFont.load_default()
    return _fonts[key]


def _taskbar(d: ImageDraw.ImageDraw, clock: str) -> None:
    d.rectangle([0, H - 40, W, H], fill=(32, 34, 40))
    for i, c in enumerate([(67, 97, 238), (240, 180, 40), (60, 170, 90), (230, 80, 70)]):
        d.rounded_rectangle([W // 2 - 90 + i * 46, H - 32, W // 2 - 62 + i * 46, H - 8], 6, fill=c)
    d.text((W - 70, H - 30), clock, font=font(15), fill=(220, 222, 228))


def _ide(d, t, static):
    d.rectangle([0, 0, W, H], fill=(30, 31, 36))
    d.rectangle([0, 0, 52, H], fill=(24, 25, 29))
    d.rectangle([52, 0, 270, H], fill=(37, 38, 44))
    d.rectangle([270, 0, W, 34], fill=(37, 38, 44))
    d.rounded_rectangle([280, 6, 420, 34], 4, fill=(30, 31, 36))
    d.text((292, 10), "main.py", font=font(15), fill=(220, 220, 225))
    for i, name in enumerate(["loyiha", "  main.py", "  utils.py", "  test_main.py", "README.md"]):
        d.text((66, 52 + i * 26), name, font=font(14), fill=(190, 192, 200))
    code = [("def", "kvadratlar(n):"), ("", "    natija = []"), ("for", "    for i in range(n):"),
            ("", "        natija.append(i * i)"), ("ret", "    return natija"), ("", ""),
            ("#", "# 1 dan 10 gacha"), ("", "print(kvadratlar(10))"), ("", ""), ("def", "def juftmi(son):"),
            ("ret", "    return son % 2 == 0")]
    colors = {"def": (198, 120, 221), "for": (198, 120, 221), "ret": (198, 120, 221), "#": (106, 153, 85), "": (212, 212, 212)}
    for i, (k, line) in enumerate(code):
        y = 52 + i * 26
        d.text((286, y), f"{i + 1:>2}", font=font(15, True), fill=(110, 112, 120))
        d.text((326, y), line, font=font(16, True), fill=colors[k])
    if not static:
        cx = 326 + int((t * 3) % 12) * 9
        d.rectangle([cx, 52 + 11 * 26, cx + 2, 52 + 11 * 26 + 20], fill=(230, 230, 230))
    d.rectangle([270, H - 180, W, H - 40], fill=(24, 25, 29))
    d.text((286, H - 170), "TERMINAL", font=font(13), fill=(150, 150, 160))
    d.text((286, H - 140), "> python main.py", font=font(15, True), fill=(200, 200, 205))
    d.text((286, H - 114), "[0, 1, 4, 9, 16, 25, 36, 49, 64, 81]", font=font(15, True), fill=(130, 200, 140))


def _browser(d, t, static, title="Python darslari — w3schools", accent=(4, 170, 109)):
    d.rectangle([0, 0, W, H], fill=(255, 255, 255))
    d.rectangle([0, 0, W, 76], fill=(222, 225, 230))
    d.rounded_rectangle([12, 8, 330, 40], 8, fill=(255, 255, 255))
    d.text((26, 14), title, font=font(14), fill=(40, 40, 50))
    d.rounded_rectangle([12, 44, W - 12, 70], 13, fill=(255, 255, 255))
    d.text((30, 48), "https://www.w3schools.com/python/", font=font(14), fill=(80, 80, 90))
    d.rectangle([0, 76, W, 130], fill=accent)
    d.text((40, 90), "Python Tutorial", font=font(26), fill="white")
    d.rectangle([0, 130, 240, H], fill=(241, 241, 241))
    for i, s in enumerate(["Python HOME", "Python Intro", "Python Syntax", "Python Variables", "Python Lists", "Python Loops"]):
        d.text((24, 150 + i * 32), s, font=font(15), fill=(30, 30, 30))
    d.text((280, 160), "Python Loops", font=font(34), fill=(20, 20, 20))
    for i in range(6):
        d.rectangle([280, 220 + i * 26, 280 + 720 - (i * 57) % 260, 232 + i * 26], fill=(205, 208, 214))
    d.rounded_rectangle([280, 400, 1000, 560], 8, fill=(232, 245, 238))
    d.text((300, 420), "for x in range(6):", font=font(18, True), fill=(30, 30, 30))
    d.text((300, 450), "    print(x)", font=font(18, True), fill=(30, 30, 30))
    if not static:
        y = 300 + int(40 * math.sin(t))
        d.polygon([(1080, y), (1080, y + 22), (1086, y + 16), (1094, y + 24)], fill=(10, 10, 10))


def _slides(d, t, static):
    d.rectangle([0, 0, W, H], fill=(245, 246, 250))
    d.rectangle([0, 0, 220, H], fill=(230, 232, 238))
    for i in range(5):
        d.rounded_rectangle([20, 20 + i * 120, 200, 120 + i * 120], 6, fill=(255, 255, 255),
                            outline=(67, 97, 238) if i == 1 else (210, 212, 220), width=3 if i == 1 else 1)
    d.rounded_rectangle([250, 40, W - 30, H - 70], 10, fill=(255, 255, 255))
    d.rectangle([250, 40, W - 30, 150], fill=(67, 97, 238))
    d.text((290, 70), "Algoritm nima?", font=font(38), fill="white")
    for i, s in enumerate(["• Muammoni yechish uchun qadamlar ketma-ketligi", "• Kirish → jarayon → chiqish",
                           "• Misol: choy damlash algoritmi"]):
        d.text((300, 200 + i * 54), s, font=font(26), fill=(40, 42, 50))
    d.ellipse([900, 380, 1120, 600], fill=(255, 196, 61))
    if not static:
        a = t * 1.5
        d.ellipse([1010 + 60 * math.cos(a) - 12, 490 + 60 * math.sin(a) - 12, 1010 + 60 * math.cos(a) + 12,
                   490 + 60 * math.sin(a) + 12], fill=(67, 97, 238))


def _scratch(d, t, static):
    d.rectangle([0, 0, W, H], fill=(229, 240, 255))
    d.rectangle([0, 0, W, 48], fill=(133, 92, 214))
    d.text((20, 12), "Scratch", font=font(22), fill="white")
    d.rectangle([0, 48, 300, H], fill=(255, 255, 255))
    for i, c in enumerate([(76, 151, 255), (153, 102, 255), (207, 99, 207), (255, 191, 0), (255, 171, 25), (92, 177, 214)]):
        d.ellipse([16, 70 + i * 52, 46, 100 + i * 52], fill=c)
    blocks = [((255, 191, 0), "bayroq bosilganda"), ((255, 171, 25), "10 marta takrorla"), ((76, 151, 255), "  10 qadam yur"),
              ((76, 151, 255), "  15 gradus buril"), ((153, 102, 255), "  «Salom!» de")]
    for i, (c, s) in enumerate(blocks):
        d.rounded_rectangle([340, 90 + i * 50, 640, 134 + i * 50], 8, fill=c)
        d.text((356, 100 + i * 50), s, font=font(18), fill="white")
    d.rounded_rectangle([760, 70, W - 20, 420], 8, fill=(255, 255, 255), outline=(200, 205, 220))
    x = 900 + (0 if static else int(120 * math.sin(t * .8)))
    d.ellipse([x, 200, x + 90, 290], fill=(255, 140, 26))
    d.ellipse([x + 20, 220, x + 34, 234], fill="white")
    d.ellipse([x + 56, 220, x + 70, 234], fill="white")


def _doc(d, t, static):
    d.rectangle([0, 0, W, H], fill=(237, 235, 233))
    d.rectangle([0, 0, W, 110], fill=(43, 87, 154))
    d.text((24, 14), "Hujjat1 — Word", font=font(15), fill="white")
    d.rectangle([0, 50, W, 110], fill=(250, 250, 250))
    for i in range(14):
        d.rounded_rectangle([20 + i * 60, 62, 64 + i * 60, 98], 4, fill=(232, 234, 238))
    d.rectangle([290, 130, 990, H - 50], fill=(255, 255, 255))
    d.text((340, 170), "Mening oilam", font=font(30), fill=(30, 30, 30))
    rnd = random.Random(7)
    for i in range(11):
        d.rectangle([340, 230 + i * 26, 340 + rnd.randint(380, 600), 242 + i * 26], fill=(190, 192, 198))
    if not static:
        d.rectangle([340 + int(t * 20) % 400, 230 + 11 * 26, 342 + int(t * 20) % 400, 250 + 11 * 26], fill=(20, 20, 20))


def _youtube(d, t, static):
    d.rectangle([0, 0, W, H], fill=(15, 15, 15))
    d.rectangle([0, 0, W, 56], fill=(33, 33, 33))
    d.rounded_rectangle([20, 16, 60, 42], 8, fill=(255, 0, 0))
    d.polygon([(35, 22), (35, 36), (47, 29)], fill="white")
    d.text((70, 16), "YouTube", font=font(20), fill="white")
    d.rounded_rectangle([40, 80, 880, 552], 12, fill=(40 + int(30 * math.sin(t)), 70, 120))
    d.ellipse([400, 250, 520, 370], fill=(255, 255, 255))
    d.text((40, 570), "Minecraft speedrun 2026 — eng tez o'yin", font=font(22), fill="white")
    for i in range(5):
        d.rounded_rectangle([910, 80 + i * 100, 1070, 170 + i * 100], 8, fill=(60 + i * 20, 50, 70))
        d.rectangle([1084, 92 + i * 100, 1240, 104 + i * 100], fill=(90, 90, 90))


SCENES = {"ide": _ide, "browser": _browser, "slides": _slides, "scratch": _scratch, "doc": _doc, "youtube": _youtube}
ORDER = ["ide", "browser", "slides", "scratch", "doc", "ide", "browser", "scratch", "slides", "doc"]


def render(scene: str, static: bool = False, locked: bool = False) -> Image.Image:
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    t = 0.0 if static else time.time()
    SCENES.get(scene, _ide)(d, t, static)
    if not static:
        # o'quvchi sahifani aylantirayotgandek: kontent har 2–3 soniyada sezilarli siljiydi
        # (o'zgarishni aniqlash 32×18 kichik nusxada ishlaydi — mayda kursor harakati sezilmaydi)
        box = (0, 80, W, H - 40)
        region = img.crop(box)
        img.paste(ImageChops.offset(region, 0, int((t * 14) % 56) - 28), box)
    _taskbar(d, "10:42" if static else time.strftime("%H:%M:%S"))
    if locked:
        d.rectangle([0, 0, W, H], fill=(14, 19, 32))
        d.text((W // 2 - 120, H // 2 - 14), "Notebook bloklandi", font=font(30), fill=(242, 244, 248))
    return img
