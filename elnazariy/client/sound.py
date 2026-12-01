"""Ishga tushish tovushi (Windows winsound, bloklamaydi; xato bo'lsa jim)."""
from __future__ import annotations

import sys
from pathlib import Path

STARTUP_WAV = Path(__file__).resolve().parent.parent / "assets" / "startup.wav"


def play_startup_sound(enabled: bool) -> bool:
    """Tovushni asinxron chaladi. Chalingan bo'lsa True."""
    if not enabled or sys.platform != "win32":
        return False
    try:
        import winsound

        if not STARTUP_WAV.is_file():
            return False
        winsound.PlaySound(str(STARTUP_WAV), winsound.SND_FILENAME | winsound.SND_ASYNC)
        return True
    except Exception:  # noqa: BLE001 — tovush hech qachon dasturni yiqitmasin
        return False
