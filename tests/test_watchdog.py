"""7-bosqich: watchdog mantig'i (Keeper) va Windows mutex."""
import os
import sys
import uuid

import pytest

from agent import watchdog as W


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class FakeProc:
    def __init__(self, dead=False):
        self.dead = dead

    def poll(self):
        return 1 if self.dead else None


def make(running=None, should=True):
    clock = Clock()
    state = {"running": running if running is not None else False, "should": should, "spawns": 0}

    def spawn():
        state["spawns"] += 1
        return FakeProc()

    k = W.Keeper(W.ROLE_AGENT, spawn, lambda role: state["running"], lambda: state["should"], clock=clock)
    return k, clock, state


def test_no_spawn_when_running():
    k, clock, st = make(running=True)
    for _ in range(5):
        assert not k.step()
        clock.t += 1
    assert st["spawns"] == 0


def test_spawn_once_and_wait_for_startup():
    k, clock, st = make()
    assert k.step()
    for _ in range(10):  # ishga tushish kutilmoqda — qayta spawn yo'q
        clock.t += 1
        assert not k.step()
    st["running"] = True
    clock.t += 1
    assert not k.step()
    st["running"] = False  # o'ldirildi
    clock.t += 1
    assert k.step() and st["spawns"] == 2


def test_immediate_crash_shortens_wait():
    k, clock, st = make()
    k.step()
    k.proc.dead = True
    clock.t += 3
    assert k.step() and st["spawns"] == 2


def test_crash_loop_backoff():
    k, clock, st = make()
    for _ in range(W.CRASH_MAX):
        assert k.step()
        k.proc.dead = True
        clock.t += 3
    assert not k.step()  # 5 marta 60 s ichida → kutish
    clock.t += 10
    assert not k.step()
    clock.t += W.CRASH_BACKOFF_S
    assert k.step()


def test_should_run_false():
    k, clock, st = make(should=False)
    assert not k.step() and st["spawns"] == 0


def test_self_command_dev():
    cmd = W.self_command(["--guard"])
    assert cmd[0] == sys.executable and cmd[1:] == ["-m", "agent", "--guard"]


@pytest.mark.skipif(sys.platform != "win32", reason="faqat Windows")
def test_mutex_instance(monkeypatch):
    monkeypatch.setenv("SINF_INSTANCE", "pytest-" + uuid.uuid4().hex[:8])
    assert not W.is_running(W.ROLE_GUARD)
    lock = W.InstanceLock()
    assert lock.acquire(W.ROLE_GUARD)
    assert W.is_running(W.ROLE_GUARD)
    assert not W.is_running(W.ROLE_AGENT)
    assert os.environ["SINF_INSTANCE"].startswith("pytest-")


@pytest.mark.skipif(sys.platform != "win32", reason="faqat Windows")
def test_mutex_freed_after_owner_exits(monkeypatch):
    """Band mutexni olishga urinish handle'ni ochiq qoldirmasin: egasi chiqqach qayta olish mumkin bo'lsin."""
    monkeypatch.setenv("SINF_INSTANCE", "pytest-" + uuid.uuid4().hex[:8])
    owner, me = W.InstanceLock(), W.InstanceLock()
    assert owner.acquire(W.ROLE_AGENT)
    assert not me.acquire(W.ROLE_AGENT)
    owner.release()  # eski nusxa o'ldirildi
    assert not W.is_running(W.ROLE_AGENT)
    assert me.acquire(W.ROLE_AGENT)
    me.release()
