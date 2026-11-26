"""undo_changes: oldingi navbat(lar)da agent yozgan/oʻchirgan narsalarni checkpointdan qaytaradi."""

from __future__ import annotations

from elnazariy.safety.checkpoints import CheckpointStore
from elnazariy.tools.registry import ToolResult, tool

MAX_UNDO_TURNS = 20


def checkpoint_store(ctx) -> CheckpointStore:
    return CheckpointStore(ctx.settings.home / "checkpoints")


@tool(
    "undo_changes",
    "Oldingi navbat(lar)dagi oʻzgarishlarni qaytaradi: agent yozgan, tahrirlagan yoki oʻchirgan fayllar "
    "asl holiga tiklanadi, yangi yaratilganlari Savatga oʻtkaziladi. Joriy navbatga tegmaydi. "
    "Foydalanuvchi «qaytar», «bekor qil», «oldingi holiga keltir» desa ishlat.",
    risk="write",
    params={"turns": "nechta oxirgi navbat qaytarilsin (1–20, standart 1)"},
)
def undo_changes(ctx, turns: int = 1) -> ToolResult:
    turns = max(1, min(MAX_UNDO_TURNS, int(turns)))
    lines = checkpoint_store(ctx).undo(ctx.session_id, turns=turns, current_turn=ctx.turn_id)
    if not lines:
        return ToolResult(False, "Qaytariladigan oʻzgarish yoʻq (oldingi navbatlarda nusxa saqlanmagan).")
    failed = any(line.startswith(("Tiklab boʻlmadi", "Savatga oʻtkazib boʻlmadi")) for line in lines)
    return ToolResult(not failed, "\n".join(lines))
