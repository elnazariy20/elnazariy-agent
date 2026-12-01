import httpx
import pytest
import respx

from elnazariy import launcher


@pytest.fixture(autouse=True)
def _no_real_port(monkeypatch):
    monkeypatch.setattr(launcher, "_port_busy", lambda port: False)


@respx.mock
def test_second_launcher_does_not_spawn_while_lock_held(settings, monkeypatch):
    """Ildiz sabab: ikki launcher ketma-ket /health bo'sh ko'rib ikkalasi ham server yoqardi (10048)."""
    settings.home.mkdir(parents=True, exist_ok=True)
    health = respx.get(f"http://127.0.0.1:{settings.port}/health")
    health.side_effect = [httpx.ConnectError("x"), httpx.ConnectError("x"), httpx.Response(200, json={"ok": True})]
    spawned = []
    monkeypatch.setattr(launcher, "spawn_detached", lambda args, log=None, cwd=None: spawned.append(args))
    # birinchi launcher qulfni ushlab turibdi
    with launcher._spawn_lock(settings.home / "server.spawn.lock") as owner:
        assert owner
        assert launcher.ensure_server(settings, wait_seconds=5, poll=0.01) is True
    assert spawned == []


@respx.mock
def test_no_spawn_when_port_busy(settings, monkeypatch):
    monkeypatch.setattr(launcher, "_port_busy", lambda port: True)
    health = respx.get(f"http://127.0.0.1:{settings.port}/health")
    health.side_effect = [httpx.ConnectError("x"), httpx.ConnectError("x"), httpx.Response(200, json={"ok": True})]
    spawned = []
    monkeypatch.setattr(launcher, "spawn_detached", lambda args, log=None, cwd=None: spawned.append(args))
    assert launcher.ensure_server(settings, wait_seconds=5, poll=0.01) is True
    assert spawned == []


@respx.mock
def test_lock_released_after_spawn(settings, monkeypatch):
    health = respx.get(f"http://127.0.0.1:{settings.port}/health")
    health.side_effect = [httpx.ConnectError("x"), httpx.ConnectError("x"), httpx.Response(200, json={"ok": True})]
    monkeypatch.setattr(launcher, "spawn_detached", lambda args, log=None, cwd=None: None)
    assert launcher.ensure_server(settings, wait_seconds=5, poll=0.01) is True
    assert not (settings.home / "server.spawn.lock").exists()


def test_stale_lock_is_taken_over(tmp_path):
    lock = tmp_path / "l.lock"
    lock.write_text("")
    import os
    os.utime(lock, (1, 1))
    with launcher._spawn_lock(lock) as owner:
        assert owner


def test_spawn_sets_utf8_env(monkeypatch, settings):
    seen = {}

    class P:
        def __init__(self, args, **kw):
            seen.update(kw)

    monkeypatch.setattr(launcher.subprocess, "Popen", P)
    launcher.spawn_detached(["x"], cwd=settings.home)
    assert seen["env"]["PYTHONUTF8"] == "1" and seen["env"]["PYTHONIOENCODING"] == "utf-8"
