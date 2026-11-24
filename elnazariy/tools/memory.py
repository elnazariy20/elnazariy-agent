"""remember: muhim faktni ~/.elnazariy/memory.md ga yozadi (keyingi suhbatlarda system promptga kiradi)."""

from __future__ import annotations

import datetime as dt

from elnazariy.tools.registry import ToolResult, tool


@tool(
    "remember",
    "Foydalanuvchi haqida yoki ish uchun muhim faktni doimiy xotiraga yozadi (keyingi suhbatlarda ham eslab qolinadi). "
    "Faqat foydalanuvchi soʻraganda yoki aniq foydali uzoq muddatli fakt boʻlsa ishlat.",
    risk="write",
    params={"fact": "bitta qisqa fakt"},
)
def remember(ctx, fact: str) -> ToolResult:
    fact = " ".join(fact.split())
    if not fact:
        return ToolResult(False, "Fakt boʻsh")
    path = ctx.settings.home / "memory.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    prefix = "" if not path.exists() or path.read_text(encoding="utf-8").endswith("\n") else "\n"
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"{prefix}- {dt.date.today().isoformat()}: {fact}\n")
    return ToolResult(True, f"Eslab qolindi: {fact}")
