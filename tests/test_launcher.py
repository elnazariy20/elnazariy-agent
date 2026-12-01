import httpx
import pytest
import respx

from elnazariy import __version__, launcher


@pytest.fixture(autouse=True)
def _no_real_port(monkeypatch):
    # jonli server 8765 da ishlayotgan bo'lishi mumkin — testlar unga bog'liq bo'lmasin
    monkeypatch.setattr(launcher, "_port_busy", lambda port: False)


def test_version(capsys):
    assert launcher.main(["--version"]) == 0
    assert __version__ in capsys.readouterr().out


@pytest.mark.parametrize("argv, mode", [
    ([], "full"),
    (["app"], "app"),
    (["--gui"], "app"),
    (["--no-gui"], "terminal"),
    (["stop"], "stop"),
    (["restart"], "restart"),
    (["status"], "status"),
])
def test_parse_mode(argv, mode):
    assert launcher.parse(argv).mode == mode


@respx.mock
def test_ensure_server_already_running(settings, monkeypatch):
    monkeypatch.setattr(launcher, "compute_build", lambda: "joriy")
    respx.get(f"http://127.0.0.1:{settings.port}/health").respond(json={"ok": True, "build": "joriy"})
    spawned = []
    monkeypatch.setattr(launcher, "spawn_detached", lambda args, log=None, cwd=None: spawned.append(args))
    assert launcher.ensure_server(settings) is True
    assert spawned == []


@respx.mock
def test_ensure_server_starts_it(settings, monkeypatch):
    route = respx.get(f"http://127.0.0.1:{settings.port}/health")
    route.side_effect = [httpx.ConnectError("x"), httpx.ConnectError("x"), httpx.Response(200, json={"ok": True})]
    spawned = []
    monkeypatch.setattr(launcher, "spawn_detached", lambda args, log=None, cwd=None: spawned.append(args))
    assert launcher.ensure_server(settings, wait_seconds=5, poll=0.01) is True
    assert len(spawned) == 1 and spawned[0][-2:] == ["-m", "elnazariy.server"]
    # haqiqiy bag: D:\Projects dan ishga tushganda loyiha papkasi paketni to'sib qo'yardi
    assert "-P" in spawned[0]


def test_spawn_runs_in_home_not_cwd(monkeypatch, settings):
    seen = {}

    class P:
        def __init__(self, args, **kw):
            seen.update(kw, args=args)

    monkeypatch.setattr(launcher.subprocess, "Popen", P)
    launcher.spawn_detached(["x"], cwd=settings.home)
    assert seen["cwd"] == str(settings.home)


@respx.mock
def test_stale_server_with_old_code_is_restarted(settings, monkeypatch):
    # eski kod bilan ishlayotgan server (yangilanishdan oldin yoqilgan) avtomatik almashtiriladi
    monkeypatch.setattr(launcher, "compute_build", lambda: "yangi")
    health = respx.get(f"http://127.0.0.1:{settings.port}/health")
    health.side_effect = [
        httpx.Response(200, json={"ok": True, "build": "eski"}),
        httpx.ConnectError("to'xtadi"),
        httpx.ConnectError("qulf ichidagi qayta tekshiruv"),
        httpx.Response(200, json={"ok": True, "build": "yangi"}),
    ]
    shut = respx.post(f"http://127.0.0.1:{settings.port}/api/shutdown").respond(json={"ok": True})
    spawned = []
    monkeypatch.setattr(launcher, "spawn_detached", lambda args, log=None, cwd=None: spawned.append(args))
    assert launcher.ensure_server(settings, wait_seconds=5, poll=0.01) is True
    assert shut.called and len(spawned) == 1


@respx.mock
def test_old_server_without_shutdown_api_is_killed_by_pid(settings, monkeypatch):
    # haqiqiy holat: yangilanishdan oldingi serverda /api/shutdown yo'q edi
    respx.post(f"http://127.0.0.1:{settings.port}/api/shutdown").respond(404)
    alive = {"v": True}
    monkeypatch.setattr(launcher, "_healthy", lambda s: alive["v"])
    monkeypatch.setattr(launcher, "_port_pid", lambda port: 4242)
    monkeypatch.setattr(launcher, "_cmdline", lambda pid: r"D:\x\pythonw.exe -m elnazariy.server")
    killed = []
    monkeypatch.setattr(launcher, "_kill", lambda pid: killed.append(pid) or alive.update(v=False))
    assert launcher.stop_server(settings, wait_seconds=0.05, poll=0.01) is True
    assert killed == [4242]


@respx.mock
def test_foreign_process_on_port_is_never_killed(settings, monkeypatch):
    respx.post(f"http://127.0.0.1:{settings.port}/api/shutdown").respond(404)
    monkeypatch.setattr(launcher, "_healthy", lambda s: True)
    monkeypatch.setattr(launcher, "_port_pid", lambda port: 777)
    monkeypatch.setattr(launcher, "_cmdline", lambda pid: "C:\\boshqa\\dastur.exe --port 8765")
    killed = []
    monkeypatch.setattr(launcher, "_kill", lambda pid: killed.append(pid))
    assert launcher.stop_server(settings, wait_seconds=0.05, poll=0.01) is False
    assert killed == []


def test_port_pid_parses_netstat(monkeypatch):
    out = ("  TCP    0.0.0.0:135      0.0.0.0:0   LISTENING   1000\n"
           "  TCP    127.0.0.1:8765   0.0.0.0:0   LISTENING   5555\n"
           "  TCP    127.0.0.1:8765   127.0.0.1:50000   ESTABLISHED   5555\n")
    monkeypatch.setattr(launcher.subprocess, "run",
                        lambda *a, **k: type("R", (), {"stdout": out, "returncode": 0})())
    assert launcher._port_pid(8765) == 5555
    assert launcher._port_pid(9999) is None


@respx.mock
def test_restart_reports_if_still_stale(settings, monkeypatch, capsys):
    monkeypatch.setattr(launcher, "load_settings", lambda: settings)
    monkeypatch.setattr(launcher, "stop_server", lambda s, **k: False)
    monkeypatch.setattr(launcher, "ensure_server", lambda s, **k: True)
    monkeypatch.setattr(launcher, "compute_build", lambda: "yangi")
    respx.get(f"http://127.0.0.1:{settings.port}/health").respond(json={"ok": True, "build": "eski"})
    assert launcher.main(["restart"]) == 1
    assert "eski" in capsys.readouterr().out.lower()


@respx.mock
def test_stop_command(settings, monkeypatch, capsys):
    monkeypatch.setattr(launcher, "load_settings", lambda: settings)
    shut = respx.post(f"http://127.0.0.1:{settings.port}/api/shutdown").respond(json={"ok": True})
    health = respx.get(f"http://127.0.0.1:{settings.port}/health")
    health.side_effect = [httpx.ConnectError("to'xtadi")]  # shutdown'dan keyin javob bermaydi
    assert launcher.main(["stop"]) == 0
    assert shut.called and "toʻxtatildi" in capsys.readouterr().out


@respx.mock
def test_status_when_not_running(settings, monkeypatch, capsys):
    monkeypatch.setattr(launcher, "load_settings", lambda: settings)
    respx.get(f"http://127.0.0.1:{settings.port}/health").mock(side_effect=httpx.ConnectError("x"))
    assert launcher.main(["status"]) == 0
    assert "ishlamayapti" in capsys.readouterr().out


@respx.mock
def test_ensure_server_fails_cleanly(settings, monkeypatch):
    respx.get(f"http://127.0.0.1:{settings.port}/health").mock(side_effect=httpx.ConnectError("x"))
    monkeypatch.setattr(launcher, "spawn_detached", lambda args, log=None, cwd=None: None)
    assert launcher.ensure_server(settings, wait_seconds=0.1, poll=0.01) is False


@respx.mock
def test_foreign_service_on_port_is_not_accepted(settings, monkeypatch):
    # portda boshqa dastur (Elnazariy emas) javob bersa — ishonmaymiz
    respx.get(f"http://127.0.0.1:{settings.port}/health").respond(200, text="<html>boshqa</html>")
    monkeypatch.setattr(launcher, "spawn_detached", lambda args, log=None, cwd=None: None)
    assert launcher.ensure_server(settings, wait_seconds=0.1, poll=0.01) is False


def test_main_reports_server_failure(monkeypatch, capsys):
    monkeypatch.setattr(launcher, "ensure_server", lambda s, **kw: False)
    assert launcher.main(["--no-gui"]) == 1
    assert "server" in capsys.readouterr().err.lower()


def test_pythonw_path_next_to_python():
    p = launcher.pythonw()
    assert p.name.lower() in ("pythonw.exe", "python.exe") and p.exists()


def test_stop_does_not_crash_when_output_cannot_encode_uzbek(settings, monkeypatch):
    # pipe/eski konsolda stdout cp1251 bo'ladi — "ʻ" (U+02BB) yo'q, print UnicodeEncodeError bilan yiqilardi
    import io
    import sys

    monkeypatch.setattr(launcher, "load_settings", lambda: settings)
    monkeypatch.setattr(launcher, "stop_server", lambda s: True)
    buf = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(buf, encoding="cp1251", errors="strict"))
    assert launcher.main(["stop"]) == 0
    sys.stdout.flush()
    assert "Elnazariy to'xtatildi." in buf.getvalue().decode("cp1251")
