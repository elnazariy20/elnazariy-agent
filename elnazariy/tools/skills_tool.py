"""load_skill: skillning to'liq yo'riqnomasini modelga yuklaydi."""

from __future__ import annotations

from elnazariy.skills import all_skills
from elnazariy.tools.registry import ToolResult, tool


@tool(
    "load_skill",
    "Skillning toʻliq yoʻriqnomasini yuklaydi. Mos vazifani boshlashdan OLDIN chaqir va unga amal qil.",
    risk="read",
    params={"name": "skill nomi"},
)
def load_skill(ctx, name: str) -> ToolResult:
    skills = {s.name: s for s in all_skills(ctx.settings)}
    s = skills.get(name.strip())
    if s is None:
        return ToolResult(False, f"Skill topilmadi: {name}. Mavjud: {', '.join(skills) or 'yoʻq'}")
    extra = sorted(p.name for p in s.path.iterdir() if p.is_file() and p.name != "SKILL.md")
    text = f"# Skill: {s.name}\n{s.body}"
    if extra:
        text += f"\n\nQoʻshimcha fayllar ({s.path}): " + ", ".join(extra)
    return ToolResult(True, text)
