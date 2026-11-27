"""Desktop ilova oynasi (pywebview / WebView2). Bitta nusxa: ochiq bo'lsa yangi suhbatga fokus beriladi."""

from __future__ import annotations

import ctypes
import os
import subprocess
from pathlib import Path

# Bu kengaytmalar hech qachon ishga tushirilmaydi — faqat Explorer'da ko'rsatiladi
_DANGEROUS = {".exe", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
              ".msi", ".msp", ".lnk", ".scr", ".pif", ".hta", ".cpl", ".reg", ".py", ".pyw", ".jar", ".dll", ".url"}


ICON = Path(__file__).parent / "assets" / "elnazariy.ico"
APP_ID = "Elnazariy.ShaxsiyAgent"


def _set_app_id() -> None:
    """Vazifalar panelida Python emas, alohida "Elnazariy" ilovasi bo'lib ko'rinsin."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError):
        pass


def _startfile(path: str) -> None:
    os.startfile(path)  # noqa: S606 — faqat xavfsiz turdagi fayllar uchun chaqiriladi


def _select_in_explorer(path: str) -> None:
    subprocess.Popen(["explorer", "/select,", path])


class DesktopApi:
    """JS dan chaqiriladigan funksiyalar. Public atribut YO'Q (pywebview ularni JS ga eksport qiladi)."""

    def pick_folder(self) -> str | None:
        import webview

        if not webview.windows:
            return None
        kind = webview.FileDialog.FOLDER if hasattr(webview, "FileDialog") else webview.FOLDER_DIALOG
        result = webview.windows[0].create_file_dialog(kind)
        if not result:
            return None
        return str(result[0] if isinstance(result, (list, tuple)) else result)

    def quit(self) -> None:
        """Server to'xtaganda ilova oynasini yopadi."""
        import webview

        for w in list(webview.windows):
            w.destroy()

    def open_path(self, path: str) -> bool:
        p = Path(path)
        if not p.exists():
            return False
        if p.is_file() and p.suffix.lower() in _DANGEROUS:
            _select_in_explorer(str(p))
        else:
            _startfile(str(p))
        return True


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    # Windows: os.kill(pid, 0) jarayonni O'LDIRADI — shuning uchun WinAPI orqali tekshiramiz
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def acquire_lock(lock: Path) -> bool:
    lock = Path(lock)
    if lock.exists():
        try:
            pid = int(lock.read_text().strip())
        except (ValueError, OSError):
            pid = 0
        if _pid_alive(pid):
            return False
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(str(os.getpid()))
    return True


def release_lock(lock: Path) -> None:
    lock = Path(lock)
    try:
        if lock.read_text().strip() == str(os.getpid()):
            lock.unlink()
    except OSError:
        pass


def run_desktop(base_url: str, session_id: str | None, home: Path) -> bool:
    """Oynani ochadi (bloklaydi). Oyna allaqachon ochiq bo'lsa fokus yuborib False qaytaradi."""
    import httpx

    lock = Path(home) / "desktop.lock"
    if not acquire_lock(lock):
        if session_id:
            try:
                httpx.post(f"{base_url}/api/focus/{session_id}", timeout=3)
            except httpx.HTTPError:
                pass
        return False
    try:
        import webview

        _set_app_id()
        url = f"{base_url}/?s={session_id}" if session_id else f"{base_url}/"
        # 1180x720: 125-150% masshtabli 1080p ekranda ham vazifalar paneli ustiga chiqmaydi
        webview.create_window("Elnazariy", url, js_api=DesktopApi(), width=1180, height=720,
                              min_size=(720, 500), text_select=True)
        webview.start(icon=str(ICON))
    finally:
        release_lock(lock)
    return True


def main(argv: list[str] | None = None) -> int:
    import argparse

    from elnazariy.config import load_settings

    p = argparse.ArgumentParser(prog="elnazariy-desktop")
    p.add_argument("--base", default=None)
    p.add_argument("--session", default=None)
    a = p.parse_args(argv)
    settings = load_settings()
    run_desktop(a.base or f"http://127.0.0.1:{settings.port}", a.session, settings.home)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
