"""Workspace qo'riqchisi: barcha fayl yo'llari shu yerdan o'tadi."""

from __future__ import annotations

import os
from pathlib import Path


def claude_dir() -> Path:
    return (Path.home() / ".claude").resolve()


def _inside(path: Path, root: Path) -> bool:
    p = os.path.normcase(str(path))
    r = os.path.normcase(str(root))
    return p == r or p.startswith(r.rstrip("\\/") + os.sep)


# Kirish kalitlari — hech qachon o'qilmaydi/yozilmaydi (masalan ~/.claude/.credentials.json — Claude tokenlari)
SECRET_NAMES = {".credentials.json", "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa"}


def resolve_path(p: str, workspace: Path, write: bool) -> Path:
    """Yo'lni to'liq ochadi (symlink, .., ~) va ruxsatni tekshiradi.

    O'qish: workspace yoki ~/.claude ichida. Yozish: faqat workspace ichida. Maxfiy kalit fayllari — hech qachon.
    """
    ws = Path(workspace).resolve()
    raw = Path(os.path.expanduser(str(p).strip()))
    full = (raw if raw.is_absolute() else ws / raw).resolve()

    if full.name.lower() in SECRET_NAMES:
        raise PermissionError(f"Ruxsat yoʻq: {full.name} — maxfiy kirish kaliti fayli, agent uni ochmaydi")
    if _inside(full, ws):
        return full
    if not write and _inside(full, claude_dir()):
        return full
    where = "workspace" if write else "workspace yoki ~/.claude"
    raise PermissionError(f"Ruxsat yoʻq: {p} — faqat {where} ichida ishlash mumkin ({ws})")


def rel(path: Path, workspace: Path) -> str:
    """Foydalanuvchiga ko'rsatish uchun nisbiy yo'l (/ bilan)."""
    try:
        return path.resolve().relative_to(Path(workspace).resolve()).as_posix()
    except ValueError:
        return str(path)
