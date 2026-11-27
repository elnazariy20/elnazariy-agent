"""system_info: kompyuter holati (disk, xotira, jarayonlar, GPU) — faqat oʻqish."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

import psutil

from elnazariy.tools.registry import ToolResult, tool

GB = 1024**3
SECTIONS = ("disk", "xotira", "jarayonlar", "gpu", "hammasi")
CREATE_NO_WINDOW = 0x08000000
TIMEOUT = 10
NVSMI_DIRS = (r"C:\Windows\System32", r"C:\Program Files\NVIDIA Corporation\NVSMI")


UTF8_PS = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "


def _run(args: list[str]) -> str | None:
    """Oynasiz, vaqt chegarali subprocess; xato boʻlsa None."""
    try:
        p = subprocess.run(args, check=False, capture_output=True, text=True, timeout=TIMEOUT, encoding="utf-8",
                           errors="replace", creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    except (OSError, subprocess.SubprocessError):
        return None
    out = p.stdout.strip()
    return out if p.returncode == 0 and out else None


def _disk() -> str:
    lines = []
    for part in psutil.disk_partitions(all=False):
        try:
            u = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        name = part.mountpoint.rstrip(chr(92) + "/") or part.mountpoint
        lines.append(f"{name} {u.free / GB:.1f} / {u.total / GB:.0f} GB boʻsh ({u.percent:.0f}% band)")
    return "Disk:\n" + "\n".join(lines) if lines else "Disk: maʼlumot yoʻq"


def _memory() -> str:
    m = psutil.virtual_memory()
    return (f"Xotira (RAM): jami {m.total / GB:.1f} GB, band {m.used / GB:.1f} GB, "
            f"boʻsh {m.available / GB:.1f} GB")


def _window_titles() -> dict[int, str]:
    out = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                UTF8_PS + "Get-Process | Where-Object MainWindowTitle | ForEach-Object { \"$($_.Id)`t$($_.MainWindowTitle)\" }"])
    titles: dict[int, str] = {}
    for line in (out or "").splitlines():
        pid, _, title = line.partition("\t")
        if pid.strip().isdigit() and title.strip():
            titles[int(pid)] = title.strip()
    return titles


def _processes() -> str:
    procs = []
    for p in psutil.process_iter(["pid", "name", "memory_info"]):
        mi = p.info.get("memory_info")
        if mi:
            procs.append((mi.rss, p.info["pid"], p.info.get("name") or "?"))
    procs.sort(reverse=True)
    titles = _window_titles() if sys.platform == "win32" else {}
    lines = []
    for rss, pid, name in procs[:15]:
        extra = f" — «{titles[pid]}»" if pid in titles else ""
        lines.append(f"{name} (PID {pid}): {rss / 1024**2:.0f} MB{extra}")
    return "Jarayonlar (xotira boʻyicha top-15):\n" + "\n".join(lines)


def _find_nvidia_smi() -> str | None:
    found = shutil.which("nvidia-smi")
    if found:
        return found
    for d in NVSMI_DIRS:
        p = os.path.join(d, "nvidia-smi.exe")
        if os.path.isfile(p):
            return p
    return None


def _nvidia_smi() -> str | None:
    exe = _find_nvidia_smi()
    if not exe:
        return None
    return _run([exe, "--query-gpu=name,memory.used,memory.total,utilization.gpu", "--format=csv,noheader"])


def _wmi_gpu() -> str | None:
    out = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                UTF8_PS + "Get-CimInstance Win32_VideoController | ForEach-Object { \"$($_.Name)`t$($_.AdapterRAM)\" }"])
    lines = []
    for line in (out or "").splitlines():
        name, _, ram = line.partition("\t")
        if not name.strip():
            continue
        ram = ram.strip()
        size = f" ({int(ram) / GB:.1f} GB)" if ram.isdigit() and int(ram) > 0 else ""
        lines.append(name.strip() + size)
    return "\n".join(lines) or None


def _gpu() -> str:
    smi = _nvidia_smi()
    if smi:
        return "GPU (nom, band xotira, jami xotira, yuklama):\n" + smi
    wmi = _wmi_gpu()
    if wmi:
        return "GPU (nvidia-smi yoʻq, Windows maʼlumoti):\n" + wmi
    return "GPU: maʼlumot olib boʻlmadi"


def _safe(name: str, fn) -> str:
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 - bitta boʻlim xatosi qolganlarini toʻxtatmasin
        return f"{name}: olib boʻlmadi ({type(e).__name__})"


_PARTS = {"disk": _disk, "xotira": _memory, "jarayonlar": _processes, "gpu": _gpu}


@tool(
    "system_info",
    "Kompyuter holati (faqat oʻqish): disk boʻsh joyi, xotira (RAM), eng koʻp xotira yeyotgan jarayonlar va ochiq "
    "oynalar, videokarta (GPU). «Disk toʻlganmi», «qaysi dastur ochiq», «xotira yetadimi» savollari uchun.",
    risk="read",
    params={"bolim": "disk | xotira | jarayonlar | gpu | hammasi"},
)
def system_info(ctx, bolim: str = "hammasi") -> ToolResult:
    key = str(bolim or "hammasi").strip().lower()
    if key == "hammasi":
        return ToolResult(True, "\n\n".join(_safe(n, fn) for n, fn in _PARTS.items()))
    if key not in _PARTS:
        return ToolResult(False, f"Nomaʼlum boʻlim «{bolim}». Mavjudlari: {', '.join(SECTIONS)}")
    return ToolResult(True, _PARTS[key]())
