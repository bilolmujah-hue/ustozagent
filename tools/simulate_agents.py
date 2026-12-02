"""Soxta agentlar: haqiqiy AgentClient + sintetik ekran (Pillow). Ekran olinmaydi, diskka hech narsa yozilmaydi.

    python tools/simulate_agents.py --server http://127.0.0.1:8000 --code <ENROLL_CODE> --count 5

Ro'yxatdan o'tish ma'lumotlari tools/.sim_agents.json da saqlanadi (gitignore).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from agent.client import AgentClient  # noqa: E402
from agent.enroll import enroll  # noqa: E402

STATE_FILE = ROOT / "tools" / ".sim_agents.json"
NAMES = ["Aliyev Vali", "Karimova Zuhra", "Toshmatov Sardor", "Rahimova Malika", "Yusupov Bekzod",
         "Qodirova Nilufar", "Ergashev Jasur", "Saidova Madina", "Nazarov Otabek", "Xolmatova Dilnoza",
         "Rashidov Doniyor", "Usmonova Shahnoza", "Abdullayev Temur", "Mirzayeva Gulnoza"]
COLORS = [(52, 120, 246), (229, 57, 53), (67, 160, 71), (251, 140, 0), (142, 36, 170),
          (0, 137, 123), (94, 53, 177), (216, 27, 96), (3, 155, 229), (124, 179, 66),
          (52, 120, 246), (229, 57, 53), (67, 160, 71), (251, 140, 0)]


class SimPlatform:
    """AgentClient uchun soxta platforma. static=True bo'lsa ekran o'zgarmaydi (change detection testi)."""

    def __init__(self, name: str, color: tuple[int, int, int], static: bool = False, scene: str = "ide"):
        self.name, self.color, self.static = name, color, static
        self.scene = scene
        self.locked = False
        self.lesson = False
        self.connected = False
        self.auth_failed = False
        self.grabs = 0
        self.share = False                          # ustoz ekrani oynasi ochiqmi
        self.share_frames: list[int] = []           # olingan ustoz kadrlari hajmi (faqat soni/hajmi)
        self.share_opened_at: float | None = None   # time.perf_counter() — oyna ochildi
        self.share_first_at: float | None = None    # birinchi kadr "ko'rsatildi"
        self._shown_cb = None
        self.app: tuple[str, str] | None = None     # faol oyna: (sarlavha, jarayon)
        self.bg_processes: list[str] = []           # fondagi jarayonlar

    def grab(self) -> Image.Image:
        self.grabs += 1
        from tools.sim_scenes import render
        scene = "youtube" if self.app and "youtube" in self.app[0].lower() else self.scene
        return render(scene, static=self.static, locked=self.locked)

    def apply_lock(self, locked: bool) -> None:
        self.locked = locked
        logging.info("[%s] %s", self.name, "BLOKLANDI" if locked else "ochildi")

    def set_lesson(self, active: bool) -> None:
        self.lesson = active
        logging.info("[%s] dars %s", self.name, "boshlandi" if active else "tugadi")

    def set_connected(self, connected: bool) -> None:
        self.connected = connected

    def set_name(self, name: str) -> None:
        self.name = name

    def set_share(self, active: bool) -> None:
        self.share = active
        if active:
            self.share_opened_at, self.share_first_at = time.perf_counter(), None
        logging.info("[%s] ustoz ekrani %s", self.name, "ochildi" if active else "yopildi")

    def set_share_shown_callback(self, cb) -> None:
        self._shown_cb = cb

    def share_frame(self, jpeg: bytes) -> None:
        self.share_frames.append(len(jpeg))
        if self.share and self.share_first_at is None:
            self.share_first_at = time.perf_counter()
            if self._shown_cb:
                self._shown_cb()

    def foreground(self) -> tuple[str, str] | None:
        return self.app

    def background(self) -> tuple[list[str], list[str]]:
        return list(self.bg_processes), []

    def on_auth_failed(self, reason: str = "revoked") -> None:
        self.auth_failed = reason
        logging.warning("[%s] auth rad etildi", self.name)


def load_creds(server: str) -> list[dict]:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8")).get(server, [])
    except (OSError, ValueError):
        return []


def save_creds(server: str, creds: list[dict]) -> None:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data[server] = creds
    STATE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def ensure_enrolled(server: str, code: str, count: int, persist: bool = True) -> list[dict]:
    """code berilsa — darhol qabul; bo'sh bo'lsa — ustoz tasdig'ini kutadi."""
    creds = load_creds(server) if persist else []
    while len(creds) < count:
        i = len(creds)
        res = enroll(server, NAMES[i % len(NAMES)] + ("" if i < len(NAMES) else f" {i}"), code, "sim")
        creds.append(res)
    if persist:
        save_creds(server, creds)
    return creds[:count]


def make_agents(server: str, creds: list[dict], static_index: int | None = None):
    agents = []
    for i, c in enumerate(creds):
        from tools.sim_scenes import ORDER
        plat = SimPlatform(c["name"], COLORS[i % len(COLORS)], static=(i == static_index), scene=ORDER[i % len(ORDER)])
        client = AgentClient(server, c["device_id"], c["token"], plat, version="sim", platform_name="sim")
        agents.append((plat, client))
    return agents


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--server", default="http://127.0.0.1:8000")
    p.add_argument("--code", required=True, help="ENROLL_CODE")
    p.add_argument("--count", type=int, default=5)
    p.add_argument("--static", type=int, default=None, help="shu indeksdagi agent ekrani o'zgarmaydi")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    creds = ensure_enrolled(args.server, args.code, args.count)
    agents = make_agents(args.server, creds, args.static)
    logging.info("%d ta soxta agent ishga tushdi. To'xtatish: Ctrl+C", len(agents))
    await asyncio.gather(*(c.run_forever() for _, c in agents))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
