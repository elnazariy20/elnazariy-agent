"""Savatga oʻchirish: delete_path (qaytarib boʻladigan oʻchirish; ish papkasi ildizi va himoyalangan papkalar tegilmaydi)."""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes
from pathlib import Path

from elnazariy.safety.guard import protected_roots
from elnazariy.tools.paths import _inside, rel, resolve_path
from elnazariy.tools.registry import ToolResult, tool

FO_DELETE = 3
FOF_SILENT = 0x4
FOF_NOCONFIRMATION = 0x10
FOF_ALLOWUNDO = 0x40
FOF_NOERRORUI = 0x400


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def send_to_recycle_bin(paths: list[Path]) -> None:
    """Yoʻllarni Windows Savatiga joylaydi (SHFileOperationW). Muvaffaqiyatsiz boʻlsa OSError."""
    if sys.platform != "win32":
        raise OSError("Savat faqat Windows'da ishlaydi")
    op = _SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = FO_DELETE
    op.pFrom = "\0".join(str(p) for p in paths) + "\0\0"
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    op.fAnyOperationsAborted = False
    op.hNameMappings = None
    op.lpszProgressTitle = None
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc != 0 or op.fAnyOperationsAborted:
        raise OSError(f"Savatga joylab boʻlmadi (kod {rc})")


def _refusal(full: Path, workspace: Path) -> str | None:
    ws = Path(workspace).resolve()
    if os.path.normcase(str(full)) == os.path.normcase(str(ws)):
        return "ish papkasining oʻzi"
    for root in protected_roots(workspace):
        r = Path(root).resolve()
        if os.path.normcase(str(full)) == os.path.normcase(str(r)):
            return f"himoyalangan papka ({r})"
        if _inside(r, full):
            return f"himoyalangan papkani oʻz ichiga oladi ({r})"
    return None


@tool(
    "delete_path",
    "Fayl yoki papkani Savatga joylaydi (qaytarib olish mumkin). Ish papkasining oʻzi va himoyalangan papkalar "
    "oʻchirilmaydi. Foydalanuvchi aniq nimani oʻchirishni aytmagan boʻlsa — chaqirma, soʻra.",
    risk="write",
    params={"paths": "oʻchiriladigan fayl/papka yoʻllari roʻyxati"},
)
def delete_path(ctx, paths: list[str]) -> ToolResult:
    if isinstance(paths, str):
        paths = [paths]
    if not paths:
        return ToolResult(False, "Yoʻllar koʻrsatilmagan")
    todo: list[Path] = []
    missing: list[str] = []
    for raw in paths:
        try:
            full = resolve_path(raw, ctx.workspace, write=True)
        except PermissionError as e:
            return ToolResult(False, f"{e}. Hech narsa oʻchirilmadi.")
        why = _refusal(full, ctx.workspace)
        if why:
            return ToolResult(False, f"Oʻchirib boʻlmaydi: {raw} — {why}. Hech narsa oʻchirilmadi.")
        if not full.exists() and not full.is_symlink():
            missing.append(raw)
        elif full not in todo:
            todo.append(full)
    if not todo:
        return ToolResult(False, "Topilmadi: " + ", ".join(missing))
    try:
        send_to_recycle_bin(todo)
    except OSError as e:
        return ToolResult(False, f"Savatga joylab boʻlmadi: {e}")
    names = [rel(p, ctx.workspace) for p in todo]
    out = "Savatga joylandi: " + ", ".join(names)
    if missing:
        out += ". Topilmadi: " + ", ".join(missing)
    return ToolResult(True, out)
