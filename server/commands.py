"""Bot buyruqlari mantiqi (aiogram'ga bog'liq emas — testlash oson)."""
from __future__ import annotations

from dataclasses import dataclass, field

from .hub import Hub

Button = tuple[str, str]  # (matn, callback_data)


@dataclass
class Reply:
    text: str
    buttons: list[list[Button]] = field(default_factory=list)


def find_devices(hub: Hub, query: str) -> list[int]:
    """Ism bo'yicha qidirish: avval to'liq mos, keyin barcha so'zlar ichida bo'lganlar."""
    q = " ".join((query or "").lower().split()).lstrip("#")
    if not q:
        return []
    if q.isdigit() and int(q) in hub.devices and not any(q in i.name.lower() for i in hub.devices.values()):
        return [int(q)]
    exact = [did for did, info in hub.devices.items() if info.name.lower() == q]
    if exact:
        return exact
    words = q.split()
    found = [did for did, info in hub.devices.items() if all(w in info.name.lower() for w in words)]
    return sorted(found, key=lambda d: hub.devices[d].name.lower())


def _done_text(hub: Hub, device_id: int, locked: bool) -> str:
    name = hub.name_of(device_id)
    online = "" if device_id in hub.agents else " (hozir offline — ulanganda qo'llanadi)"
    return (f"🔒 {name} bloklandi" if locked else f"🔓 {name} ochildi") + online


def lock_by_id(hub: Hub, device_id: int, locked: bool) -> str:
    err = hub.set_locked(device_id, locked)
    return err or _done_text(hub, device_id, locked)


def lock_command(hub: Hub, query: str, locked: bool) -> Reply:
    if not hub.lesson_active:
        return Reply("Dars boshlanmagan. Avval /dars_boshla")
    action = "lock" if locked else "unlock"
    icon = "🔒" if locked else "🔓"
    if not query.strip():
        ids = [d["id"] for d in hub.device_list() if (d["id"] in hub.locked) != locked]
        if not ids:
            return Reply("Mos qurilma yo'q.")
        return Reply("Qaysi qurilma?", [[(f"{icon} {hub.name_of(i)}", f"{action}:{i}")] for i in ids[:40]])
    ids = find_devices(hub, query)
    if not ids:
        return Reply(f"«{query.strip()}» topilmadi. /holat bilan ro'yxatni ko'ring.")
    if len(ids) == 1:
        return Reply(lock_by_id(hub, ids[0], locked))
    return Reply("Bir nechta mos keldi, tanlang:", [[(f"{icon} {hub.name_of(i)}", f"{action}:{i}")] for i in ids[:40]])


def lock_all_prompt(hub: Hub, locked: bool) -> Reply:
    """/hammasini_blokla, /hammasini_och — xavfli amal: avval tasdiq so'raladi."""
    if not hub.lesson_active:
        return Reply("Dars boshlanmagan. Avval /dars_boshla")
    count = len(hub.devices)
    if not count:
        return Reply("Qurilma yo'q.")
    if locked:
        return Reply(f"{count} ta notebook bloklansinmi?",
                     [[("🔒 Ha, hammasini bloklash", "lockall:yes"), ("Bekor qilish", "lockall:no")]])
    return Reply(f"{count} ta notebook ochilsinmi?",
                 [[("🔓 Ha, hammasini ochish", "unlockall:yes"), ("Bekor qilish", "unlockall:no")]])


def lock_all_command(hub: Hub, locked: bool) -> str:
    count, err = hub.set_locked_all(locked)
    if err:
        return err + ". Avval /dars_boshla"
    return f"🔒 Hammasi bloklandi ({count} ta)" if locked else f"🔓 Hammasi ochildi ({count} ta)"


async def start_lesson_command(hub: Hub, by: str = "") -> str:
    if not await hub.start_lesson(by):
        return "Dars allaqachon boshlangan."
    return (f"✅ Dars boshlandi ({hub.hm()}). Online: {len(hub.agents)}/{len(hub.devices)}.\n"
            f"Dars {hub.settings.lesson_max_minutes} daqiqadan keyin avtomatik tugaydi.")


async def stop_lesson_command(hub: Hub) -> str:
    if not await hub.stop_lesson("teacher"):
        return "Dars boshlanmagan."
    return f"⏹ Dars tugadi ({hub.hm()}). Barcha qurilmalar ochildi, kuzatuv o'chdi."


def status_text(hub: Hub) -> str:
    devices = hub.device_list()
    online = sum(d["online"] for d in devices)
    if hub.lesson_active:
        left = max(0, int((hub.lesson_ends - hub.clock()) // 60))
        head = f"📚 Dars: faol ({hub.hm(hub.lesson_started)} dan, {left} daqiqa qoldi)"
    else:
        head = "📚 Dars: yo'q"
    lines = [head, f"🟢 Online: {online}/{len(devices)}   🔒 Bloklangan: {len(hub.locked)}"]
    if devices:
        lines.append("")
    for d in devices:
        dot = "🟢" if d["online"] else "⚪"
        lock = " 🔒" if d["locked"] else ""
        lines.append(f"{dot} {d['name']}{lock}")
    if not devices:
        lines.append("Hali birorta qurilma ro'yxatdan o'tmagan.")
    return "\n".join(lines)


async def stop_share_command(hub: Hub) -> str:
    """Favqulodda: ustoz ekranini ulashishni to'xtatish (masalan, brauzer osilib qolsa)."""
    if not hub.stop_share("bot"):
        return "Hozir ekran ulashilmayapti."
    return "⏹ Ekran ulashish to'xtatildi. O'quvchilar ekranidagi oyna yopildi."
