"""Skilllar: <papka>/<nom>/SKILL.md (frontmatter: name, description). Foydalanuvchi skilli ichkisidan ustun."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from elnazariy.config import Settings


@dataclass
class Skill:
    name: str
    description: str
    path: Path
    body: str


def builtin_skills_dir() -> Path:
    return Path(__file__).parent / "skills_builtin"


def skill_dirs(settings: Settings) -> list[Path]:
    return [builtin_skills_dir(), settings.home / "skills"]


def _parse(text: str) -> tuple[dict, str] | None:
    lines = text.lstrip("﻿").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    meta = {}
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return meta, "\n".join(lines[i + 1:]).strip()
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"').strip("'")
    return None


def load_skills(directory: Path) -> list[Skill]:
    directory = Path(directory)
    if not directory.is_dir():
        return []
    out = []
    for d in sorted(p for p in directory.iterdir() if p.is_dir()):
        f = d / "SKILL.md"
        if not f.is_file():
            continue
        parsed = _parse(f.read_text(encoding="utf-8", errors="replace"))
        if not parsed or not parsed[0].get("name") or not parsed[0].get("description"):
            print(f"[elnazariy] skill oʻtkazib yuborildi (frontmatter yoʻq): {f}", file=sys.stderr)
            continue
        meta, body = parsed
        out.append(Skill(meta["name"], meta["description"], d, body))
    return out


def expand_skill_command(text: str, settings: Settings) -> str | None:
    """'/skill-nomi vazifa' → modelga skillni yuklash ko'rsatmasi. Skill bo'lmasa None (matn o'zgarmaydi)."""
    s = text.strip()
    if not s.startswith("/") or len(s) < 2:
        return None
    name, _, rest = s[1:].partition(" ")
    names = {sk.name for sk in all_skills(settings)}
    if name not in names:
        return None
    task = rest.strip() or "Skill yoʻriqnomasiga koʻra ishni boshla (kerak boʻlsa mendan aniqlashtir)."
    return f"Avval load_skill bilan '{name}' skillini yukla va unga amal qil. Vazifa: {task}"


def all_skills(settings: Settings) -> list[Skill]:
    by_name: dict[str, Skill] = {}
    for d in skill_dirs(settings):
        for s in load_skills(d):
            by_name[s.name] = s
    return sorted(by_name.values(), key=lambda s: s.name)
