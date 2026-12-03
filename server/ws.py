"""WebSocket handlerlari: /ws/agent va /ws/teacher."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging

from fastapi import WebSocket, WebSocketDisconnect

from shared.protocol import CLOSE_AUTH, CLOSE_RATE

from .auth import client_ip, resolve_teacher
from .peers import WsPeer
from .websession import COOKIE_NAME

log = logging.getLogger(__name__)

AUTH_TIMEOUT_S = 10


async def _first_json(ws: WebSocket) -> dict | None:
    try:
        msg = await asyncio.wait_for(ws.receive(), AUTH_TIMEOUT_S)
    except (asyncio.TimeoutError, WebSocketDisconnect, RuntimeError):
        return None
    text = msg.get("text")
    if not text or len(text) > 8192:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


async def _pump(ws: WebSocket, peer: WsPeer, on_text, on_bytes) -> None:
    """Kiruvchi xabarlarni o'qish sikli; writer parallel ishlaydi."""
    writer = asyncio.create_task(peer.writer())
    try:
        while not peer.closed:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            data = msg.get("bytes")
            if data is not None:
                if on_bytes:
                    on_bytes(data)
                continue
            text = msg.get("text")
            if text is None or len(text) > 64 * 1024:
                continue
            try:
                obj = json.loads(text)
            except ValueError:
                continue
            if isinstance(obj, dict):
                await on_text(obj)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        if peer.closed and not writer.done():
            # close kadrini yuborishga ulgursin
            with contextlib.suppress(asyncio.TimeoutError, Exception):
                await asyncio.wait_for(asyncio.shield(writer), 2)
        writer.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await writer


async def agent_ws(ws: WebSocket) -> None:
    app = ws.app
    hub, settings, tracker = app.state.hub, app.state.settings, app.state.auth_tracker
    ip = client_ip(ws.headers, ws.client.host if ws.client else None, settings.trust_proxy)
    await ws.accept()
    hello = await _first_json(ws)
    ok = False
    if hello and hello.get("type") == "hello":
        ok = await hub.authenticate_agent(hello.get("device_id"), hello.get("token"))
    if not ok:
        # IP ban faqat noto'g'ri urinishlarni to'xtatadi: sinf bitta NAT IP ortida, bitta o'quvchining
        # noto'g'ri urinishlari boshqa (to'g'ri tokenli) agentlarni uzib qo'ymasligi kerak.
        # Ban paytida 4429 — agent 4401 ni "revoke" deb tushunib credentiallarini o'chirmasin.
        banned = tracker.is_banned(ip)
        tracker.fail(ip)
        with contextlib.suppress(Exception):
            await ws.close(CLOSE_RATE if banned else CLOSE_AUTH, "banned" if banned else "auth")
        return
    device_id = hello["device_id"]
    platform = str(hello.get("platform") or "windows")[:16]
    peer = WsPeer(ws)
    session = hub.agent_connected(device_id, peer, platform, ip)
    with contextlib.suppress(Exception):
        await hub.db.touch_device(device_id, platform)
    log.info("agent ulandi: %s (%s) %s", device_id, hub.name_of(device_id), ip)
    try:
        await _pump(ws, peer, lambda m: hub.agent_text(session, m), lambda b: hub.agent_frame(session, b))
    finally:
        hub.agent_disconnected(session)
        log.info("agent uzildi: %s", device_id)


async def teacher_ws(ws: WebSocket) -> None:
    app = ws.app
    hub, settings, tracker = app.state.hub, app.state.settings, app.state.auth_tracker
    raw_host = ws.client.host if ws.client else None
    ip = client_ip(ws.headers, raw_host, settings.trust_proxy)
    await ws.accept()
    first = await _first_json(ws)
    teacher = None
    if first and first.get("type") == "auth":
        h = ws.headers
        teacher = await resolve_teacher(app.state, str(first.get("init_data") or ""), ws.cookies.get(COOKIE_NAME),
                                        raw_host, h.get("origin"), h.get("sec-fetch-site"), h.get("host"))
    if not teacher:  # haqiqiy ustoz (to'g'ri initData) IP ban bo'lsa ham kiradi
        banned = tracker.is_banned(ip)
        tracker.fail(ip)
        message = "Juda ko'p urinish, keyinroq qayta urining" if banned else "Ruxsat yo'q"
        with contextlib.suppress(Exception):
            await ws.send_json({"type": "error", "message": message, "fatal": True})
            await ws.close(CLOSE_RATE if banned else CLOSE_AUTH, "auth")
        return
    peer = WsPeer(ws)
    room = hub.room_key_for(teacher)
    events = await hub.db.recent_events(100, room=room)  # faqat o'z xonasining lentasi
    session = hub.teacher_connected(peer, teacher, events)
    log.info("ustoz ulandi: %s (%s, xona %s)", teacher.id, teacher.role, room)
    try:
        # binary: ustoz ekrani kadrlari (ulashish paytida)
        await _pump(ws, peer, lambda m: hub.teacher_command(session, m), lambda b: hub.teacher_frame(session, b))
    finally:
        hub.teacher_disconnected(session)
