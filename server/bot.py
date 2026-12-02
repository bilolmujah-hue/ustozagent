"""Telegram bot (aiogram 3, polling). Faqat TEACHER_IDS dagilarga javob beradi."""
from __future__ import annotations

import asyncio
import contextlib
import logging

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BotCommand, BotCommandScopeChat, BufferedInputFile, CallbackQuery, InlineKeyboardButton,
    InlineKeyboardMarkup, MenuButtonWebApp, Message, WebAppInfo,
)

from . import commands as cmd
from .config import Settings
from .download import download_url, invite_text, qr_png
from .hub import Hub

log = logging.getLogger(__name__)

BOT_COMMANDS = [
    BotCommand(command="dars_boshla", description="Darsni boshlash: /dars_boshla yoki /dars_boshla 7-A"),
    BotCommand(command="dars_tugat", description="Darsni tugatish"),
    BotCommand(command="holat", description="Qurilmalar holati"),
    BotCommand(command="blokla", description="Bloklash: /blokla ism"),
    BotCommand(command="och", description="Ochish: /och ism"),
    BotCommand(command="hammasini_blokla", description="Hammasini bloklash"),
    BotCommand(command="hammasini_och", description="Hammasini ochish"),
    BotCommand(command="havola", description="O'quvchilar uchun yuklab olish havolasi + QR"),
    BotCommand(command="panel", description="Panelni kompyuter brauzerida ochish (bir martalik havola)"),
    BotCommand(command="ulashish_toxtat", description="Ekran ulashishni favqulodda to'xtatish"),
    BotCommand(command="start", description="Panelni ochish"),
]


def _kb(buttons: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup | None:
    if not buttons:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=d) for t, d in row] for row in buttons
    ])


def _panel_kb(settings: Settings, login_url: str | None = None) -> InlineKeyboardMarkup | None:
    """Web App tugmasi (Telegram ichida) + ixtiyoriy "Kompyuterda ochish" (bir martalik havola, brauzerda)."""
    if not settings.public_url.startswith("https://"):
        return None  # Telegram Web App va URL tugmalari faqat HTTPS bilan
    rows = [[InlineKeyboardButton(text="📺 Panelni ochish", web_app=WebAppInfo(url=settings.panel_url))]]
    if login_url:
        rows.append([InlineKeyboardButton(text="🖥 Kompyuterda ochish", url=login_url)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


BROWSER_HINT = ("🖥 «Kompyuterda ochish» — panel kompyuterdagi brauzerda (Chrome) to'liq ochiladi: ekran ulashish "
                "faqat shu yerda ishlaydi. Havola 5 daqiqa amal qiladi va bir marta ishlaydi.")


class TelegramNotifier:
    """Alertlarni hamma ustozlarga yuboradi."""

    def __init__(self, bot: Bot, settings: Settings):
        self.bot, self.settings = bot, settings

    async def _send(self, text: str, markup=None) -> None:
        for chat_id in self.settings.teacher_ids:
            try:
                await self.bot.send_message(chat_id, text, reply_markup=markup)
            except Exception as e:  # ustoz botni boshlamagan bo'lishi mumkin
                log.warning("Telegram %s ga yuborilmadi: %s", chat_id, e)

    async def alert(self, text: str, device_id: int | None) -> None:
        markup = None
        if device_id is not None:
            markup = _kb([[("🔒 Blokla", f"lock:{device_id}"), ("E'tibor bermaslik", "ign")]])
        await self._send(text, markup)

    async def info(self, text: str) -> None:
        await self._send(text)

    async def enroll_request(self, device_id: int, name: str, platform: str, hm: str) -> None:
        os_name = {"windows": "Windows", "mac": "Mac", "sim": "simulyator"}.get(platform, platform)
        markup = _kb([[("✅ Qabul", f"approve:{device_id}"), ("❌ Rad", f"reject:{device_id}")]])
        await self._send(f"📥 {name} ulanmoqchi ({os_name}, {hm})", markup)


def build_router(hub: Hub, settings: Settings, web_auth=None) -> Router:
    router = Router(name="teacher")

    def login_url(m: Message) -> str | None:
        if web_auth is None or not settings.public_url.startswith("http"):
            return None
        return web_auth.login_url(web_auth.issue_login(m.from_user.id, m.from_user.full_name))
    teacher_only = F.from_user.id.in_(settings.teacher_ids)
    router.message.filter(teacher_only)       # begonalarga umuman javob yo'q
    router.callback_query.filter(teacher_only)

    @router.message(CommandStart())
    async def start(m: Message) -> None:
        if settings.public_url.startswith("https://"):
            with contextlib.suppress(Exception):
                await m.bot.set_chat_menu_button(
                    chat_id=m.chat.id,
                    menu_button=MenuButtonWebApp(text="Panel", web_app=WebAppInfo(url=settings.panel_url)))
            with contextlib.suppress(Exception):
                await m.bot.set_my_commands(BOT_COMMANDS, scope=BotCommandScopeChat(chat_id=m.chat.id))
        await m.answer("Assalomu alaykum! Sinf nazorat paneli:\n\n" + cmd.status_text(hub)
                       + "\n\n" + BROWSER_HINT, reply_markup=_panel_kb(settings, login_url(m)))

    @router.message(Command("panel"))
    async def panel(m: Message) -> None:
        url = login_url(m)
        if not url:
            await m.answer("PUBLIC_URL sozlanmagan.")
            return
        kb = _panel_kb(settings, url)
        if kb is None:  # lokal (http) — Telegram URL tugmani qabul qilmaydi, havolani matn sifatida
            await m.answer(f"Kompyuterda ochish (5 daqiqa, bir marta):\n{url}")
            return
        await m.answer(BROWSER_HINT, reply_markup=kb)

    @router.message(Command("dars_boshla"))
    async def lesson_start(m: Message, command: CommandObject) -> None:
        text = await cmd.start_lesson_command(hub, m.from_user.full_name, command.args or "")
        await m.answer(text, reply_markup=_panel_kb(settings))

    @router.message(Command("ulashish_toxtat"))
    async def share_stop(m: Message) -> None:
        await m.answer(await cmd.stop_share_command(hub))

    @router.message(Command("dars_tugat"))
    async def lesson_stop(m: Message) -> None:
        await m.answer(await cmd.stop_lesson_command(hub))

    @router.message(Command("holat"))
    async def status(m: Message) -> None:
        await m.answer(cmd.status_text(hub))

    @router.message(Command("blokla"))
    async def lock(m: Message, command: CommandObject) -> None:
        r = cmd.lock_command(hub, command.args or "", True)
        await m.answer(r.text, reply_markup=_kb(r.buttons))

    @router.message(Command("och"))
    async def unlock(m: Message, command: CommandObject) -> None:
        r = cmd.lock_command(hub, command.args or "", False)
        await m.answer(r.text, reply_markup=_kb(r.buttons))

    @router.message(Command("hammasini_blokla"))
    async def lock_all(m: Message) -> None:
        r = cmd.lock_all_prompt(hub, True)  # tasdiq so'raladi
        await m.answer(r.text, reply_markup=_kb(r.buttons))

    @router.message(Command("hammasini_och"))
    async def unlock_all(m: Message) -> None:
        r = cmd.lock_all_prompt(hub, False)
        await m.answer(r.text, reply_markup=_kb(r.buttons))

    @router.callback_query(F.data.regexp(r"^(lockall|unlockall):(yes|no)$"))
    async def cb_lock_all(c: CallbackQuery) -> None:
        action, answer = c.data.split(":")
        text = cmd.lock_all_command(hub, action == "lockall") if answer == "yes" else "Bekor qilindi"
        await c.answer(text[:190])
        with contextlib.suppress(Exception):
            await c.message.edit_text(f"{c.message.text}\n→ {text}", reply_markup=None)

    @router.callback_query(F.data.regexp(r"^(lock|unlock):\d+$"))
    async def cb_lock(c: CallbackQuery) -> None:
        action, raw_id = c.data.split(":")
        text = cmd.lock_by_id(hub, int(raw_id), action == "lock")
        await c.answer(text[:190])
        with contextlib.suppress(Exception):
            await c.message.edit_reply_markup(reply_markup=None)
            await c.message.reply(text)

    @router.message(Command("havola"))
    async def invite(m: Message) -> None:
        url = download_url(settings)
        if not settings.public_url.startswith("http"):
            await m.answer("PUBLIC_URL sozlanmagan.")
            return
        await m.answer_photo(BufferedInputFile(qr_png(url), "sinf-nazorat-qr.png"), caption=invite_text(settings))
        if not settings.github_token:
            await m.answer("⚠️ Serverda GITHUB_TOKEN yo'q — havola hozircha fayl bermaydi (docs/RAILWAY.md).")

    @router.callback_query(F.data.regexp(r"^(approve|reject):\d+$"))
    async def cb_enroll(c: CallbackQuery) -> None:
        action, raw_id = c.data.split(":")
        did = int(raw_id)
        name = hub.pending[did].name if did in hub.pending else f"#{did}"
        if action == "approve":
            err = await hub.approve_device(did)
            text = err or f"✅ {name} qabul qilindi"
        else:
            err = await hub.reject_device(did)
            text = err or f"❌ {name} rad etildi"
        await c.answer(text[:190])
        with contextlib.suppress(Exception):
            await c.message.edit_text(f"{c.message.text}\n→ {text}", reply_markup=None)

    @router.callback_query(F.data == "ign")
    async def cb_ignore(c: CallbackQuery) -> None:
        await c.answer("E'tiborsiz qoldirildi")
        with contextlib.suppress(Exception):
            await c.message.edit_reply_markup(reply_markup=None)

    return router


class BotRunner:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.bot = Bot(settings.bot_token)
        self.dp = Dispatcher()
        self.notifier = TelegramNotifier(self.bot, settings)
        self.task: asyncio.Task | None = None

    def attach(self, hub: Hub, web_auth=None) -> None:
        self.dp.include_router(build_router(hub, self.settings, web_auth))

    async def start(self) -> None:
        for chat_id in self.settings.teacher_ids:
            with contextlib.suppress(Exception):
                await self.bot.set_my_commands(BOT_COMMANDS, scope=BotCommandScopeChat(chat_id=chat_id))
        self.task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        try:
            await self.dp.start_polling(self.bot, handle_signals=False,
                                        allowed_updates=["message", "callback_query"])
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Bot polling to'xtadi (BOT_TOKEN to'g'rimi?)")

    async def stop(self) -> None:
        with contextlib.suppress(Exception):
            await self.dp.stop_polling()
        if self.task:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self.task
        with contextlib.suppress(Exception):
            await self.bot.session.close()
