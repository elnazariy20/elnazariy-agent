"""O'zbek tili: kirill ↔ lotin o'girish (rasmiy qoidalar), apostroflarni to'g'rilash, Word/Excel ni o'girish."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from elnazariy.tools.paths import rel, resolve_path
from elnazariy.tools.registry import ToolResult, tool

OKINA = "ʻ"  # U+02BB — oʻ, gʻ
TUTUQ = "ʼ"  # U+02BC — tutuq belgisi
_APOS = "'‘’`ʻʼ"

_CYR_VOWELS = set("аеёиоуўэюяы")
_CYR2LAT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ё": "yo", "ж": "j", "з": "z", "и": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s",
    "т": "t", "у": "u", "ф": "f", "х": "x", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": TUTUQ, "ы": "i",
    "ь": "", "э": "e", "ю": "yu", "я": "ya", "ў": "o" + OKINA, "қ": "q", "ғ": "g" + OKINA, "ҳ": "h",
}
_LAT2CYR_DI = {"o" + OKINA: "ў", "g" + OKINA: "ғ", "sh": "ш", "ch": "ч", "yo": "ё", "yu": "ю", "ya": "я", "ye": "е"}
_LAT2CYR = {
    "a": "а", "b": "б", "d": "д", "f": "ф", "g": "г", "h": "ҳ", "i": "и", "j": "ж", "k": "к", "l": "л",
    "m": "м", "n": "н", "o": "о", "p": "п", "q": "қ", "r": "р", "s": "с", "t": "т", "u": "у", "v": "в",
    "x": "х", "y": "й", "z": "з", "c": "с", "w": "в",
}


def _case(src_upper: bool, mapped: str, next_upper: bool, prev_upper: bool) -> str:
    if not src_upper or not mapped:
        return mapped
    if len(mapped) > 1 and (next_upper or (prev_upper and not next_upper)):
        return mapped.upper()  # SHAHAR
    return mapped[0].upper() + mapped[1:]  # Shahar


def to_latin(text: str, prev: str = "") -> str:
    out = []
    for i, ch in enumerate(text):
        low = ch.lower()
        before = text[i - 1] if i > 0 else prev
        after = text[i + 1] if i + 1 < len(text) else ""
        if low == "е":
            word_start = not before.isalpha() or before.lower() in _CYR_VOWELS or before.lower() in "ъь"
            m = "ye" if word_start else "e"
        elif low == "ц":
            m = "ts" if before.lower() in _CYR_VOWELS else "s"
        elif low in _CYR2LAT:
            m = _CYR2LAT[low]
        else:
            out.append(ch)
            continue
        out.append(_case(ch.isupper(), m, after.isupper(), before.isupper()))
    return "".join(out)


def _unify_okina(text: str) -> str:
    return re.sub(r"([OoGg])[" + _APOS + r"]", lambda m: m.group(1) + OKINA, text)


def to_cyrillic(text: str, prev: str = "") -> str:
    text = _unify_okina(text)
    out, i = [], 0
    while i < len(text):
        two, ch = text[i:i + 2], text[i]
        before = text[i - 1] if i > 0 else prev
        if two.lower() in _LAT2CYR_DI:
            m, step = _LAT2CYR_DI[two.lower()], 2
        elif ch.lower() == "e":
            m, step = ("э" if not before.isalpha() else "е"), 1
        elif ch in "'’`ʼ" and before.isalpha() and text[i + 1:i + 2].isalpha():
            m, step = "ъ", 1
        elif ch.lower() in _LAT2CYR:
            m, step = _LAT2CYR[ch.lower()], 1
        else:
            out.append(ch)
            i += 1
            continue
        out.append(m.upper() if ch.isupper() else m)
        i += step
    return "".join(out)


def convert(text: str, to: str, prev: str = "") -> str:
    if to == "lotin":
        return to_latin(text, prev)
    if to == "kirill":
        return to_cyrillic(text, prev)
    raise ValueError("to faqat 'lotin' yoki 'kirill' boʻlishi mumkin")


_CODE = re.compile(r"(```.*?```|`[^`\n]*`)", re.S)


def _normalize_plain(s: str) -> str:
    s = re.sub(r"([OoGg])[" + _APOS + r"](?=[A-Za-z])", lambda m: m.group(1) + OKINA, s)
    return re.sub(r"(?<=[A-Za-z" + OKINA + r"])['’`ʼ](?=[A-Za-z])", TUTUQ, s)


_TURKISH = set("ışğüöçİŞĞÜÖÇ")
_UZ_CYR = set("ўқғҳЎҚҒҲ")
_EN_COMMON = {"the", "and", "you", "i", "am", "can", "with", "for", "help", "your", "is", "are", "this",
              "that", "to", "of", "it", "assistant", "here", "sorry", "today", "what", "please", "still"}
_UZ_COMMON = {"va", "men", "siz", "sizga", "uchun", "bilan", "bu", "ham", "bor", "yoʻq", "qilish", "boʻyicha",
              "natija", "yordam", "kerak", "mumkin", "emas", "edi", "qildim", "faylda", "papkada"}


def looks_uzbek(text: str) -> bool:
    """Javob o'zbekcha ekanini taxminlaydi (kod bloklari hisobga olinmaydi). Qisqa matn — True."""
    plain = _CODE.sub(" ", normalize_uz(text))
    words = re.findall(r"[^\W\d_]+(?:[ʻʼ'][^\W\d_]+)*", plain.lower())
    if len(words) < 4:
        return True
    if sum(ch in _TURKISH for ch in plain) >= 2:
        return False
    cyr = sum("а" <= ch <= "я" or ch in "ёўқғҳ" for ch in plain.lower())
    letters = sum(ch.isalpha() for ch in plain) or 1
    if cyr / letters > 0.3:
        return any(ch in _UZ_CYR for ch in plain)
    en = sum(w in _EN_COMMON for w in words)
    uz = sum(w in _UZ_COMMON for w in words)
    return not (en / len(words) > 0.15 and uz == 0)


def normalize_uz(text: str) -> str:
    """o' → oʻ, g' → gʻ, so'z ichidagi apostrof → ʼ. Kod bloklariga tegilmaydi."""
    parts = _CODE.split(text)
    return "".join(p if i % 2 else _normalize_plain(p) for i, p in enumerate(parts))


# ---------- asboblar ----------

@tool(
    "uz_convert",
    "Oʻzbek matnini kirilldan lotinga yoki lotindan kirillga oʻgiradi (rasmiy qoidalar: ц, е, ё, ъ, ў, ғ, қ, ҳ).",
    risk="read",
    params={"text": "matn", "to": "lotin yoki kirill"},
)
def uz_convert(ctx, text: str, to: Literal["lotin", "kirill"]) -> str:
    return convert(text, to)


def _default_out(p: Path, to: str) -> Path:
    return p.with_name(f"{p.stem}_{to}{p.suffix}")


def _convert_default_target(kw: dict) -> list[str]:
    if kw.get("path") and kw.get("to") and not kw.get("out_path"):
        return [str(_default_out(Path(kw["path"]), kw["to"]))]
    return []


@tool(
    "word_convert",
    "Butun Word (.docx) hujjatni kirill↔lotin oʻgiradi, formatlash saqlanadi. Asl fayl oʻzgarmaydi — "
    "natija yangi faylga yoziladi (standart: nom_lotin.docx).",
    risk="write",
    params={"path": "fayl.docx", "to": "lotin yoki kirill", "out_path": "natija fayli (ixtiyoriy)"},
    targets=_convert_default_target,
)
def word_convert(ctx, path: str, to: Literal["lotin", "kirill"], out_path: str | None = None) -> ToolResult:
    from docx import Document

    from elnazariy.tools.office import all_paragraphs

    src = resolve_path(path, ctx.workspace, write=False)
    if not src.is_file():
        return ToolResult(False, f"Fayl topilmadi: {path}")
    out = resolve_path(out_path, ctx.workspace, write=True) if out_path else _default_out(src, to)
    resolve_path(str(out), ctx.workspace, write=True)
    doc = Document(str(src))
    seen, n = set(), 0
    for para in all_paragraphs(doc):
        if id(para._p) in seen:
            continue
        seen.add(id(para._p))
        prev = ""
        for run in para.runs:
            original = run.text
            if original:
                run.text = convert(original, to, prev)
                prev = original[-1]
                n += 1
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    name = rel(out, ctx.workspace)
    return ToolResult(True, f"Oʻgirildi ({to}): {name} — {n} ta matn boʻlagi", files=[name])


@tool(
    "excel_convert",
    "Excel fayldagi barcha matnli kataklarni kirill↔lotin oʻgiradi (raqam va formulalarga tegmaydi). "
    "Asl fayl oʻzgarmaydi — natija yangi faylga.",
    risk="write",
    params={"path": "fayl.xlsx", "to": "lotin yoki kirill", "out_path": "natija fayli (ixtiyoriy)"},
    targets=_convert_default_target,
)
def excel_convert(ctx, path: str, to: Literal["lotin", "kirill"], out_path: str | None = None) -> ToolResult:
    import openpyxl

    src = resolve_path(path, ctx.workspace, write=False)
    if not src.is_file():
        return ToolResult(False, f"Fayl topilmadi: {path}")
    out = resolve_path(out_path, ctx.workspace, write=True) if out_path else _default_out(src, to)
    resolve_path(str(out), ctx.workspace, write=True)
    wb = openpyxl.load_workbook(src)
    n = 0
    # varaq nomlari ataylab o'girilmaydi: ='Varaq'!A1 kabi formulalar buzilmasin
    for sh in wb.worksheets:
        for row in sh.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and not cell.value.startswith("="):
                    cell.value = convert(cell.value, to)
                    n += 1
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    name = rel(out, ctx.workspace)
    return ToolResult(
        True, f"Oʻgirildi ({to}): {name} — {n} ta katak (varaq nomlari formulalar uchun oʻzgartirilmadi)", files=[name]
    )
