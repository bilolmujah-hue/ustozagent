"""Ekran ulashish kechikishini o'lchash: "share_start" buyrug'idan o'quvchi ekranida birinchi kadr ko'ringuncha.

    python tools/measure_share.py [--runs 5] [--sim 5] [--no-tk] [--visible]

Haqiqiy server (uvicorn, vaqtinchalik baza) + N soxta agent (haqiqiy AgentClient) + 1 ta HAQIQIY agent oynasi
(agent/ui_share.py: ShareView — JPEG dekodlash, monitor o'lchamiga moslash, Tk'da chizish). Ustoz o'rnida skript:
share_start yuboradi va darhol 1920×1080 JPEG kadr (kod/slayd) yuboradi — brauzer qismi alohida o'lchanadi
(panelda "1-kadr … s", docs/SCREEN_SHARE.md).

Oyna standart holatda ekrandan tashqarida (−4000, −4000) ochiladi: ishlayotgan odamga xalal bermaydi, klaviatura
ilgagi ishlatilmaydi. Kadrlar faqat xotirada; hech narsa diskka yozilmaydi.
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import queue
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402
from websockets.asyncio.client import connect  # noqa: E402

from agent.client import AgentClient  # noqa: E402
from shared import protocol as P  # noqa: E402
from tools.e2e_check import free_port  # noqa: E402
from tools.simulate_agents import ensure_enrolled, make_agents  # noqa: E402

CODE = "olchov-kod"


def code_slide(n: int = 0, w: int = 1920, h: int = 1080) -> bytes:
    """Brauzer yuboradigan kadrga o'xshash: qorong'i kod muharriri, ko'p matn (JPEG ~150–250 KB)."""
    img = Image.new("RGB", (w, h), (30, 30, 46))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w, 64], fill=(67, 97, 238))
    d.text((32, 22), f"Informatika - Python asoslari, 3-dars  #{n}", fill="white")
    colors = [(205, 214, 244), (137, 180, 250), (166, 227, 161), (249, 226, 175)]
    for i in range(34):
        d.text((40, 100 + i * 28), f"{i + 1:3}  for i in range({i * 7}):  print(i * {i}, 'salom dunyo')  # {n}",
               fill=colors[i % 4])
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=78)
    return P.pack_frame(P.KIND_SHARE, 0, w, h, buf.getvalue())


class TkSharePlatform:
    """Haqiqiy agentning ulashish yo'li (TkUI.set_share/share_frame bilan bir xil), lekin bloklash/belgi/hook'siz."""

    def __init__(self, view, call):
        self.view, self.call = view, call
        self.opened_at: float | None = None
        self.shown_at: float | None = None
        self.share_on = False
        self._cb = None
        view.on_first_frame = self._first

    def _first(self) -> None:
        self.shown_at = time.perf_counter()
        if self._cb:
            self._cb()

    # Platform interfeysi
    def grab(self):
        return Image.new("RGB", (320, 180))

    def apply_lock(self, locked): pass
    def set_lesson(self, active): pass
    def set_connected(self, connected): pass
    def set_name(self, name): pass
    def on_auth_failed(self, reason="revoked"): pass

    def set_share(self, active: bool) -> None:
        self.share_on = active
        if active:
            self.opened_at, self.shown_at = time.perf_counter(), None
        self.call(self.view.open if active else self.view.close)

    def share_frame(self, jpeg: bytes) -> None:
        if self.share_on:
            self.view.decoder.submit(jpeg)

    def set_share_shown_callback(self, cb) -> None:
        self._cb = cb


async def scenario(base: str, runs: int, n_sim: int, tk_plat, out: list) -> None:
    creds = ensure_enrolled(base, CODE, n_sim + (1 if tk_plat else 0), persist=False)
    agents = make_agents(base, creds[:n_sim])
    clients = [c for _, c in agents]
    if tk_plat:
        c = creds[-1]
        clients.append(AgentClient(base, c["device_id"], c["token"], tk_plat, version="olchov", platform_name="sim"))
    tasks = [asyncio.create_task(c.run_forever()) for c in clients]
    ws_url = base.replace("http", "ws") + "/ws/teacher"
    state: dict = {}
    async with connect(ws_url, compression=None, max_size=None) as ws:
        await ws.send(json.dumps({"type": "auth", "init_data": ""}))

        async def reader():
            async for m in ws:
                if isinstance(m, str):
                    msg = json.loads(m)
                    if msg["type"] == "state":
                        state.update(msg)
        rt = asyncio.create_task(reader())

        async def until(cond, timeout, what):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                if cond():
                    return
                await asyncio.sleep(0.01)
            raise AssertionError(what)

        n = len(clients)
        await until(lambda: sum(d["online"] for d in state.get("devices", [])) == n, 15, "agentlar ulanmadi")
        await ws.send(json.dumps({"type": "lesson_start", "members": "all"}))
        await until(lambda: state.get("lesson", {}).get("active"), 5, "dars boshlanmadi")
        await asyncio.sleep(1.5)
        for r in range(runs):
            frame = code_slide(r)
            t0 = time.perf_counter()
            await ws.send(json.dumps({"type": "share_start", "targets": "all"}))
            await ws.send(frame)  # brauzer ham share_start dan keyin darhol 1-kadrni yuboradi
            await until(lambda: _all_reported(state, n), 15, "hamma notebookda kadr ko'rinmadi")
            t_all = time.perf_counter()
            sh = state["share"]
            row = {"run": r + 1, "kadr_kb": len(frame) // 1024, "server_median_ms": sh["latency_ms"],
                   "server_max_ms": sh["latency_max_ms"], "skript_hammasi_ms": round((t_all - t0) * 1000)}
            if tk_plat:
                await until(lambda: tk_plat.shown_at is not None, 5, "Tk oynada kadr ko'rinmadi")
                row["tk_oyna_ochildi_ms"] = round((tk_plat.opened_at - t0) * 1000)
                row["tk_1kadr_ko'rindi_ms"] = round((tk_plat.shown_at - t0) * 1000)
            out.append(row)
            await ws.send(json.dumps({"type": "share_stop"}))
            await until(lambda: not (state.get("share") or {}).get("active"), 5, "to'xtamadi")
            await asyncio.sleep(1.0)
        await ws.send(json.dumps({"type": "lesson_stop"}))
        await asyncio.sleep(0.3)
        rt.cancel()
    for c in clients:
        c.stop()
    await asyncio.sleep(0.3)
    for t in tasks:
        t.cancel()


def _all_reported(state: dict, n: int) -> bool:
    # latency_max_ms faqat hamma xabar bergandan keyin ishonchli: viewer_ids == target_ids va har biri o'lchangan
    sh = state.get("share") or {}
    return sh.get("shown") == n and sh.get("latency_ms") is not None


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--sim", type=int, default=5, help="soxta agentlar soni")
    ap.add_argument("--no-tk", action="store_true", help="haqiqiy Tk oynasisiz")
    ap.add_argument("--visible", action="store_true", help="oynani ekranda ko'rsatish (640×360, chap yuqorida)")
    args = ap.parse_args()

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    tmp = tempfile.mkdtemp(prefix="sinf-olchov-")
    env = dict(os.environ, ENROLL_CODE=CODE, DEV_TEACHER_BYPASS="1", DATABASE_PATH=str(Path(tmp) / "o.db"),
               PUBLIC_URL=base, BOT_TOKEN="", LOG_LEVEL="WARNING", TEACHER_IDS="1")
    env.pop("RAILWAY_ENVIRONMENT", None)
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "server.main:app", "--port", str(port),
                            "--log-level", "warning"], cwd=ROOT, env=env)
    rows: list[dict] = []
    error: list[BaseException] = []
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(base + "/health", timeout=1)
                break
            except OSError:
                time.sleep(0.2)
        root = view = None
        tk_plat = None
        q: queue.Queue = queue.Queue()
        if not args.no_tk:
            import tkinter as tk

            from agent.main import set_dpi_aware
            from agent.ui_share import ShareView
            from agent.ui_tk import DRAIN_MS
            set_dpi_aware()
            root = tk.Tk()
            root.withdraw()
            mon = ({"left": 0, "top": 0, "width": 640, "height": 360} if args.visible
                   else {"left": -4000, "top": -4000, "width": 1920, "height": 1080})
            view = ShareView(root, lambda: [mon], lambda fn, *a: q.put((fn, a)))
            tk_plat = TkSharePlatform(view, lambda fn, *a: q.put((fn, a)))

            def drain():  # TkUI._drain bilan bir xil (DRAIN_MS)
                try:
                    while True:
                        fn, a = q.get_nowait()
                        fn(*a)
                except queue.Empty:
                    pass
                root.after(DRAIN_MS, drain)
            root.after(DRAIN_MS, drain)

        def net():
            try:
                asyncio.run(scenario(base, args.runs, args.sim, tk_plat, rows))
            except BaseException as e:  # noqa: BLE001
                error.append(e)
            finally:
                if root is not None:
                    q.put((root.quit, ()))
        th = threading.Thread(target=net, daemon=True)
        th.start()
        if root is not None:
            root.mainloop()
        th.join(120)
    finally:
        srv.terminate()
        srv.wait(10)
    if error:
        print("XATO:", repr(error[0]))
        return 1
    keys = list(rows[0])
    print(" | ".join(keys))
    for r in rows:
        print(" | ".join(str(r[k]) for k in keys))
    for k in keys[2:]:
        vals = [r[k] for r in rows]
        print(f"{k}: median {statistics.median(vals):.0f}, min {min(vals)}, max {max(vals)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
