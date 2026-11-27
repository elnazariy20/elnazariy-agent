"""Rejalashtirish: todo (ko'p qadamli ish rejasi) va delegate (yordamchi agent)."""

from __future__ import annotations

import dataclasses

from elnazariy.agent.events import Done, Error, TodoUpdate, ToolEnd, ToolStart
from elnazariy.tools.registry import ToolResult, tool

STATUSES = ("kutilmoqda", "bajarilmoqda", "bajarildi")
MARK = {"kutilmoqda": "☐", "bajarilmoqda": "◐", "bajarildi": "☑"}
SUB_MAX_STEPS = 15


@tool(
    "todo",
    "Koʻp qadamli vazifa rejasini yuritadi. 3 qadamdan uzun ishda AVVAL reja tuz, har qadamdan keyin "
    "holatini yangila. Har safar BUTUN roʻyxatni yubor. Holatlar: kutilmoqda, bajarilmoqda, bajarildi.",
    risk="read",
    params={"items": "[{\"text\": \"qadam\", \"status\": \"kutilmoqda\"}, ...]"},
)
async def todo(ctx, items: list[dict]) -> ToolResult:
    clean = []
    for it in items:
        if not isinstance(it, dict) or not str(it.get("text", "")).strip():
            return ToolResult(False, "Har bir element {text, status} boʻlishi kerak")
        status = it.get("status", "kutilmoqda")
        if status not in STATUSES:
            return ToolResult(False, f"Notoʻgʻri holat: {status!r}. Mumkin: {', '.join(STATUSES)}")
        clean.append({"text": str(it["text"]).strip(), "status": status})
    await ctx.emit(TodoUpdate(clean))
    done = sum(i["status"] == "bajarildi" for i in clean)
    lines = [f"{MARK[i['status']]} {i['text']}" for i in clean]
    return ToolResult(True, f"Reja yangilandi ({done}/{len(clean)} bajarildi):\n" + "\n".join(lines))


@tool(
    "delegate",
    "Mustaqil kichik vazifani yordamchi agentga beradi (toza kontekst bilan) va uning yakuniy javobini qaytaradi. "
    "Katta ishni boʻlaklarga boʻlish yoki koʻp fayllarni oʻrganish uchun ishlat. Vazifani toʻliq va aniq yoz.",
    risk="read",
    params={"task": "yordamchi uchun toʻliq vazifa matni", "tools": "ruxsat etilgan asboblar (ixtiyoriy)"},
)
async def delegate(ctx, task: str, tools: list[str] | None = None) -> ToolResult:
    from elnazariy.agent.loop import Agent

    parent = ctx.agent
    if parent is None:
        return ToolResult(False, "delegate faqat agent ichida ishlaydi")
    sub_settings = dataclasses.replace(parent.settings, max_steps=min(SUB_MAX_STEPS, parent.settings.max_steps))
    sub = Agent(
        sub_settings,
        parent.llm,
        parent.registry.subset(tools, exclude=("delegate",)),
        lambda emit: dataclasses.replace(ctx, emit=emit, agent=None),
        system_prompt=parent.system_prompt,
        trim=parent.trim,
        context=parent.context,
        inherit_turn_id=True,
    )
    sub.seen_files = parent.seen_files  # oʻqilgan fayllar umumiy (read-before-write)
    used = 0
    async for event in sub.run(task):
        if isinstance(event, (ToolStart, ToolEnd)):
            if isinstance(event, ToolStart):
                used += 1
            await ctx.emit(dataclasses.replace(event, id=f"sub-{event.id}"))
        elif isinstance(event, Done):
            return ToolResult(True, f"Yordamchi javobi ({used} ta asbob ishlatdi):\n{event.text}")
        elif isinstance(event, Error):
            return ToolResult(False, f"Yordamchi xatosi: {event.message}")
    return ToolResult(False, "Yordamchi javob bermadi")
