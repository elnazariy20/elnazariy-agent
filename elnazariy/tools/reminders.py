"""Eslatmalar: vaqt matni deterministik grammatika bilan aniq sanaga aylanadi, rejalashtiruvchi vaqti kelganda xabar beradi."""

from __future__ import annotations

from datetime import datetime

from elnazariy.agent.when import format_due, parse_when
from elnazariy.store import SessionStore
from elnazariy.tools.registry import ToolResult, tool

MAX_TEXT = 500


def _now() -> datetime:
    return datetime.now()


def _store(ctx) -> SessionStore:
    return SessionStore(ctx.settings.home / "elnazariy.db")


@tool(
    "remind",
    "Eslatma qoʻyadi: belgilangan vaqtda ilovada va Windows bildirishnomasida chiqadi. "
    "qachon — foydalanuvchi aytgan vaqt matni oʻzgartirilmasdan (masalan «ertaga soat 9 da», «30 daqiqadan keyin», "
    "«dushanba 14:30»). Vaqtni oʻzing hisoblama.",
    risk="write",
    params={"qachon": "vaqt matni, foydalanuvchi aytganidek", "matn": "eslatma matni"},
)
def remind(ctx, qachon: str, matn: str) -> ToolResult:
    matn = " ".join(matn.split())[:MAX_TEXT]
    if not matn:
        return ToolResult(False, "Eslatma matni boʻsh")
    due = parse_when(qachon, _now())
    if due is None:
        return ToolResult(False, "Vaqtni tushunmadim, aniqroq ayting (masalan: «ertaga soat 9 da»)")
    _store(ctx).add_reminder(ctx.session_id, due.timestamp(), matn)
    return ToolResult(True, f"Eslatma: {format_due(due)} — {matn}")


@tool("reminders_list", "Kutilayotgan eslatmalar roʻyxati (id, vaqt, matn). Eslatmalar umumiy: bitta foydalanuvchili ilova, barcha suhbatlardagilar chiqadi.", risk="read")
def reminders_list(ctx) -> ToolResult:
    items = _store(ctx).list_reminders()
    if not items:
        return ToolResult(True, "Kutilayotgan eslatma yoʻq")
    return ToolResult(True, "\n".join(
        f"{r['id']}  {format_due(datetime.fromtimestamp(r['due']))} — {r['text']}" for r in items))


@tool("reminder_cancel", "Eslatmani id boʻyicha bekor qiladi (id — reminders_list dan). Eslatmalar umumiy (bitta foydalanuvchili ilova): istalgan suhbatdagisini bekor qilish mumkin.", risk="write",
      params={"id": "eslatma id si"})
def reminder_cancel(ctx, id: str) -> ToolResult:
    if _store(ctx).cancel_reminder(id.strip()):
        return ToolResult(True, f"Eslatma bekor qilindi: {id}")
    return ToolResult(False, f"Kutilayotgan eslatma topilmadi: {id}")
