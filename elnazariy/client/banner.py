"""Kali Linux uslubidagi ishga tushish banneri (pyfiglet + gradient)."""
from __future__ import annotations

import time
from datetime import datetime

from rich.console import Console, Group, RenderableType
from rich.panel import Panel
from rich.text import Text

TITLE = "ELNAZARIY"
FONTS = ("ansi_shadow", "slant", "standard")
# yuqoridan pastga: qizil -> binafsha -> ko'k
GRADIENT = ((255, 45, 85), (170, 60, 220), (40, 120, 255))
HINT = "/yordam — buyruqlar · Esc — toʻxtatish · Ctrl+D — chiqish"
HINT_ASCII = "/yordam - buyruqlar | Esc - toxtatish | Ctrl+D - chiqish"


def _lerp_color(pos: float) -> str:
    seg = 0 if pos < 0.5 else 1
    t = pos * 2 - seg
    a, b = GRADIENT[seg], GRADIENT[seg + 1]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def figlet_lines(max_width: int, text: str = TITLE, ascii_only: bool = False) -> list[str]:
    """Konsolga sig'adigan birinchi shriftdagi ASCII qatorlar; bo'lmasa bo'sh ro'yxat."""
    try:
        import pyfiglet
    except Exception:  # noqa: BLE001
        return []
    for font in (FONTS[1:] if ascii_only else FONTS):  # ansi_shadow blok belgilari ASCII emas
        try:
            raw = pyfiglet.figlet_format(text, font=font, width=500)
        except Exception:  # noqa: BLE001, S112
            continue
        lines = [ln.rstrip() for ln in raw.splitlines()]
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        if lines and max(len(ln) for ln in lines) <= max_width:
            return lines
    return []


def gradient_text(lines: list[str]) -> Text:
    out = Text()
    n = max(len(lines) - 1, 1)
    for i, ln in enumerate(lines):
        out.append(ln, style=f"bold {_lerp_color(i / n)}")
        if i < len(lines) - 1:
            out.append("\n")
    return out


def info_lines(version: str, model: str, stt_model: str, workspace: str, now: datetime | None = None) -> Text:
    now = now or datetime.now()
    rows = [("Versiya", f"v{version}"), ("Model", model or "—"), ("Ovoz (STT)", stt_model or "o‘chiq"),
            ("Papka", workspace), ("Sana/vaqt", now.strftime("%Y-%m-%d %H:%M"))]
    t = Text()
    for i, (k, v) in enumerate(rows):
        t.append("[+]", style="bold green")
        t.append(f" {k}: ", style="bold white")
        t.append(v, style="bold bright_blue")
        if i < len(rows) - 1:
            t.append("\n")
    return t


def render_kali_banner(version: str, model: str, stt_model: str, workspace: str, ascii_mode: bool = False,
                       width: int = 80, now: datetime | None = None) -> RenderableType:
    lines = figlet_lines(width - 2, ascii_only=ascii_mode)
    head = gradient_text(lines) if lines else Panel(
        Text(f"ELNAZARIY v{version}", style="bold #aa3cdc", justify="center"), border_style="#aa3cdc",
        expand=False)
    hint = Text(HINT_ASCII if ascii_mode else HINT, style="dim")
    return Group(head, Text(""), info_lines(version, model, stt_model, workspace, now), Text(""), hint)


def boot_effect(console: Console, sleep=time.sleep, total: float = 0.5) -> None:
    """Qisqa `[*] ... [ OK ]` effekti. Faqat interaktiv konsolda (isatty)."""
    if not console.is_terminal:
        return
    steps = ("Yadro yuklanmoqda", "Asboblar tekshirilmoqda", "Xotira ulanmoqda", "Model tayyorlanmoqda")
    for s in steps:
        line = Text()
        line.append("[*] ", style="bold cyan")
        line.append(f"{s}... ")
        line.append("[ ", style="dim")
        line.append("OK", style="bold green")
        line.append(" ]", style="dim")
        console.print(line)
        sleep(total / len(steps))


def print_banner(console: Console, version: str, model: str, stt_model: str, workspace: str,
                 ascii_mode: bool = False, effect: bool = True) -> None:
    if effect:
        boot_effect(console)
    console.print(render_kali_banner(version, model, stt_model, workspace, ascii_mode, console.width))
