"""Uchidan-uchiga tekshiruv: haqiqiy server (uvicorn) + 5 soxta agent (haqiqiy AgentClient) + soxta ustoz.

    python tools/e2e_check.py

Muvaffaqiyatli bo'lsa 0 bilan chiqadi. Vaqtinchalik baza ishlatiladi, kadrlar diskka yozilmaydi.
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from websockets.asyncio.client import connect  # noqa: E402

from shared import protocol as P  # noqa: E402
from tools.simulate_agents import ensure_enrolled, make_agents  # noqa: E402

CODE = "e2e-kod"
COUNT = 5
STATIC = 4  # 5-agent ekrani o'zgarmaydi


def put_policy(base: str, policy: dict) -> dict:
    """DEV bypass: localhost dan initData siz."""
    req = urllib.request.Request(base + "/api/policy", data=json.dumps(policy).encode(), method="PUT",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Teacher:
    def __init__(self, url: str):
        self.url = url
        self.state: dict = {}
        self.frames: list[tuple[float, P.FrameHeader]] = []
        self.events: list[dict] = []
        self.errors: list[str] = []
        self.ws = None
        self.task = None

    async def open(self):
        self.ws = await connect(self.url, compression=None)
        await self.ws.send(json.dumps({"type": "auth", "init_data": ""}))
        self.task = asyncio.create_task(self._read())
        await wait_for(lambda: bool(self.state), 5, "ustoz holat olmadi")

    async def _read(self):
        async for m in self.ws:
            if isinstance(m, bytes):
                self.frames.append((time.monotonic(), P.unpack_header(m)))
                continue
            msg = json.loads(m)
            if msg["type"] == "state":
                self.state = msg
            elif msg["type"] == "event":
                self.events.append(msg["item"])
            elif msg["type"] == "error":
                self.errors.append(msg["message"])

    async def send(self, **msg):
        await self.ws.send(json.dumps(msg))

    async def send_frame(self, data: bytes):
        await self.ws.send(data)

    async def close(self):
        await self.ws.close()
        self.task.cancel()

    def frames_since(self, t0: float, kind: int | None = None, device_id: int | None = None):
        return [h for t, h in self.frames if t >= t0 and (kind is None or h.kind == kind)
                and (device_id is None or h.device_id == device_id)]


async def wait_for(cond, timeout: float, what: str):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return
        await asyncio.sleep(0.1)
    raise AssertionError(what)


def ok(text: str):
    print(f"  ✓ {text}", flush=True)


async def scenario(base: str, ws_base: str, restart_server) -> None:
    creds = ensure_enrolled(base, CODE, COUNT, persist=False)
    ok(f"{COUNT} ta agent ro'yxatdan o'tdi (REST /api/enroll)")
    agents = make_agents(base, creds, static_index=STATIC)
    for _, c in agents:
        c.apps_interval = (0.5, 1.0)  # tezroq tekshiruv (standart 2 s / 10 s)
    tasks = [asyncio.create_task(c.run_forever()) for _, c in agents]
    ids = [c["device_id"] for c in creds]
    target = ids[0]
    plat0, client0 = agents[0]

    t = Teacher(ws_base + "/ws/teacher")
    await t.open()
    await wait_for(lambda: sum(d["online"] for d in t.state["devices"]) == COUNT, 10, "hamma online bo'lmadi")
    ok("ustoz ulandi (DEV bypass), hamma agent online")

    # dars yo'q — kadr yo'q
    await asyncio.sleep(3)
    assert not t.frames, "dars yo'q paytda kadr keldi"
    assert all(c.mode == P.MODE_IDLE for _, c in agents)
    ok("dars yo'q: agentlar idle, kadr yuborilmaydi")

    t0 = time.monotonic()
    await t.send(type="lesson_start")
    await wait_for(lambda: all(p.lesson for p, _ in agents), 5, "agentlar dars boshlanganini bilmadi")
    await wait_for(lambda: {h.device_id for h in t.frames_since(t0, P.KIND_THUMB)} == set(ids), 8,
                   "hamma agentdan thumbnail kelmadi")
    assert all(c.mode == P.MODE_THUMB for _, c in agents)
    ok("dars boshlandi: hamma agent thumb rejimida, 5 ta thumbnail keldi")

    # ustoz tasdig'i: kodsiz ro'yxatdan o'tgan qurilma qabul qilinmaguncha hech narsa olmaydi
    from agent.client import AgentClient
    from agent.enroll import enroll
    from tools.simulate_agents import SimPlatform
    new = enroll(base, "Yangi O'quvchi", "", "sim")
    bad = enroll(base, "Begona", "", "sim")
    assert new["status"] == "pending" and bad["status"] == "pending"
    pn, pb = SimPlatform("Yangi O'quvchi", (9, 9, 9)), SimPlatform("Begona", (9, 9, 9))
    cn = AgentClient(base, new["device_id"], new["token"], pn, version="sim", platform_name="sim")
    cb = AgentClient(base, bad["device_id"], bad["token"], pb, version="sim", platform_name="sim")
    tasks += [asyncio.create_task(cn.run_forever()), asyncio.create_task(cb.run_forever())]
    await wait_for(lambda: cn.pending and cb.pending, 8, "kutilayotgan agentlar ulanmadi")
    await wait_for(lambda: len(t.state.get("pending", [])) == 2, 3, "panelda kutilayotganlar ko'rinmadi")
    await t.send(type="lock_all", confirm=True)
    await asyncio.sleep(2)
    assert not pn.lesson and not pn.locked and pn.grabs == 0, "tasdiqlanmagan agent buyruq oldi"
    assert not t.frames_since(t0, device_id=new["device_id"])
    await t.send(type="unlock_all", confirm=True)
    ok("kutilayotgan qurilma: dars/bloklash/kadr yo'q, panelda «Kutilayotganlar» da 2 ta")
    t5 = time.monotonic()
    await t.send(type="approve", device_id=new["device_id"])
    await wait_for(lambda: pn.lesson and not cn.pending, 5, "qabul qilingach dars boshlanmadi")
    await wait_for(lambda: t.frames_since(t5, P.KIND_THUMB, new["device_id"]), 8, "qabul qilingach kadr kelmadi")
    await t.send(type="reject", device_id=bad["device_id"])
    await wait_for(lambda: pb.auth_failed == "rejected", 5, "rad etilgan agent bilmadi")
    assert not any(d["id"] == bad["device_id"] for d in t.state["devices"]) and not t.state["pending"]
    cn.stop()
    ok("✅ qabul: agent darsga qo'shildi, kadr keldi; ❌ rad: agent 4403 oldi, qayta ulanolmaydi")
    await asyncio.sleep(0.5)

    # change detection: statik ekran 6 s ichida qayta yuborilmaydi, harakatlanuvchi yuboriladi
    t1 = time.monotonic()
    await asyncio.sleep(6)
    static_frames = len(t.frames_since(t1, P.KIND_THUMB, ids[STATIC]))
    moving_frames = len(t.frames_since(t1, P.KIND_THUMB, ids[1]))
    assert static_frames == 0, f"statik ekran {static_frames} marta yuborildi"
    assert moving_frames >= 2, f"harakatlanuvchi ekran faqat {moving_frames} marta"
    ok(f"o'zgarishni aniqlash: statik=0 kadr, harakatlanuvchi={moving_frames} kadr / 6 s")

    # big rejim
    t2 = time.monotonic()
    await t.send(type="view", device_id=target)
    await wait_for(lambda: client0.mode == P.MODE_BIG, 3, "big rejimga o'tmadi")
    await asyncio.sleep(3)
    big = len(t.frames_since(t2, P.KIND_BIG, target))
    assert big >= 3, f"big kadrlar kam: {big}"
    assert all(c.mode == P.MODE_THUMB for _, c in agents[1:])
    ok(f"katta ko'rinish: target big ({big} kadr / 3 s), qolganlar thumb")
    await t.send(type="view", device_id=None)
    await wait_for(lambda: client0.mode == P.MODE_THUMB, 3, "thumb ga qaytmadi")
    ok("katta ko'rinish yopildi: target thumb ga qaytdi")

    # ustoz ekranini ulashish: hammaga → kadrlar agentlarga, thumbnail to'xtaydi; to'xtatish; tanlanganlarga
    def share_jpeg(i: int) -> bytes:
        import io
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (1600, 900), (40 + i * 20, 60, 90)).save(buf, "JPEG", quality=65)
        return P.pack_frame(P.KIND_SHARE, 0, 1600, 900, buf.getvalue())
    await t.send(type="share_start", targets="all")
    await wait_for(lambda: all(p.share for p, _ in agents), 5, "ustoz ekrani oynasi ochilmadi")
    await wait_for(lambda: all(c.mode == P.MODE_IDLE for _, c in agents), 3, "ulashishda thumbnail to'xtamadi")
    await wait_for(lambda: t.state["share"].get("viewers") == COUNT, 3, "ko'rayotganlar soni panelga kelmadi")
    for i in range(3):
        await t.send_frame(share_jpeg(i))
        await asyncio.sleep(0.3)
    await wait_for(lambda: all(p.share_frames for p, _ in agents), 5, "ustoz kadri agentlarga yetmadi")
    await wait_for(lambda: t.state["share"].get("shown") == COUNT, 3, "1-kadr ko'rindi xabari kelmadi")
    lat = t.state["share"]["latency_max_ms"]
    ok(f"ekran ulashish: buyruqdan {COUNT} ta notebookda 1-kadr ko'ringuncha eng ko'pi {lat} ms (panelga keldi)")
    t4 = time.monotonic()
    await asyncio.sleep(3)
    assert not t.frames_since(t4, P.KIND_THUMB), "ulashish paytida thumbnail keldi"
    ok(f"ekran ulashish: {COUNT} ta notebookda oyna ochildi, kadrlar yetdi, thumbnail to'xtadi (trafik tejaldi)")
    await t.send(type="share_thumbs", on=True)
    await wait_for(lambda: all(c.mode == P.MODE_THUMB for _, c in agents), 3, "thumbnail yoqilmadi")
    await t.send(type="share_stop")
    await wait_for(lambda: not any(p.share for p, _ in agents), 3, "to'xtatilganda oyna yopilmadi")
    ok("ulashish to'xtatildi: hamma notebookda oyna darhol yopildi, thumb rejim qaytdi")
    t_sh = Teacher(ws_base + "/ws/teacher")
    await t_sh.open()
    await t_sh.send(type="share_start", targets=[ids[1]])
    await wait_for(lambda: agents[1][0].share, 3, "tanlangan o'quvchida oyna ochilmadi")
    await asyncio.sleep(0.5)
    assert not any(p.share for p, _ in agents[2:]) and not agents[0][0].share, "tanlanmaganlarda oyna ochildi"
    await t_sh.close()  # ustoz brauzeri uzildi
    await wait_for(lambda: not agents[1][0].share, 5, "ustoz uzilganda oyna yopilmadi")
    ok("tanlangan o'quvchiga ulashish ishladi; ustoz brauzeri uzilganda oyna darhol yopildi")

    # ilova nazorati: blocklist (faol oyna + fondagi jarayon), dedupe, whitelist
    def alerts_for(did, since_n=0):
        return [e for e in t.events[since_n:] if e["kind"] == "alert" and e["device_id"] == did]
    n0 = len(t.events)
    agents[1][0].app = ("Funny cats - YouTube - Google Chrome", "chrome.exe")
    await wait_for(lambda: alerts_for(ids[1], n0), 5, "YouTube alert kelmadi")
    assert "YouTube ochdi" in alerts_for(ids[1], n0)[0]["text"]
    agents[2][0].bg_processes = ["svchost.exe", "RobloxPlayerBeta.exe"]
    await wait_for(lambda: alerts_for(ids[2], n0), 5, "fondagi Roblox alert kelmadi")
    assert "Roblox ochdi" in alerts_for(ids[2], n0)[0]["text"]
    await asyncio.sleep(3)  # takroriy tekshiruvlar — 60 s ichida qayta alert yo'q
    assert len(alerts_for(ids[1], n0)) == 1 and len(alerts_for(ids[2], n0)) == 1, "dedupe ishlamadi"
    agents[1][0].app, agents[2][0].bg_processes = None, []
    ok("ilova nazorati: faol oynada YouTube va fonda Roblox → alert, 60 s ichida takrorlanmadi")

    pol = put_policy(base, {"mode": "whitelist", "blocklist": ["youtube"], "whitelist": ["code"]})
    assert pol["mode"] == "whitelist"
    await wait_for(lambda: agents[3][1].policy.get("mode") == "whitelist", 3, "policy agentga yetmadi")
    n1 = len(t.events)
    agents[3][0].app = ("main.py - Visual Studio Code", "Code.exe")
    await asyncio.sleep(2)
    assert not alerts_for(ids[3], n1), "ruxsat etilgan ilova uchun alert keldi"
    agents[3][0].app = ("Untitled - Notepad", "notepad.exe")
    await wait_for(lambda: alerts_for(ids[3], n1), 5, "whitelist alert kelmadi")
    assert "ruxsat etilmagan dastur — notepad.exe" in alerts_for(ids[3], n1)[0]["text"]
    agents[3][0].app = None
    put_policy(base, {"mode": "blocklist", "blocklist": ["youtube", "roblox"], "whitelist": ["code"]})
    ok("whitelist: Code ruxsat, Notepad → alert; policy darhol agentlarga yetdi")

    # panel yopilsa → idle
    await t.close()
    await wait_for(lambda: all(c.mode == P.MODE_IDLE for _, c in agents), 3, "panel yopilganda idle bo'lmadi")
    ok("panel yopildi: hamma agent idle")
    t = Teacher(ws_base + "/ws/teacher")
    await t.open()
    await wait_for(lambda: all(c.mode == P.MODE_THUMB for _, c in agents), 3, "panel ochilganda thumb bo'lmadi")
    ok("panel qayta ochildi: thumb, oxirgi thumbnaillar darhol keldi" if len(t.frames) >= COUNT - 1
       else "panel qayta ochildi: thumb")

    # bloklash + qayta ulanishda saqlanishi
    await t.send(type="lock", device_ids=[target])
    await wait_for(lambda: plat0.locked, 3, "agent bloklanmadi")
    ok("bloklash: agent bloklandi")
    client0.stop()
    await asyncio.sleep(0.5)
    from tools.simulate_agents import SimPlatform
    from agent.client import AgentClient
    plat0b = SimPlatform(creds[0]["name"], (0, 0, 0))
    client0b = AgentClient(base, target, creds[0]["token"], plat0b, version="sim", platform_name="sim")
    tasks.append(asyncio.create_task(client0b.run_forever()))
    await wait_for(lambda: plat0b.locked and plat0b.lesson, 8, "qayta ulanganda bloklash tiklanmadi")
    ok("agent qayta ishga tushdi: server bloklangan dedi → darhol qayta bloklandi")

    # tanlab bloklash: faqat ro'yxatdagilar; ro'yxatsiz buyruq hech kimga ta'sir qilmaydi
    await t.send(type="unlock", device_ids=[target])
    await wait_for(lambda: not plat0b.locked, 3, "ochilmadi")
    await t.send(type="lock", device_ids=[ids[1], ids[3]])
    await wait_for(lambda: agents[1][0].locked and agents[3][0].locked, 3, "tanlanganlar bloklanmadi")
    await t.send(type="lock")
    await t.send(type="lock_all")  # tasdiqsiz — rad etiladi
    await asyncio.sleep(1)
    assert not plat0b.locked and not agents[2][0].locked and not agents[4][0].locked, "tanlanmagan bloklandi"
    assert "Hech kim tanlanmagan" in t.errors and "Tasdiq kerak" in t.errors
    ok("tanlab bloklash: faqat 2 ta tanlangan; ro'yxatsiz / tasdiqsiz buyruq hech kimga ta'sir qilmadi")

    await t.send(type="lock_all", confirm=True)
    await wait_for(lambda: all(p.locked for p, _ in agents[1:]), 3, "hammasi bloklanmadi")
    await t.send(type="unlock_all", confirm=True)
    await wait_for(lambda: not any(p.locked for p, _ in agents[1:]) and not plat0b.locked, 3, "hammasi ochilmadi")
    ok("hammasini blokla / hammasini och ishladi")

    # dars vaqtida agent o'chdi → 30 s dan keyin offline alert
    n2 = len(t.events)
    agents[3][1].stop()
    await wait_for(lambda: any(e["kind"] == "offline" and e["device_id"] == ids[3] for e in t.events[n2:]),
                   40, "offline alert kelmadi")
    ev = [e for e in t.events[n2:] if e["kind"] == "offline" and e["device_id"] == ids[3]][0]
    assert "agent o'chdi / aloqa uzildi" in ev["text"]
    ok(f"offline alert: «{ev['text']}»")

    # server dars o'rtasida qayta ishga tushdi (Railway redeploy) → dars va bloklash tiklanadi
    await t.send(type="lock", device_ids=[ids[2]])
    await wait_for(lambda: agents[2][0].locked, 3, "bloklanmadi")
    await t.close()
    await asyncio.to_thread(restart_server)
    await wait_for(lambda: agents[2][1].connected is False, 5, "agent uzilganini sezmadi")
    t = Teacher(ws_base + "/ws/teacher")
    await t.open()
    await wait_for(lambda: agents[2][1].connected and agents[1][1].connected, 15, "agentlar qayta ulanmadi")
    assert t.state["lesson"]["active"], "server qayta ishga tushgach dars tiklanmadi"
    assert agents[2][0].locked and agents[2][0].lesson, "qayta ulanganda bloklash yo'qoldi"
    assert next(d for d in t.state["devices"] if d["id"] == ids[2])["locked"]
    assert not agents[1][0].locked
    ok("server qayta ishga tushdi: agentlar qayta ulandi, dars va bloklash saqlandi")

    # dars tugadi → hammasi ochiladi, kadrlar to'xtaydi
    await t.send(type="lesson_stop")
    alive = [agents[i] for i in (1, 2, 4)]
    await wait_for(lambda: not any(p.lesson for p, _ in alive) and not plat0b.lesson, 5, "dars tugamadi")
    assert not any(p.locked for p, _ in alive), "dars tugaganda ochilmadi"
    await asyncio.sleep(0.5)
    t3 = time.monotonic()
    await asyncio.sleep(4)
    assert not t.frames_since(t3), "dars tugagandan keyin kadr keldi"
    ok("dars tugadi: hammasi ochildi, kadrlar to'xtadi")

    # tanlangan o'quvchilar bilan dars: darsga kirmaganlar to'liq jim (dars yo'q, ekran olinmaydi, kadr yo'q)
    plat4, plat1, plat2 = agents[4][0], agents[1][0], agents[2][0]
    grabs_out = (plat4.grabs, plat0b.grabs)
    t4 = time.monotonic()
    await t.send(type="lesson_start", members=[ids[1], ids[2]])
    await wait_for(lambda: plat1.lesson and plat2.lesson, 5, "tanlanganlar darsga kirmadi")
    await wait_for(lambda: {h.device_id for h in t.frames_since(t4, P.KIND_THUMB)} >= {ids[1], ids[2]}, 8,
                   "tanlanganlardan thumbnail kelmadi")
    await asyncio.sleep(2)
    assert not plat4.lesson and not plat0b.lesson, "darsga kirmagan agent dars xabarini oldi"
    assert (plat4.grabs, plat0b.grabs) == grabs_out, "darsga kirmagan agentning ekrani olindi"
    assert not t.frames_since(t4, device_id=ids[4]) and not t.frames_since(t4, device_id=target)
    assert t.state["lesson"]["members"] == 2
    ok("tanlangan 2 o'quvchi bilan dars: qolganlarida dars yo'q, ekran olinmadi, kadr kelmadi")
    t5 = time.monotonic()
    await t.send(type="lesson_add", device_ids=[ids[4]])
    await wait_for(lambda: plat4.lesson, 5, "dars davomida qo'shilmadi")
    await wait_for(lambda: t.frames_since(t5, device_id=ids[4]), 8, "qo'shilgandan kadr kelmadi")
    await t.send(type="lock", device_ids=[ids[2]])
    await wait_for(lambda: plat2.locked, 3, "bloklanmadi")
    await t.send(type="lesson_remove", device_ids=[ids[2]])
    await wait_for(lambda: not plat2.lesson and not plat2.locked, 5, "darsdan chiqarilgan agent jim bo'lmadi")
    g2 = plat2.grabs
    await asyncio.sleep(3)
    assert plat2.grabs == g2 and plat1.lesson and plat4.lesson
    ok("dars davomida qo'shish (kadr keldi) va chiqarish (ochildi, ekran olinmaydi) ishladi")
    await t.send(type="lesson_stop")
    await wait_for(lambda: not plat1.lesson and not plat4.lesson, 5, "dars tugamadi")

    await t.close()
    for _, c in agents:
        c.stop()
    client0b.stop()
    await asyncio.sleep(0.3)
    for task in tasks:
        task.cancel()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows konsolida ✓ belgisi
    port = free_port()
    base, ws_base = f"http://127.0.0.1:{port}", f"ws://127.0.0.1:{port}"
    tmp = tempfile.mkdtemp(prefix="sinf-e2e-")
    env = dict(os.environ, ENROLL_CODE=CODE, DEV_TEACHER_BYPASS="1", DATABASE_PATH=str(Path(tmp) / "e2e.db"),
               PUBLIC_URL=base, BOT_TOKEN="", LOG_LEVEL="WARNING", TEACHER_IDS="1")
    env.pop("RAILWAY_ENVIRONMENT", None)
    servers: list[subprocess.Popen] = []

    def start_server(attempts: int = 2) -> None:
        """Muddatga asoslangan kutish (Windowsda yopiq portga ulanish rad etilishi ~2 s oladi)."""
        for attempt in range(1, attempts + 1):
            proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "server.main:app", "--port", str(port),
                                     "--log-level", "warning"], cwd=ROOT, env=env)
            servers.append(proc)
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    print(f"  ! server yiqildi (kod {proc.returncode}), urinish {attempt}", flush=True)
                    break
                try:
                    urllib.request.urlopen(base + "/health", timeout=1)
                    return
                except OSError:
                    time.sleep(0.2)
            else:
                print(f"  ! server 25 s da javob bermadi, urinish {attempt}", flush=True)
                proc.kill()
                proc.wait(10)
            time.sleep(2)  # port bo'shashi uchun
        raise AssertionError("server ishga tushmadi")

    def restart_server() -> None:
        servers[-1].terminate()
        servers[-1].wait(10)
        start_server()

    try:
        start_server()
        print(f"E2E: server {base}", flush=True)
        asyncio.run(asyncio.wait_for(scenario(base, ws_base, restart_server), 240))
        print("E2E: HAMMASI O'TDI ✅", flush=True)
        return 0
    except (AssertionError, TimeoutError) as e:
        print(f"E2E: XATO ❌ {type(e).__name__}: {e}", flush=True)
        return 1
    finally:
        for s in servers:
            if s.poll() is None:
                s.terminate()
                s.wait(10)


if __name__ == "__main__":
    sys.exit(main())
