"""`elnazariy` buyrug'i: server (fonda) + ilova oynasi + terminal.

  elnazariy            — joriy papkada yangi suhbat: ilova oynasi + terminal
  elnazariy app        — faqat ilova oynasi (yoki --gui)
  elnazariy --no-gui   — faqat terminal
  elnazariy status     — server holati
  elnazariy stop       — serverni (va ilova oynasini) to'xtatish, xotirani bo'shatish
  elnazariy restart    — serverni qayta ishga tushirish
  elnazariy --version
"""

from __future__ import annotations

import argparse
import asyncio
import codecs
import contextlib
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

from elnazariy import __version__
from elnazariy.config import Settings, load_settings

CREATE_NEW_PROCESS_GROUP = 0x00000200
DETACHED_PROCESS = 0x00000008
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
CREATE_NO_WINDOW = 0x08000000


def parse(argv: list[str] | None):
    p = argparse.ArgumentParser(prog="elnazariy", description="Elnazariy — shaxsiy oflayn AI agent")
    p.add_argument("command", nargs="?", choices=["app", "stop", "restart", "status"],
                   help="app — faqat ilova; stop/restart/status — serverni boshqarish")
    p.add_argument("--gui", action="store_true", help="faqat ilova oynasi")
    p.add_argument("--no-gui", action="store_true", help="faqat terminal")
    p.add_argument("--version", action="store_true")
    args = p.parse_args(argv)
    if args.command in ("stop", "restart", "status"):
        args.mode = args.command
    else:
        args.mode = "app" if (args.command == "app" or args.gui) else "terminal" if args.no_gui else "full"
    return args


def compute_build() -> str:
    from elnazariy.server.app import compute_build as cb

    return cb()


def pythonw() -> Path:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return w if w.exists() else exe


def spawn_detached(args: list[str], log: Path | None = None, cwd: Path | None = None) -> None:
    """Terminal yopilganda ham yashaydigan fon jarayoni."""
    out = open(log, "ab") if log else subprocess.DEVNULL
    base = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    # Jurnal UTF-8 bo'lsin (aks holda cp1251/cp1252 da `buyrugʻini` kabi belgilar \u02bb bo'lib yoziladi)
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    kw = dict(stdin=subprocess.DEVNULL, stdout=out, stderr=out, close_fds=True,
              cwd=str(cwd) if cwd else None, env=env)
    try:
        subprocess.Popen(args, creationflags=base | CREATE_BREAKAWAY_FROM_JOB, **kw)
    except OSError:  # job breakaway ruxsat etilmagan muhit
        subprocess.Popen(args, creationflags=base, **kw)


def py_module(module: str) -> list[str]:
    """-P: joriy papka import yo'liga qo'shilmaydi. Aks holda D:\\Projects dan ishga tushganda
    D:\\Projects\\elnazariy (loyiha ildizi) haqiqiy paketni to'sib qo'yadi (haqiqiy bag)."""
    return [str(pythonw()), "-P", "-m", module]


def _health(settings: Settings) -> dict | None:
    try:
        r = httpx.get(f"http://127.0.0.1:{settings.port}/health", timeout=1.5)
        data = r.json()
        return data if r.status_code == 200 and data.get("ok") is True else None
    except (httpx.HTTPError, ValueError, AttributeError):
        return None


def _healthy(settings: Settings) -> bool:
    return _health(settings) is not None


def _port_pid(port: int) -> int | None:
    """Portni tinglayotgan jarayon PID (netstat)."""
    r = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                       creationflags=CREATE_NO_WINDOW)
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(f":{port}") and parts[3] == "LISTENING":
            return int(parts[4])
    return None


def _cmdline(pid: int) -> str:
    r = subprocess.run(
        ["powershell", "-NoProfile", "-Command", f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"],
        capture_output=True, text=True, creationflags=CREATE_NO_WINDOW,
    )
    return r.stdout.strip()


def _kill(pid: int) -> None:
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(int(pid))], capture_output=True, creationflags=CREATE_NO_WINDOW)


def _wait_down(settings: Settings, wait_seconds: float, poll: float) -> bool:
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if not _healthy(settings):
            return True
        time.sleep(poll)
    return not _healthy(settings)


def stop_server(settings: Settings, wait_seconds: float = 10.0, poll: float = 0.25) -> bool:
    """True — server to'xtadi (yoki ishlamayotgan edi).

    Avval /api/shutdown. Eski versiyada bu endpoint yo'q — shunda portdagi jarayon to'xtatiladi, lekin
    FAQAT uning buyruq qatorida `elnazariy.server` bo'lsa (boshqa dasturga hech qachon tegilmaydi)."""
    try:
        httpx.post(f"http://127.0.0.1:{settings.port}/api/shutdown", timeout=3)
    except httpx.HTTPError:
        pass
    if _wait_down(settings, wait_seconds, poll):
        return True
    pid = _port_pid(settings.port)
    if pid and "elnazariy.server" in _cmdline(pid):
        _kill(pid)
        return _wait_down(settings, wait_seconds, poll)
    return False


def ensure_server(settings: Settings, wait_seconds: float = 20.0, poll: float = 0.25) -> bool:
    h = _health(settings)
    if h is not None:
        if h.get("build") == compute_build():
            return True
        # yangilanishdan oldin yoqilgan server eski kod bilan ishlayapti — almashtiramiz
        stop_server(settings, poll=poll)
    settings.home.mkdir(parents=True, exist_ok=True)
    # Poyga: ikki `elnazariy` ketma-ket ochilsa ikkalasi ham /health bo'sh deb ko'rib server yoqardi
    # (ikkinchisi 10048 bind xatosi bilan yiqilardi). Spawn qulf bilan, qulf ichida qayta tekshiruv bilan.
    deadline = time.monotonic() + wait_seconds
    with _spawn_lock(settings.home / "server.spawn.lock") as owner:
        if owner and not _healthy(settings) and not _port_busy(settings.port):
            spawn_detached(py_module("elnazariy.server"), log=settings.home / "server.log", cwd=settings.home)
        while time.monotonic() < deadline:
            time.sleep(poll)
            if _healthy(settings):
                return True
    return False


def _port_busy(port: int) -> bool:
    """Port band (server hali /health javob bermasa ham — masalan endi yonayotgan bo'lsa)."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


@contextlib.contextmanager
def _spawn_lock(path: Path, stale: float = 60.0):
    """Yagona spawn qulfi (O_EXCL). owner=False — boshqa launcher hozir server yoqmoqda."""
    owner = False
    for _ in range(2):
        try:
            os.close(os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            owner = True
            break
        except FileExistsError:
            try:
                if time.time() - path.stat().st_mtime < stale:
                    break
                path.unlink()  # eskirgan qulf (launcher yiqilgan)
            except OSError:
                break
        except OSError:
            break
    try:
        yield owner
    finally:
        if owner:
            try:
                path.unlink()
            except OSError:
                pass


def _new_session(base: str, workspace: Path, source: str) -> str:
    r = httpx.post(f"{base}/api/sessions", json={"workspace": str(workspace), "source": source}, timeout=10)
    r.raise_for_status()
    return r.json()["id"]


def _open_app(settings: Settings, base: str, session_id: str | None) -> None:
    args = py_module("elnazariy.desktop") + ["--base", base]
    if session_id:
        args += ["--session", session_id]
    spawn_detached(args, log=settings.home / "desktop.log", cwd=settings.home)


def _uz_fallback(err: UnicodeEncodeError) -> tuple[str, int]:
    """Kodlashda yo'q belgilar: oʻ/gʻ belgisi va tutuq → ', qolganlari → ?."""
    bad = err.object[err.start:err.end]
    return "".join("'" if ch in "ʻʼ‘’" else "?" for ch in bad), err.end


codecs.register_error("uz_fallback", _uz_fallback)


def safe_console() -> None:
    """Pipe yoki eski konsolda stdout cp1251 bo'ladi — unda "ʻ" yo'q va print yiqilardi
    (`elnazariy stop` → UnicodeEncodeError). Endi yiqilmaydi, belgi ' bilan almashadi."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="uz_fallback")
            except (ValueError, OSError):
                pass  # yopilgan yoki o'zgartirib bo'lmaydigan oqim — o'zgarishsiz qoladi


def main(argv: list[str] | None = None) -> int:
    safe_console()
    args = parse(argv)
    if args.version:
        print(f"Elnazariy {__version__}")
        return 0
    try:
        settings = load_settings()
    except ValueError as e:
        print(f"Sozlama xatosi: {e}", file=sys.stderr)
        return 1
    base = f"http://127.0.0.1:{settings.port}"

    if args.mode == "status":
        h = _health(settings)
        if h is None:
            print("Elnazariy serveri ishlamayapti. Ishga tushirish: elnazariy")
        else:
            state = "joriy" if h.get("build") == compute_build() else "ESKI (elnazariy restart)"
            print(f"Elnazariy ishlayapti: {base} · model {h.get('model')} · kod {state}")
        return 0
    if args.mode in ("stop", "restart"):
        ok = stop_server(settings)
        print("Elnazariy toʻxtatildi." if ok else "Toʻxtatib boʻlmadi — server javob bermayapti.")
        if args.mode == "stop":
            return 0 if ok else 1
        print("Qayta ishga tushirilmoqda…")

    if args.mode != "stop" and not ensure_server(settings):
        print(
            f"Elnazariy serverini ishga tushirib boʻlmadi ({base}). "
            f"Jurnal: {settings.home / 'server.log'}. Port band boʻlsa ELNAZARIY_PORT ni oʻzgartiring.",
            file=sys.stderr,
        )
        return 1

    if args.mode == "restart":
        h = _health(settings) or {}
        if h.get("build") != compute_build():
            print("Server hali ham eski kod bilan ishlayapti — uni Task Manager'dan (pythonw) yoping va qayta urining.")
            return 1
        print("Tayyor: server yangi kod bilan ishlayapti.")
        return 0
    if args.mode == "app":
        _open_app(settings, base, None)
        return 0

    session_id = _new_session(base, Path.cwd(), "terminal")
    if args.mode == "full":
        _open_app(settings, base, session_id)

    from elnazariy.client.terminal import run_terminal

    try:
        asyncio.run(run_terminal(base, session_id, settings.home))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
