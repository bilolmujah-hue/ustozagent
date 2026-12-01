"""Bot buyruqlari marshruti (aiogram'siz, sof mantiq)."""
from server import commands as cmd
from server.auth import hash_token

from .conftest import FakePeer


async def setup(hub):
    ids = {}
    for name in ["Aliyev Vali", "Aliyeva Malika", "Karimov Sardor", "Notebook 5", "Notebook 15"]:
        ids[name] = await hub.enroll(name, hash_token(name), "windows")
    return ids


async def test_find_devices(hub):
    ids = await setup(hub)
    assert cmd.find_devices(hub, "karim") == [ids["Karimov Sardor"]]
    assert set(cmd.find_devices(hub, "ali")) == {ids["Aliyev Vali"], ids["Aliyeva Malika"]}
    assert cmd.find_devices(hub, "ALIYEV vali") == [ids["Aliyev Vali"]]
    assert cmd.find_devices(hub, "notebook 5") == [ids["Notebook 5"]]  # to'liq mos ustun
    assert cmd.find_devices(hub, "yo'q") == []
    assert cmd.find_devices(hub, "") == []


async def test_lock_command_flow(hub):
    ids = await setup(hub)
    r = cmd.lock_command(hub, "karim", True)
    assert "Dars boshlanmagan" in r.text
    await cmd.start_lesson_command(hub)
    p = FakePeer()
    hub.agent_connected(ids["Karimov Sardor"], p)
    r = cmd.lock_command(hub, "karim", True)
    assert r.text == "🔒 Karimov Sardor bloklandi" and not r.buttons
    assert p.last("lock")["locked"] is True
    r = cmd.lock_command(hub, "ali", True)
    assert r.text.startswith("Bir nechta") and len(r.buttons) == 2
    assert r.buttons[0][0][1].startswith("lock:")
    r = cmd.lock_command(hub, "malika", True)
    assert "offline" in r.text
    r = cmd.lock_command(hub, "karim", False)
    assert r.text == "🔓 Karimov Sardor ochildi"
    assert "topilmadi" in cmd.lock_command(hub, "zzz", True).text


async def test_lesson_and_status_commands(hub):
    await setup(hub)
    assert "yo'q" in cmd.status_text(hub)
    assert "Dars boshlandi" in await cmd.start_lesson_command(hub)
    assert "allaqachon" in await cmd.start_lesson_command(hub)
    assert cmd.lock_all_command(hub, True).endswith("Hammasi bloklandi (5 ta)")
    text = cmd.status_text(hub)
    assert "faol" in text and "Bloklangan: 5" in text and "Aliyev Vali 🔒" in text
    assert "Dars tugadi" in await cmd.stop_lesson_command(hub)
    assert hub.locked == set()
    assert "boshlanmagan" in await cmd.stop_lesson_command(hub)
    assert "Avval /dars_boshla" in cmd.lock_all_command(hub, True)


async def test_bot_router_builds(hub):
    """aiogram router va notifier yaratiladi (tarmoqsiz)."""
    from server.bot import BotRunner, build_router

    router = build_router(hub, hub.settings)
    assert router.name == "teacher"
    runner = BotRunner(hub.settings)
    runner.attach(hub)
    await runner.bot.session.close()
