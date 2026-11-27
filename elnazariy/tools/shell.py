"""PowerShell buyruqlarini workspace ichida bajarish (timeout va jarayon daraxtini o'ldirish bilan)."""

from __future__ import annotations

import asyncio
import os
import subprocess

from elnazariy.tools.registry import ToolResult, tool

MAX_TIMEOUT = 600
_PREFIX = (
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $OutputEncoding=[Text.Encoding]::UTF8; "
    "$ProgressPreference='SilentlyContinue'; "
)


def child_env() -> dict:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["MPLBACKEND"] = "Agg"  # grafiklar oynasiz, faylga
    return env


def kill_tree(pid: int) -> None:
    subprocess.run(
        ["taskkill", "/T", "/F", "/PID", str(pid)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


async def run_process(args: list[str], cwd, timeout: float) -> tuple[int | None, str, str]:
    """(kod yoki timeout bo'lsa None, stdout, stderr)."""
    proc = await asyncio.create_subprocess_exec(
        *args,
        cwd=str(cwd),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=child_env(),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        kill_tree(proc.pid)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout=5)
        except asyncio.TimeoutError:
            out, err = b"", b""
        return None, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
    except asyncio.CancelledError:
        kill_tree(proc.pid)
        raise
    return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def format_output(code: int | None, out: str, err: str, timeout: float) -> ToolResult:
    head = f"[vaqt tugadi: {timeout:g} s, jarayon toʻxtatildi]" if code is None else f"[kod {code}]"
    body = out.rstrip()
    if err.strip():
        body += ("\n" if body else "") + "[stderr]\n" + err.rstrip()
    return ToolResult(code == 0, f"{head}\n{body}" if body else head)


@tool(
    "run_command",
    "PowerShell buyrugʻini joriy papkada bajaradi (git, python, pip, dasturlar). "
    "Interaktiv buyruqlar ishlamaydi. Faylni oʻqish/qidirish uchun read_file/grep afzal.",
    risk="exec",
    params={"command": "PowerShell buyrugʻi", "timeout": "soniyalarda (standart 120, maks 600)"},
)
async def run_command(ctx, command: str, timeout: int | None = None) -> ToolResult:
    t = min(max(1, timeout or ctx.settings.shell_timeout), MAX_TIMEOUT)
    args = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PREFIX + command]
    code, out, err = await run_process(args, ctx.workspace, t)
    return format_output(code, out, err, t)
