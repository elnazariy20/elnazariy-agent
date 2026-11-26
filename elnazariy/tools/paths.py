"""Workspace qo'riqchisi: barcha fayl yo'llari shu yerdan o'tadi."""

from __future__ import annotations

import os
from pathlib import Path


def claude_dir() -> Path:
    return (Path.home() / ".claude").resolve()


def _known_folder(name: str, fallback: str) -> Path:
    """Windows ro'yxatidagi haqiqiy papka (OneDrive'ga ko'chirilgan bo'lsa ham)."""
    try:
        import winreg

        key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return Path(os.path.expandvars(winreg.QueryValueEx(k, name)[0]))
    except (ImportError, OSError):
        return Path.home() / fallback


def desktop_dir() -> Path:
    """Ish stoli. ELNAZARIY_DESKTOP — sinov/eval uchun (haqiqiy ish stoliga tegmaslik)."""
    env = os.environ.get("ELNAZARIY_DESKTOP")
    return Path(env).resolve() if env else _known_folder("Desktop", "Desktop").resolve()


def _safe_desktop() -> Path | None:
    """Ish stoli faqat oddiy pastki papka bo'lsa ruxsat beriladi. Ro'yxatda noto'g'ri sozlangan bo'lsa
    (uy papkasi, disk ildizi yoki ularning ota-papkasi) — ruxsat kengayib ketmasligi uchun None."""
    d = desktop_dir()
    home = Path.home().resolve()
    if d == Path(d.anchor) or _inside(home, d) or len(d.parts) < 3:
        return None
    return d



def _inside(path: Path, root: Path) -> bool:
    p = os.path.normcase(str(path))
    r = os.path.normcase(str(root))
    return p == r or p.startswith(r.rstrip("\\/") + os.sep)


# Kirish kalitlari — hech qachon o'qilmaydi/yozilmaydi (masalan ~/.claude/.credentials.json — Claude tokenlari)
SECRET_NAMES = {".credentials.json", "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa"}


def resolve_path(p: str, workspace: Path, write: bool) -> Path:
    """Yo'lni to'liq ochadi (symlink, .., ~) va ruxsatni tekshiradi.

    O'qish: workspace, ish stoli yoki ~/.claude ichida. Yozish: workspace yoki ish stoli ichida. Maxfiy kalit fayllari — hech qachon.
    """
    ws = Path(workspace).resolve()
    raw = Path(os.path.expanduser(str(p).strip()))
    full = (raw if raw.is_absolute() else ws / raw).resolve()

    if full.name.lower() in SECRET_NAMES:
        raise PermissionError(f"Ruxsat yoʻq: {full.name} — maxfiy kirish kaliti fayli, agent uni ochmaydi")
    if _inside(full, ws):
        return full
    desk = _safe_desktop()
    if desk is not None and _inside(full, desk):  # "ish stolida papka och" — foydalanuvchining odatiy so'rovi
        return full
    if not write and _inside(full, claude_dir()):
        return full
    where = "workspace yoki ish stoli" if write else "workspace, ish stoli yoki ~/.claude"
    raise PermissionError(f"Ruxsat yoʻq: {p} — faqat {where} ichida ishlash mumkin ({ws})")


def protect_cache(workspace: Path, name: str = ".elnazariy_cache") -> None:
    """Kesh papkasiga `.gitignore` (*) yozadi: git_commit (add -A) skrinshot/sahifa rasmlarini commitga qoʻshmasin.
    Havola (symlink/junction) boʻlsa yozilmaydi; fayl O_EXCL bilan yaratiladi (osilib qolgan havola orqali chiqib ketmasin)."""
    from elnazariy.tools.trash import _is_link

    root = Path(workspace) / name
    gi = root / ".gitignore"
    try:
        if not root.is_dir() or _is_link(root) or os.path.lexists(gi):
            return  # mavjud (yoki havola) — tegilmaydi
        fd = os.open(gi, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("*"+chr(10))
    except OSError:
        pass


def rel(path: Path, workspace: Path) -> str:
    """Foydalanuvchiga ko'rsatish uchun nisbiy yo'l (/ bilan)."""
    try:
        return path.resolve().relative_to(Path(workspace).resolve()).as_posix()
    except ValueError:
        return str(path)
