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
FOF_WANTNUKEWARNINGS = 0x4000  # Savatga sigʻmasa — jimgina butunlay oʻchirmasin, xato bersin
DRIVE_FIXED = 3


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
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI | FOF_WANTNUKEWARNINGS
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


def _drive_type(path: Path) -> int:
    root = Path(path.anchor)
    if sys.platform != "win32":
        return DRIVE_FIXED
    return int(ctypes.windll.kernel32.GetDriveTypeW(str(root)))


IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003
IO_REPARSE_TAG_SYMLINK = 0xA000000C


def _is_link(p: Path) -> bool:
    """Faqat simvolik havola yoki junction. Boshqa reparse point (OneDrive, dedup...) — oddiy fayl: Savatga."""
    try:
        st = os.lstat(p)
    except OSError:
        return False
    if os.path.islink(p):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & 0x400) and getattr(st, "st_reparse_tag", 0) in (
        IO_REPARSE_TAG_SYMLINK, IO_REPARSE_TAG_MOUNT_POINT)


def _remove_link(p: Path) -> None:
    try:
        os.unlink(p)
    except (PermissionError, IsADirectoryError, OSError):
        os.rmdir(p)  # katalog havolasi/junction: faqat havolaning oʻzi


def _exists(p: Path) -> bool:
    return os.path.lexists(p)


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
    ws = Path(ctx.workspace).resolve()
    todo: list[Path] = []
    links: list[Path] = []
    missing: list[str] = []
    for raw in paths:
        try:
            lex = Path(os.path.normpath(ws / os.path.expanduser(str(raw).strip())))
            if _is_link(lex):
                resolve_path(str(lex.parent), ctx.workspace, write=True)  # havola sandbox ichida turibdi
                if lex not in links:
                    links.append(lex)
                continue
            full = resolve_path(raw, ctx.workspace, write=True)
        except PermissionError as e:
            return ToolResult(False, f"{e}. Hech narsa oʻchirilmadi.")
        why = _refusal(full, ctx.workspace)
        if why:
            return ToolResult(False, f"Oʻchirib boʻlmaydi: {raw} — {why}. Hech narsa oʻchirilmadi.")
        if _drive_type(full) != DRIVE_FIXED:
            return ToolResult(False, f"Oʻchirib boʻlmaydi: {raw} — bu diskda Savat yoʻq — oʻchirish rad etildi. "
                                     "Hech narsa oʻchirilmadi.")
        if not _exists(full):
            missing.append(raw)
        elif full not in todo:
            todo.append(full)
    # ota-papkasi ham roʻyxatda boʻlgan yoʻllar tushirib qoldiriladi
    todo = [p for p in todo if not any(q != p and _inside(p, q) for q in todo)]
    if not todo and not links:
        return ToolResult(False, "Topilmadi: " + ", ".join(missing))
    err = None
    if todo:
        try:
            send_to_recycle_bin(todo)
        except OSError as e:
            err = e
    done = [rel(p, ctx.workspace) for p in todo if not _exists(p)]
    left = [rel(p, ctx.workspace) for p in todo if _exists(p)]
    linked = []
    for lk in links:
        try:
            _remove_link(lk)
            linked.append(rel(lk, ctx.workspace))
        except OSError:
            left.append(rel(lk, ctx.workspace))
    parts = []
    if done:
        parts.append("Savatga oʻtkazildi: " + ", ".join(done))
    if linked:
        parts.append("havola oʻchirildi (manzil saqlandi): " + ", ".join(linked))
    if left:
        parts.append("Oʻchirilmadi: " + ", ".join(left) + (f" ({err})" if err else ""))
    if missing:
        parts.append("Topilmadi: " + ", ".join(missing))
    return ToolResult(not left, ". ".join(parts))
