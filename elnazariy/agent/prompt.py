"""System prompt: rol, qoidalar, asbob tanlash yo'riqnomasi, skilllar, xotira, loyiha yo'riqnomasi."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from elnazariy.config import Settings

FILE_CUT = 4000

RULES = [
    "Doim oʻzbek tilida (lotin) javob ber.",
    "Hisob-kitobni oʻzing qilma — math_solve yoki run_python dan foydalan.",
    "Katta jadval va fayllarni oʻqib oʻtirma — data_profile va data_query dan foydalan.",
    "3 qadamdan uzun vazifada avval todo bilan reja tuz.",
    "Faylni oʻzgartirishdan oldin uni oʻqi, keyin natijani tekshir.",
    "Bag yoki zaiflik izlashda avval lint va security_scan, keyin kodni oʻqib tasdiqla.",
    "Bilmasang — bilmayman de, uydirma.",
]

TOOL_GUIDE = """\
- Fayllar: list_dir, glob, grep, read_file; oʻzgartirish: edit_file, write_file; papka: make_dir
- Katta loyiha/hujjatlarda maʼno boʻyicha qidirish: search_docs (indeks: index_folder)
- Matematika: math_solve (tenglama, integral, hosila, limit, matritsa…); murakkab hisob/grafik: run_python
- Jadvallar (CSV/Excel, millionlab qator): data_profile → data_query (SQL) → natijani faylga: data_export
  (SQL natijasini HECH QACHON qoʻlda excel_write ga koʻchirma — data_export oʻzi aniq yozadi)
- Excel: excel_read; excel_write faqat qoʻlda tuzilgan kichik jadval uchun; Word: word_read, word_write, word_edit
- PDF: pdf_read (matn); skaner qilingan PDF: pdf_page_image → view_image
- Rasm (skrinshot, chizma, jadval rasmi): view_image; foydalanuvchi biriktirgan rasm xabarning oʻzida koʻrinadi
- Kirill↔lotin: uz_convert, word_convert, excel_convert
- Kod sifati: lint (bag), security_scan (zaiflik), deps_audit, run_tests
- Git: git_status, git_diff (tahrirdan keyin tekshir), git_log, git_commit, git_undo_file (notoʻgʻri tahrirni qaytarish)
- Buyruqlar: run_command (PowerShell); katta ishni boʻlish: delegate; reja: todo; eslab qolish: remember"""


def _read_cut(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    return text[:FILE_CUT]


def build_static_prompt(skills: list) -> str:
    """O'ZGARMAYDIGAN qism: rol, qoidalar, asbob yo'riqnomasi, skilllar.

    Tezlik uchun muhim: Ollama shu qism + asboblar sxemasini (~6000 token) keshlaydi va keyingi so'rovlarda
    qayta hisoblamaydi (o'lchangan: prefill 4.0 s → 0.4 s). Sana, papka, xotira kabi o'zgaruvchan narsalar
    bu yerga QO'SHILMAYDI — ular build_context da.
    """
    parts = [
        "Sen — Elnazariy, foydalanuvchining shaxsiy AI yordamchisisan. Kompyuterda lokal, internetsiz ishlaysan. "
        "Vazifani asboblar yordamida oxirigacha bajar, natijani tekshir va qisqa, aniq hisobot ber.",
        "Qoidalar:\n" + "\n".join(f"- {r}" for r in RULES),
        "Qaysi asbob qachon:\n" + TOOL_GUIDE,
    ]
    if skills:
        parts.append(
            "Skilllar (mos vazifadan OLDIN load_skill bilan toʻliq yoʻriqnomani yukla):\n"
            + "\n".join(f"- {s.name}: {s.description}" for s in skills)
        )
    return "\n\n".join(parts)


def build_context(settings: Settings, workspace: Path) -> str:
    """O'zgaruvchan kontekst (ikkinchi system xabari): sana, ish papkasi, xotira, loyiha yo'riqnomasi."""
    parts = [f"Bugun: {dt.date.today().isoformat()}. Ish papkasi: {workspace}"]
    memory = _read_cut(settings.home / "memory.md")
    if memory:
        parts.append("Xotira (oldingi suhbatlardan):\n" + memory)
    for name in ("ELNAZARIY.md", "CLAUDE.md"):
        f = Path(workspace) / name
        if f.is_file():
            text = _read_cut(f)
            if text:
                parts.append(f"Loyiha yoʻriqnomasi ({name}):\n{text}")
            break
    return "\n\n".join(parts)
