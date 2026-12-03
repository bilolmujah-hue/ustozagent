"""FastAPI ilovasi: WebSocket, REST, panel static, bot polling — bitta jarayonda."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import api
from .alerts import LogNotifier, Notifier
from .auth import FailedAuthTracker
from .config import Settings
from .db import Database
from .download import AgentDownloads
from .hub import Hub
from .websession import WebAuth
from .ws import agent_ws, teacher_ws

log = logging.getLogger("server")

_SECRET_QUERY = re.compile(r"([?&](?:t|token|init_data)=)[^&\s]+")


def _mask(m: re.Match) -> str:
    return m.group(1) + "***"


class RedactSecrets(logging.Filter):
    """uvicorn kirish logida bir martalik kirish havolasi (`/auth/login?t=...`) va boshqa tokenlar yashiriladi."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(_SECRET_QUERY.sub(_mask, a) if isinstance(a, str) else a for a in record.args)
        elif isinstance(record.msg, str):
            record.msg = _SECRET_QUERY.sub(_mask, record.msg)
        return True


def install_log_redaction() -> None:
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, RedactSecrets) for f in access.filters):
        access.addFilter(RedactSecrets())

PANEL_DIR = Path(__file__).resolve().parent.parent / "panel"
TICK_S = 2.0


async def _tick_loop(hub: Hub, tracker: FailedAuthTracker, app_state=None) -> None:
    n = 0
    while True:
        await asyncio.sleep(TICK_S)
        n += 1
        try:
            await hub.tick()
            tracker.cleanup()
            web = getattr(app_state, "web_auth", None)
            if web and n % 300 == 0:  # ~10 daqiqada bir: eskirgan sessiyalar
                await web.cleanup()
            for extra in (getattr(app_state, "enroll_limiter", None), getattr(app_state, "download_limiter", None)):
                if extra:
                    extra.cleanup()
        except Exception:
            log.exception("tick xatosi")


def create_app(settings: Settings | None = None, notifier: Notifier | None = None,
               start_bot: bool = True) -> FastAPI:
    install_log_redaction()
    settings = settings or Settings.from_env()
    logging.basicConfig(level=getattr(logging, settings.log_level, logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.database_path)
        await db.open()
        runner = None
        used_notifier = notifier
        if used_notifier is None:
            if start_bot and settings.bot_token:
                from .bot import BotRunner
                runner = BotRunner(settings)
                used_notifier = runner.notifier
            else:
                log.warning("BOT_TOKEN yo'q — Telegram xabarlari faqat logga yoziladi")
                used_notifier = LogNotifier()
        hub = Hub(db, settings, used_notifier)
        await hub.load()
        tracker = FailedAuthTracker()
        # brauzer sessiyasi: bosh admin yoki faol (bloklanmagan) ustoz — har so'rovda tekshiriladi
        web_auth = WebAuth(db, settings, allowed=lambda uid: hub.role_of(uid) is not None)
        await web_auth.open()
        app.state.web_auth = web_auth
        app.state.settings, app.state.hub, app.state.db, app.state.auth_tracker = settings, hub, db, tracker
        # kodsiz (tasdiq kutadigan) ro'yxatdan o'tish: IP bo'yicha 10 daqiqada 40 ta (sinf bitta NAT ortida)
        app.state.enroll_limiter = FailedAuthTracker(limit=40, window=600, ban_for=600)
        app.state.download_limiter = FailedAuthTracker(limit=60, window=3600, ban_for=1800)
        cache_dir = Path(settings.database_path).resolve().parent / "agent" \
            if settings.database_path != ":memory:" else Path("data") / "agent"
        app.state.downloads = AgentDownloads(settings, cache_dir)
        if settings.bypass_requested_in_prod:
            log.error("XAVFSIZLIK: DEV_TEACHER_BYPASS=1 productionda — e'tiborsiz qoldirildi (panelga faqat "
                      "Telegram/brauzer sessiyasi bilan kiriladi). Railway → Variables dan o'chiring.")
        if settings.is_production:
            for problem in settings.problems():
                log.warning("SOZLAMA: %s", problem)
            log.info("production: %s, baza: %s", settings.public_url or "?", settings.database_path)
        if settings.bypass_allowed:
            log.warning("DEV_TEACHER_BYPASS yoqilgan — faqat localhost uchun! Productionda ishlatmang.")
        if not settings.enroll_code:
            log.info("ENROLL_CODE bo'sh — o'quvchilar sinf kodi bilan yoki bosh admin tasdig'i bilan ulanadi")
        if runner:
            runner.attach(hub, web_auth)
            await runner.start()
        ticker = asyncio.create_task(_tick_loop(hub, tracker, app.state))
        try:
            yield
        finally:
            ticker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await ticker
            await hub.shutdown()
            if runner:
                await runner.stop()
            await db.close()

    app = FastAPI(title="Sinf nazorat", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(api.router)
    app.add_api_websocket_route("/ws/agent", agent_ws)
    app.add_api_websocket_route("/ws/teacher", teacher_ws)

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse("/panel/")

    app.mount("/panel", StaticFiles(directory=PANEL_DIR, html=True), name="panel")
    return app


app = create_app()
