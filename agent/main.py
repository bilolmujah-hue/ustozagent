"""Agent kirish nuqtasi: `python -m agent` yoki SinfNazorat.exe."""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import build_info, config, selfinstall, watchdog
from .capture import ScreenGrabber
from .client import AgentClient
from .enroll import enroll
from .joincode import clean_code, code_from_filename

log = logging.getLogger("agent")
PLATFORM_NAME = "mac" if sys.platform == "darwin" else "windows"


def log_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Logs"
    else:
        base = Path.home() / ".cache"
    return base / "SinfNazorat"


def setup_logging(debug: bool, filename: str = "agent.log") -> None:
    handlers: list[logging.Handler] = []
    try:
        d = log_dir()
        d.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(d / filename, maxBytes=1_000_000, backupCount=2, encoding="utf-8"))
    except OSError:
        pass
    if sys.stderr is not None:  # PyInstaller --noconsole da stderr yo'q
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.DEBUG if debug else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("websockets").setLevel(logging.INFO)  # har bir kadrni logga yozmasin


def set_dpi_aware() -> None:
    """Yuqori DPI ekranlarda Tk va mss bir xil (fizik) piksellarni ishlatsin."""
    if sys.platform != "win32":
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


_instance = watchdog.InstanceLock()  # bitta sessiyada bitta agent (mutex jarayon tirik ekan band)


ALREADY_RUNNING_MSG = ("Sinf nazorat bu kompyuterda allaqachon ishlayapti.\n"
                       "Ism so'ralgan oyna ochiq bo'lsa, uni pastki paneldan toping.")


def resolve_running_instance() -> bool:
    """Agent mutexi band. True — boshqa joydagi eski nusxa to'xtatildi va mutex endi bizda.

    O'quvchi .exe ni bosganda hech narsa ko'rinmay chiqib ketmasligi kerak (eski sinov/Downloads nusxasi
    mutexni ushlab tursa, yangi o'rnatilgan agent ism oynasini ochmay qolardi).
    """
    if not (watchdog.frozen() and sys.platform == "win32"):
        log.info("agent allaqachon ishlayapti")
        return False
    me = Path(sys.executable)
    try:
        others = selfinstall.other_instances()
    except Exception:
        log.exception("jarayonlar ro'yxatini olib bo'lmadi")
        others = []
    action = selfinstall.conflict_action(me, [p for _, p in others])
    if action == "takeover":
        foreign = [(pid, p) for pid, p in others if not selfinstall.same_path(p, me)]
        log.warning("boshqa joydagi agent nusxasi to'xtatilmoqda: %s", ", ".join(f"{p} ({pid})" for pid, p in foreign))
        selfinstall.kill_pids([pid for pid, _ in foreign])
        for _ in range(20):
            if _instance.acquire(watchdog.ROLE_AGENT):
                return True
            time.sleep(0.5)
        log.error("eski nusxa to'xtatildi, lekin mutex bo'shamadi")
    log.info("agent allaqachon ishlayapti (%s)", action)
    if action != "exit" and not os.environ.get(watchdog.SPAWNED_ENV):
        selfinstall.message_box(ALREADY_RUNNING_MSG)
    return False


def drop_foreign_server(cfg: config.AgentConfig) -> config.AgentConfig:
    """.exe ichiga server manzili yozilgan bo'lsa, boshqa serverga tegishli eski config (sinov, eski domen)
    hisobga olinmaydi: aks holda agent o'lik serverga cheksiz ulanib, ism oynasini hech qachon ochmaydi."""
    baked = build_info.SERVER_URL.strip().rstrip("/")
    saved = (cfg.server_url or "").strip().rstrip("/")
    if baked and saved and saved != baked:
        log.warning("config.json boshqa serverga tegishli (%s) — %s uchun qayta ro'yxatdan o'tiladi", saved, baked)
        return config.AgentConfig()
    return cfg


def selftest() -> int:
    """CI/o'rnatishdan keyin: barcha modullar .exe ichida bormi (oyna ochmaydi, serverga ulanmaydi)."""
    import tkinter  # noqa: F401

    import PIL.Image  # noqa: F401
    import websockets  # noqa: F401

    from . import capture, client, enroll as _enroll, policy, ui_enroll, ui_share, ui_theme, ui_tk, ui_widgets  # noqa: F401
    if sys.platform == "win32":
        import psutil  # noqa: F401
        import win32gui  # noqa: F401

        import pystray._win32  # noqa: F401  (tray ikonkasi; PyInstaller hidden-import tekshiruvi)

        from . import tray  # noqa: F401
        from .windows import apps, keyhook  # noqa: F401
        apps.WindowsApps()
    log.info("selftest OK (%s) server=%s", build_info.VERSION, build_info.SERVER_URL or "-")
    return 0


class DesktopPlatform:
    """AgentClient uchun platforma: ekran olish (mss) + Tk UI."""

    def __init__(self, ui, grabber: ScreenGrabber, on_auth_failed):
        self.ui, self.grabber, self._on_auth_failed = ui, grabber, on_auth_failed
        self.apps = make_app_monitor()

    def grab(self):
        return self.grabber.grab()

    def apply_lock(self, locked: bool) -> None:
        self.ui.apply_lock(locked)

    def set_lesson(self, active: bool) -> None:
        self.ui.set_lesson(active)

    def set_connected(self, connected: bool) -> None:
        self.ui.set_connected(connected)

    def set_name(self, name: str) -> None:
        self.ui.set_name(name)

    def set_share(self, active: bool) -> None:
        self.ui.set_share(active)

    def share_frame(self, jpeg: bytes) -> None:
        self.ui.share_frame(jpeg)

    def set_share_shown_callback(self, cb) -> None:
        self.ui.set_share_shown_callback(cb)

    def on_auth_failed(self, reason: str = "revoked") -> None:
        self._on_auth_failed(reason)

    def foreground(self):
        return self.apps.foreground() if self.apps else None

    def background(self):
        return self.apps.background() if self.apps else ([], [])


def make_app_monitor():
    """Ilova nazorati (faqat Windows hozircha; macOS — 9-bosqich)."""
    if sys.platform != "win32":
        return None
    try:
        from .windows.apps import WindowsApps
        return WindowsApps()
    except Exception:
        log.exception("ilova nazorati ishga tushmadi (pywin32/psutil?)")
        return None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="SinfNazorat", description="Sinf nazorat agenti")
    p.add_argument("--server", help="Server manzili (https://...) — build_info/config ni almashtiradi")
    p.add_argument("--config", type=Path, help="config.json yo'li")
    p.add_argument("--reset", action="store_true", help="Ro'yxatdan o'tish ma'lumotlarini o'chirish")
    p.add_argument("--debug", action="store_true")
    p.add_argument("--guard", action="store_true", help=argparse.SUPPRESS)  # watchdog kuzatuvchi jarayoni
    p.add_argument("--watchdog", dest="watchdog", action="store_true", default=None,
                   help="kuzatuvchi jarayonni yoqish (.exe da standart yoqilgan)")
    p.add_argument("--no-watchdog", dest="watchdog", action="store_false")
    p.add_argument("--selftest", action="store_true", help="modullarni tekshirib chiqish (CI)")
    p.add_argument("--portable", action="store_true",
                   help="o'zini %%LOCALAPPDATA%% ga o'rnatmasdan shu joydan ishlash (test)")
    p.add_argument("--uninstall", action="store_true", help="admin'siz o'rnatishni o'chirish")
    p.add_argument("--join", help="sinf ulanish kodi (odatda fayl nomidan: SinfNazorat-<KOD>.exe)")
    p.add_argument("--version", action="version", version=build_info.VERSION)
    args = p.parse_args(argv)

    cfg_path = args.config or config.default_config_path()
    # sinf kodi: --join yoki fayl nomi. O'rnatilgan nusxa boshqa nomda — shuning uchun passthrough orqali uzatiladi
    join_code = clean_code(args.join) or (code_from_filename(sys.executable) if watchdog.frozen() else None)
    # agent ↔ guard qayta ishga tushirganda shu argumentlar uzatiladi
    passthrough = ((["--server", args.server] if args.server else [])
                   + (["--config", str(args.config)] if args.config else [])
                   + (["--debug"] if args.debug else [])
                   + (["--watchdog"] if args.watchdog else [])
                   + (["--portable"] if args.portable else [])
                   + (["--join", join_code] if join_code else []))
    if args.guard:
        setup_logging(args.debug, "guard.log")
        return watchdog.run_guard(passthrough, cfg_path, lambda: config.load(cfg_path).enrolled)

    setup_logging(args.debug)
    if args.selftest:
        return selftest()
    if args.uninstall:
        selfinstall.message_box(selfinstall.uninstall_user(Path(sys.executable)))
        return 0
    if watchdog.frozen() and sys.platform == "win32" and not args.portable:
        try:
            if selfinstall.handoff(Path(sys.executable), passthrough):
                log.info("o'rnatilgan nusxaga topshirildi")
                return 0
        except Exception:
            log.exception("o'z-o'zini o'rnatib bo'lmadi — shu joydan ishlaymiz")
    set_dpi_aware()
    stop_flag = watchdog.stop_flag_path(cfg_path)
    if stop_flag.exists():
        log.info("stop.flag bor (%s) — agent ishga tushmaydi", stop_flag)
        return 0
    if not _instance.acquire(watchdog.ROLE_AGENT) and not resolve_running_instance():
        return 0
    if args.reset:
        config.clear_credentials(cfg_path)
    cfg = config.load(cfg_path)
    if args.config is None and not os.environ.get("SINF_CONFIG"):  # sinovlar o'z config'ini beradi
        cfg = drop_foreign_server(cfg)
    if args.server:
        cfg.server_url = args.server.strip().rstrip("/")
    log.info("agent %s ishga tushdi, config: %s, server: %s", build_info.VERSION, cfg_path, cfg.effective_server)

    from .ui_tk import TkUI
    grabber = ScreenGrabber()
    ui = TkUI(monitors=grabber.monitors)

    def start_client(c: config.AgentConfig) -> None:
        platform = DesktopPlatform(ui, grabber, on_auth_failed)
        client = AgentClient(c.effective_server, c.device_id, c.token, platform,
                             version=build_info.VERSION, platform_name=PLATFORM_NAME)
        threading.Thread(target=lambda: asyncio.run(client.run_forever()), name="net", daemon=True).start()

    def show_enroll(message: str = "") -> None:
        def submit(server: str, name: str, code: str) -> dict:
            return enroll(server, name, code, PLATFORM_NAME)

        def on_success(result: dict, server: str) -> None:
            c = config.load(cfg_path)
            # .exe dagi manzil bo'lsa saqlamaymiz; eski (boshqa server) manzil ham qolib ketmasin
            c.server_url = server if server and server != build_info.SERVER_URL.strip().rstrip("/") else ""
            c.device_id, c.token, c.name = result["device_id"], result["token"], result["name"]
            try:
                config.save(c, cfg_path)
            except OSError as e:
                log.error("config.json saqlanmadi: %s", e)
            start_client(c)

        current = cfg.effective_server
        ui.show_enroll(current, ask_server=not current, submit=submit, on_success=on_success, message=message,
                       code=join_code or "")

    def on_auth_failed(reason: str = "revoked") -> None:  # tarmoq oqimidan
        try:
            config.clear_credentials(cfg_path)
        except OSError:
            pass
        message = ("Ustoz ro'yxatdan o'tish so'rovingizni rad etdi. Ismingizni to'g'ri yozib qayta yuboring."
                   if reason == "rejected" else "Bu qurilma ro'yxatdan o'chirilgan. Qayta ro'yxatdan o'ting.")
        ui.call(show_enroll, message)

    use_watchdog = watchdog.frozen() if args.watchdog is None else args.watchdog
    if use_watchdog and sys.platform == "win32":
        watchdog.guard_agent_side(passthrough, cfg_path)
    if cfg.enrolled and cfg.effective_server:
        start_client(cfg)
    else:
        show_enroll()
    ui.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
