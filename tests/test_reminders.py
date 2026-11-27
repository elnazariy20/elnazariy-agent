import asyncio
import subprocess
import sys
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from elnazariy.server import scheduler as sched
from elnazariy.server.scheduler import Scheduler, build_toast_xml, send_toast
from elnazariy.store import SessionStore
from elnazariy.tools import reminders


@pytest.fixture
def store(tmp_path):
    return SessionStore(tmp_path / "r.db")


def collector():
    got = []

    async def notify(ev):
        got.append(ev)

    return got, notify


def test_store_reminder_crud(store):
    rid = store.add_reminder("s1", 100.0, "sut olish")
    assert [r["id"] for r in store.list_reminders()] == [rid]
    assert store.due_reminders(99.0) == []
    assert [r["text"] for r in store.due_reminders(100.0)] == ["sut olish"]
    store.mark_fired(rid, 101.0)
    assert store.due_reminders(200.0) == [] and store.list_reminders() == []
    rid2 = store.add_reminder("s1", 500.0, "x")
    assert store.cancel_reminder(rid2) is True
    assert store.cancel_reminder(rid2) is False
    assert store.cancel_reminder("yoq") is False


def test_scheduler_fires_once(store):
    got, notify = collector()
    store.add_reminder("s1", time.time() - 1, "bir marta")
    s = Scheduler(store, notify)

    async def go():
        await s.tick()
        await s.tick()

    asyncio.run(go())
    assert len(got) == 1 and got[0]["type"] == "reminder" and got[0]["text"] == "bir marta"


def test_future_reminder_not_fired(store):
    got, notify = collector()
    store.add_reminder("s1", time.time() + 3600, "keyin")
    asyncio.run(Scheduler(store, notify).tick())
    assert got == []


def test_missed_reminder_fires_on_start_marked_late(store):
    got, notify = collector()
    store.add_reminder("s1", time.time() - 7200, "oʻtib ketgan")
    asyncio.run(Scheduler(store, notify).tick())
    assert got[0]["late"] is True


def test_on_time_reminder_not_late(store):
    got, notify = collector()
    s = Scheduler(store, notify)
    asyncio.run(s.tick())  # birinchi (boʻsh) tik
    store.add_reminder("s1", time.time() - 1, "oʻz vaqtida")
    asyncio.run(s.tick())
    assert got[0]["late"] is False


def test_cancelled_not_fired(store):
    got, notify = collector()
    rid = store.add_reminder("s1", time.time() - 1, "bekor")
    store.cancel_reminder(rid)
    asyncio.run(Scheduler(store, notify).tick())
    assert got == []


def test_notify_failure_is_retried_then_dropped_after_max_attempts(store):
    from elnazariy.server.scheduler import MAX_ATTEMPTS

    async def boom(ev):
        raise RuntimeError("x")

    store.add_reminder("s1", time.time() - 1, "a")
    s = Scheduler(store, boom)

    async def go(n):
        for _ in range(n):
            await s.tick()

    asyncio.run(go(MAX_ATTEMPTS - 1))
    assert len(store.due_reminders(time.time())) == 1  # hali qayta uriniladi
    asyncio.run(go(1))
    assert store.due_reminders(time.time()) == []


def test_undelivered_reminder_stays_pending_until_delivered(store):
    results = [False, False, True]
    calls = []

    async def notify(ev):
        calls.append(ev["text"])
        return results.pop(0)

    store.add_reminder("s1", time.time() - 1, "dori ich")
    s = Scheduler(store, notify)

    async def go():
        for _ in range(5):
            await s.tick()

    asyncio.run(go())
    assert calls == ["dori ich"] * 3 and store.due_reminders(time.time()) == []


def test_run_loop_cancellable(store):
    got, notify = collector()
    store.add_reminder("s1", time.time() - 1, "a")

    async def go():
        t = asyncio.create_task(Scheduler(store, notify, interval=0.01).run())
        await asyncio.sleep(0.1)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t

    asyncio.run(go())
    assert len(got) == 1


def ctx_for(settings):
    return SimpleNamespace(settings=settings, session_id="s1")


def test_remind_tool_reports_exact_date(settings, monkeypatch):
    monkeypatch.setattr(reminders, "_now", lambda: datetime(2026, 11, 25, 14, 0))
    r = reminders.remind(ctx_for(settings), "ertaga soat 9 da", "dori ichish")
    assert r.ok and r.output == "Eslatma: 2026-11-26 (payshanba) 09:00 — dori ichish"
    store = SessionStore(settings.home / "elnazariy.db")
    assert [x["text"] for x in store.list_reminders()] == ["dori ichish"]


def test_remind_tool_unparseable_and_empty(settings):
    r = reminders.remind(ctx_for(settings), "qachondir", "x")
    assert not r.ok and "tushunmadim" in r.output
    assert not reminders.remind(ctx_for(settings), "ertaga", "  ").ok


def test_list_and_cancel_tools(settings):
    c = ctx_for(settings)
    assert "yoʻq" in reminders.reminders_list(c).output
    reminders.remind(c, "2099-01-01 soat 10", "uzoq")
    store = SessionStore(settings.home / "elnazariy.db")
    rid = store.list_reminders()[0]["id"]
    assert rid in reminders.reminders_list(c).output
    assert reminders.reminder_cancel(c, rid).ok
    assert not reminders.reminder_cancel(c, rid).ok


def test_toast_xml_escapes_and_strips_controls():
    xml = build_toast_xml("A<b>", 'x & "y" </text><script>\x07')
    assert "<script>" not in xml and "&lt;script&gt;" in xml and "\x07" not in xml
    import xml.dom.minidom as md

    md.parseString(xml)  # yaroqli XML


def test_send_toast_safe_invocation(monkeypatch):
    calls = {}

    def fake_run(args, **kw):
        calls["args"], calls["kw"] = args, kw
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(sched.subprocess, "run", fake_run)
    monkeypatch.setattr(sched.sys, "platform", "win32")
    monkeypatch.setattr(sched, "register_aumid", lambda: True)
    evil = "'; Remove-Item C:\\ -Recurse; '"
    assert send_toast("Elnazariy", evil) is True
    assert isinstance(calls["args"], list) and "-EncodedCommand" in calls["args"]
    assert not any("Remove-Item" in a for a in calls["args"])  # matn buyruqqa tushmaydi
    assert "Remove-Item" in calls["kw"]["env"]["ELNAZARIY_TOAST_XML"]
    assert calls["kw"]["timeout"] and calls["kw"]["creationflags"] == 0x08000000
    assert calls["kw"].get("shell") is not True
    assert calls["kw"]["env"]["ELNAZARIY_TOAST_APPID"] == "Elnazariy"


def test_send_toast_falls_back_to_powershell_aumid(monkeypatch):
    calls = {}
    monkeypatch.setattr(sched.subprocess, "run",
                        lambda a, **kw: calls.update(kw=kw) or subprocess.CompletedProcess(a, 0))
    monkeypatch.setattr(sched.sys, "platform", "win32")
    monkeypatch.setattr(sched, "register_aumid", lambda: False)
    assert send_toast("t", "b")
    assert calls["kw"]["env"]["ELNAZARIY_TOAST_APPID"] == sched.FALLBACK_APP_ID


def test_register_aumid_writes_hkcu_values(monkeypatch):
    import contextlib
    import types

    log = []
    fake = types.SimpleNamespace(
        HKEY_CURRENT_USER="HKCU", KEY_SET_VALUE=2, REG_SZ=1, REG_DWORD=4,
        CreateKeyEx=lambda root, path, res, access: log.append(("key", root, path)) or contextlib.nullcontext("K"),
        SetValueEx=lambda key, name, res, typ, val: log.append((name, typ, val)))
    monkeypatch.setitem(sys.modules, "winreg", fake)
    assert sched.register_aumid() is True
    assert log == [("key", "HKCU", r"Software\Classes\AppUserModelId\Elnazariy"),
                   ("DisplayName", 1, "Elnazariy"), ("ShowInActionCenter", 4, 1)]

    def boom(*a):
        raise PermissionError("x")

    fake.CreateKeyEx = boom
    assert sched.register_aumid() is False
