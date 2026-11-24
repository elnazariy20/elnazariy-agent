import httpx
import pytest
import respx

from elnazariy import __version__, launcher


def test_version(capsys):
    assert launcher.main(["--version"]) == 0
    assert __version__ in capsys.readouterr().out


@pytest.mark.parametrize("argv, mode", [
    ([], "full"),
    (["app"], "app"),
    (["--gui"], "app"),
    (["--no-gui"], "terminal"),
])
def test_parse_mode(argv, mode):
    assert launcher.parse(argv).mode == mode


@respx.mock
def test_ensure_server_already_running(settings, monkeypatch):
    respx.get(f"http://127.0.0.1:{settings.port}/health").respond(json={"ok": True})
    spawned = []
    monkeypatch.setattr(launcher, "spawn_detached", lambda args, log=None: spawned.append(args))
    assert launcher.ensure_server(settings) is True
    assert spawned == []


@respx.mock
def test_ensure_server_starts_it(settings, monkeypatch):
    route = respx.get(f"http://127.0.0.1:{settings.port}/health")
    route.side_effect = [httpx.ConnectError("x"), httpx.ConnectError("x"), httpx.Response(200, json={"ok": True})]
    spawned = []
    monkeypatch.setattr(launcher, "spawn_detached", lambda args, log=None: spawned.append(args))
    assert launcher.ensure_server(settings, wait_seconds=5, poll=0.01) is True
    assert len(spawned) == 1 and spawned[0][-2:] == ["-m", "elnazariy.server"]


@respx.mock
def test_ensure_server_fails_cleanly(settings, monkeypatch):
    respx.get(f"http://127.0.0.1:{settings.port}/health").mock(side_effect=httpx.ConnectError("x"))
    monkeypatch.setattr(launcher, "spawn_detached", lambda args, log=None: None)
    assert launcher.ensure_server(settings, wait_seconds=0.1, poll=0.01) is False


@respx.mock
def test_foreign_service_on_port_is_not_accepted(settings, monkeypatch):
    # portda boshqa dastur (Elnazariy emas) javob bersa — ishonmaymiz
    respx.get(f"http://127.0.0.1:{settings.port}/health").respond(200, text="<html>boshqa</html>")
    monkeypatch.setattr(launcher, "spawn_detached", lambda args, log=None: None)
    assert launcher.ensure_server(settings, wait_seconds=0.1, poll=0.01) is False


def test_main_reports_server_failure(monkeypatch, capsys):
    monkeypatch.setattr(launcher, "ensure_server", lambda s, **kw: False)
    assert launcher.main(["--no-gui"]) == 1
    assert "server" in capsys.readouterr().err.lower()


def test_pythonw_path_next_to_python():
    p = launcher.pythonw()
    assert p.name.lower() in ("pythonw.exe", "python.exe") and p.exists()
