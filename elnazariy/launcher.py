"""`elnazariy` buyrug'i: server (fonda) + ilova oynasi + terminal.

  elnazariy            — joriy papkada yangi suhbat: ilova oynasi + terminal
  elnazariy app        — faqat ilova oynasi (yoki --gui)
  elnazariy --no-gui   — faqat terminal
  elnazariy --version
"""

from __future__ import annotations

import argparse
import asyncio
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
    p.add_argument("command", nargs="?", choices=["app"], help="app — faqat ilova oynasi")
    p.add_argument("--gui", action="store_true", help="faqat ilova oynasi")
    p.add_argument("--no-gui", action="store_true", help="faqat terminal")
    p.add_argument("--version", action="store_true")
    args = p.parse_args(argv)
    args.mode = "app" if (args.command == "app" or args.gui) else "terminal" if args.no_gui else "full"
    return args


def pythonw() -> Path:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return w if w.exists() else exe


def spawn_detached(args: list[str], log: Path | None = None) -> None:
    """Terminal yopilganda ham yashaydigan fon jarayoni."""
    out = open(log, "ab") if log else subprocess.DEVNULL
    base = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    try:
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=out, stderr=out, close_fds=True,
                         creationflags=base | CREATE_BREAKAWAY_FROM_JOB)
    except OSError:  # job breakaway ruxsat etilmagan muhit
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=out, stderr=out, close_fds=True, creationflags=base)


def _healthy(settings: Settings) -> bool:
    try:
        r = httpx.get(f"http://127.0.0.1:{settings.port}/health", timeout=1.5)
        return r.status_code == 200 and r.json().get("ok") is True
    except (httpx.HTTPError, ValueError):
        return False


def ensure_server(settings: Settings, wait_seconds: float = 20.0, poll: float = 0.25) -> bool:
    if _healthy(settings):
        return True
    settings.home.mkdir(parents=True, exist_ok=True)
    spawn_detached([str(pythonw()), "-m", "elnazariy.server"], log=settings.home / "server.log")
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        time.sleep(poll)
        if _healthy(settings):
            return True
    return False


def _new_session(base: str, workspace: Path, source: str) -> str:
    r = httpx.post(f"{base}/api/sessions", json={"workspace": str(workspace), "source": source}, timeout=10)
    r.raise_for_status()
    return r.json()["id"]


def _open_app(settings: Settings, base: str, session_id: str | None) -> None:
    args = [str(pythonw()), "-m", "elnazariy.desktop", "--base", base]
    if session_id:
        args += ["--session", session_id]
    spawn_detached(args, log=settings.home / "desktop.log")


def main(argv: list[str] | None = None) -> int:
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

    if not ensure_server(settings):
        print(
            f"Elnazariy serverini ishga tushirib boʻlmadi ({base}). "
            f"Jurnal: {settings.home / 'server.log'}. Port band boʻlsa ELNAZARIY_PORT ni oʻzgartiring.",
            file=sys.stderr,
        )
        return 1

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
