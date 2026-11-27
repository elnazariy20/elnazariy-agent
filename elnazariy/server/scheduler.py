"""Eslatma rejalashtiruvchisi: muddati yetganlarni xabar qiladi (ilova/terminal + Windows bildirishnomasi)."""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable
from xml.sax.saxutils import escape

from elnazariy.store import SessionStore

APP_ID = "Elnazariy"
# Oʻrnatilgan Windows PowerShell AUMID si: oʻz AppId ni roʻyxatga olib boʻlmasa shu bilan koʻrsatiladi
FALLBACK_APP_ID = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe"
AUMID_KEY = "Software\\Classes\\AppUserModelId\\" + APP_ID
TOAST_TIMEOUT = 15
CREATE_NO_WINDOW = 0x08000000
LATE_SECONDS = 120  # shundan ortiq kechiksa «(kechikdi)» (kompyuter uxlagan/oʻchiq boʻlgan)
LATE_MARK = " (kechikdi)"
MAX_ATTEMPTS = 20  # yetkazilmasa shuncha tikdan keyin baribir «bajarildi» deb belgilanadi (log bilan)
log = logging.getLogger(__name__)

# Statik skript: matn unga faqat muhit oʻzgaruvchisi orqali keladi (buyruq matniga qoʻshilmaydi).
_TOAST_SCRIPT = """$ErrorActionPreference = 'Stop'
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml($env:ELNAZARIY_TOAST_XML)
$toast = New-Object Windows.UI.Notifications.ToastNotification $xml
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:ELNAZARIY_TOAST_APPID).Show($toast)
"""
_BAD_XML_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def _xml_text(s: str) -> str:
    return escape(_BAD_XML_CHARS.sub("", s))


def build_toast_xml(title: str, body: str) -> str:
    return ('<toast><visual><binding template="ToastGeneric">'
            f"<text>{_xml_text(title)}</text><text>{_xml_text(body)}</text>"
            "</binding></visual></toast>")


def register_aumid() -> bool:
    """AppId ni HKCU ga yozadi (admin kerak emas, idempotent): roʻyxatsiz AppId bilan Windows 11 toast ni tashlab yuboradi."""
    try:
        import winreg

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, AUMID_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_ID)
            winreg.SetValueEx(key, "ShowInActionCenter", 0, winreg.REG_DWORD, 1)
        return True
    except (ImportError, OSError):
        return False


def send_toast(title: str, body: str) -> bool:
    """Windows bildirishnomasi. Matn XML-escape qilinadi va muhit oʻzgaruvchisi orqali beriladi."""
    if sys.platform != "win32":
        return False
    encoded = base64.b64encode(_TOAST_SCRIPT.encode("utf-16-le")).decode("ascii")
    app_id = APP_ID if register_aumid() else FALLBACK_APP_ID
    env = {**os.environ, "ELNAZARIY_TOAST_XML": build_toast_xml(title, body), "ELNAZARIY_TOAST_APPID": app_id}
    try:
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-EncodedCommand", encoded],
            check=False, env=env, capture_output=True, timeout=TOAST_TIMEOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", CREATE_NO_WINDOW))
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


class Scheduler:
    def __init__(self, store: SessionStore, notify: Callable[[dict], Awaitable[bool | None]], interval: float = 15):
        self.store = store
        self.notify = notify
        self.interval = interval
        self._first = True
        self._attempts: dict[str, int] = {}

    async def tick(self) -> None:
        now = time.time()
        first, self._first = self._first, False
        for r in await asyncio.to_thread(self.store.due_reminders, now):
            late = first or now - r["due"] > max(LATE_SECONDS, 2 * self.interval)
            event = {"type": "reminder", "id": r["id"], "session_id": r["session_id"], "text": r["text"],
                     "due": r["due"], "late": late}
            delivered = False
            try:
                delivered = (await self.notify(event)) is not False  # None — eski notify (qiymat qaytarmaydi)
            except Exception:
                log.exception("eslatma xabari yuborilmadi: %s", r["id"])
            if not delivered:
                n = self._attempts.get(r["id"], 0) + 1
                self._attempts[r["id"]] = n
                if n < MAX_ATTEMPTS:
                    continue  # hech kim olmadi (ilova yopiq) — keyingi tiklarda qayta uriniladi
                log.warning("eslatma %d urinishdan keyin ham yetkazilmadi, tashlandi: %s", n, r["id"])
            self._attempts.pop(r["id"], None)
            await asyncio.to_thread(self.store.mark_fired, r["id"], time.time())

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("rejalashtiruvchi tiki xato berdi")
            await asyncio.sleep(self.interval)
