"""Bot buyruqlari mantiqi (aiogram'ga bog'liq emas — testlash oson).

Har funksiya `key` — ustoz xonasi (Hub.room_key_for) oladi: bot buyrug'i faqat shu ustozning o'quvchilariga ta'sir
qiladi. Standart — bosh admin xonasi."""
from __future__ import annotations

from dataclasses import dataclass, field

from .hub import ADMIN_ROOM, Hub

Button = tuple[str, str]  # (matn, callback_data)


@dataclass
class Reply:
    text: str
    buttons: list[list[Button]] = field(default_factory=list)


def find_devices(hub: Hub, query: str, key: int = ADMIN_ROOM) -> list[int]:
    """Ism bo'yicha qidirish (faqat shu ustozning o'quvchilari): avval to'liq mos, keyin barcha so'zlar ichida."""
    q = " ".join((query or "").lower().split()).lstrip("#")
    if not q:
        return []
    mine = {did: hub.devices[did] for did in hub.room_devices(key)}
    if q.isdigit() and int(q) in mine and not any(q in i.name.lower() for i in mine.values()):
        return [int(q)]
    exact = [did for did, info in mine.items() if info.name.lower() == q]
    if exact:
        return exact
    words = q.split()
    found = [did for did, info in mine.items() if all(w in info.name.lower() for w in words)]
    return sorted(found, key=lambda d: hub.devices[d].name.lower())


def _done_text(hub: Hub, device_id: int, locked: bool) -> str:
    name = hub.name_of(device_id)
    online = "" if device_id in hub.agents else " (hozir offline — ulanganda qo'llanadi)"
    return (f"🔒 {name} bloklandi" if locked else f"🔓 {name} ochildi") + online


def lock_by_id(hub: Hub, device_id: int, locked: bool, key: int = ADMIN_ROOM) -> str:
    err = hub.set_locked(device_id, locked, key)  # boshqa ustozning qurilmasi → "Qurilma topilmadi"
    return err or _done_text(hub, device_id, locked)


def lock_command(hub: Hub, query: str, locked: bool, key: int = ADMIN_ROOM) -> Reply:
    room = hub.room(key)
    if not room.lesson_active:
        return Reply("Dars boshlanmagan. Avval /dars_boshla")
    action = "lock" if locked else "unlock"
    icon = "🔒" if locked else "🔓"
    if not query.strip():  # ism yo'q — tanlash uchun tugmalar (hech kim avtomatik bloklanmaydi)
        ids = [d["id"] for d in hub.device_list(key) if d["in_lesson"] and (d["id"] in room.locked) != locked]
        if not ids:
            return Reply("Mos qurilma yo'q.")
        return Reply("Qaysi qurilma?", [[(f"{icon} {hub.name_of(i)}", f"{action}:{i}")] for i in ids[:40]])
    ids = find_devices(hub, query, key)
    if not ids:
        return Reply(f"«{query.strip()}» topilmadi. /holat bilan ro'yxatni ko'ring.")
    if len(ids) == 1:
        return Reply(lock_by_id(hub, ids[0], locked, key))
    return Reply("Bir nechta mos keldi, tanlang:", [[(f"{icon} {hub.name_of(i)}", f"{action}:{i}")] for i in ids[:40]])


def lock_all_prompt(hub: Hub, locked: bool, key: int = ADMIN_ROOM) -> Reply:
    """/hammasini_blokla, /hammasini_och — xavfli amal: avval tasdiq so'raladi."""
    room = hub.room(key)
    if not room.lesson_active:
        return Reply("Dars boshlanmagan. Avval /dars_boshla")
    count = len(room.members)
    if not count:
        return Reply("Qurilma yo'q.")
    if locked:
        return Reply(f"{count} ta notebook bloklansinmi?",
                     [[("🔒 Ha, hammasini bloklash", "lockall:yes"), ("Bekor qilish", "lockall:no")]])
    return Reply(f"{count} ta notebook ochilsinmi?",
                 [[("🔓 Ha, hammasini ochish", "unlockall:yes"), ("Bekor qilish", "unlockall:no")]])


def lock_all_command(hub: Hub, locked: bool, key: int = ADMIN_ROOM) -> str:
    count, err = hub.set_locked_all(locked, key)
    if err:
        return err + ". Avval /dars_boshla"
    return f"🔒 Hammasi bloklandi ({count} ta)" if locked else f"🔓 Hammasi ochildi ({count} ta)"


async def start_lesson_command(hub: Hub, by: str = "", group: str = "", key: int = ADMIN_ROOM) -> str:
    """/dars_boshla — o'z sinflarining hammasi bilan; /dars_boshla 7-A — faqat shu sinf bilan."""
    room = hub.room(key)
    if room.lesson_active:
        return "Dars allaqachon boshlangan."
    members, title = None, None
    if group.strip():
        gid = hub.find_group(group, key)
        if gid is None:
            names = ", ".join(g["name"] for g in hub.group_list(key)) or "hali sinf yo'q"
            return f"«{group.strip()}» sinfi topilmadi. Sinflaringiz: {names}"
        members = [d for d, i in hub.devices.items() if i.group_id == gid]
        if not members:
            return f"«{hub.classes[gid].name}» sinfida o'quvchi yo'q. Panel → Sozlamalar → Sinflar."
        title = hub.classes[gid].name
    await hub.start_lesson(by, members, title, key)
    online = sum(1 for d in room.members if d in hub.agents)
    who = f"{title}: " if title else ""
    return (f"✅ Dars boshlandi ({hub.hm()}). {who}{len(room.members)} o'quvchi, online: {online}.\n"
            f"Dars {hub.settings.lesson_max_minutes} daqiqadan keyin avtomatik tugaydi.")


async def stop_lesson_command(hub: Hub, key: int = ADMIN_ROOM) -> str:
    if not await hub.stop_lesson("teacher", key):
        return "Dars boshlanmagan."
    return f"⏹ Dars tugadi ({hub.hm()}). Barcha qurilmalar ochildi, kuzatuv o'chdi."


def status_text(hub: Hub, key: int = ADMIN_ROOM) -> str:
    room = hub.room(key)
    devices = hub.device_list(key)
    online = sum(d["online"] for d in devices)
    if room.lesson_active:
        left = max(0, int((room.lesson_ends - hub.clock()) // 60))
        title = f"{room.lesson_title}, " if room.lesson_title else ""
        head = (f"📚 Dars: faol ({title}{hub.hm(room.lesson_started)} dan, {left} daqiqa qoldi, "
                f"{len(room.members)} o'quvchi)")
    else:
        head = "📚 Dars: yo'q"
    lines = [head, f"🟢 Online: {online}/{len(devices)}   🔒 Bloklangan: {len(room.locked)}"]
    if devices:
        lines.append("")
    for d in devices:
        dot = "🟢" if d["online"] else "⚪"
        lock = " 🔒" if d["locked"] else ""
        out = " — darsda emas" if room.lesson_active and not d["in_lesson"] else ""
        lines.append(f"{dot} {d['name']}{lock}{out}")
    if not devices:
        lines.append("Hali birorta qurilma ro'yxatdan o'tmagan.")
    return "\n".join(lines)


async def stop_share_command(hub: Hub, key: int = ADMIN_ROOM) -> str:
    """Favqulodda: ustoz ekranini ulashishni to'xtatish (masalan, brauzer osilib qolsa)."""
    if not hub.stop_share("bot", key):
        return "Hozir ekran ulashilmayapti."
    return "⏹ Ekran ulashish to'xtatildi. O'quvchilar ekranidagi oyna yopildi."
