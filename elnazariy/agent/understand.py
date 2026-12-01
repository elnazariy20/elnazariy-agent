"""Foydalanuvchi so'rovini tushunish: og'zaki yozuv va imlo xatolarini tuzatilgan "ma'no" ga aylantiradi.

Nega kerak: 4B model "egzeda" (Excel'da), "moish" (maosh), "pydonda" (Python'da) ni tushunmay, yo'q narsani
qidirib ketardi ("Egzeda kompaniyasi", "PyDota" — 2026-11-25 haqiqiy suhbatlar). Asl matn o'zgarmaydi —
modelga tuzatilgan matn, qavsda asl yozuv beriladi; lug'at faqat aniq og'zaki shakllarni tuzatadi.
"""

from __future__ import annotations

import re

# o'zak (kichik harf) → to'g'ri shakl. Qo'shimchalar (da, dan, ni, ...) saqlanadi.
_STEMS: dict[str, str] = {
    # Excel
    "egzel": "Excel", "egze": "Excel", "ekzel": "Excel", "eksel": "Excel", "exel": "Excel", "excel": "Excel",
    "xel": "Excel", "ext": "Excel",
    # Word / Python
    "vord": "Word", "pydon": "Python", "payton": "Python", "piton": "Python", "pyton": "Python",
    # so'zlar
    "moish": "maosh", "moyish": "maosh", "mosh": "maosh",
    "hodim": "xodim", "haodim": "xodim", "hosim": "xodim",
    "tahminiy": "taxminiy", "tahminan": "taxminan",
    "kampyuter": "kompyuter", "kampyutir": "kompyuter", "kompyutir": "kompyuter",
    "fayil": "fayl",
}
_PROPER = {"Excel", "Word", "Python"}  # qo'shimcha apostrof bilan: Excel'da
# o'zakdan keyin kelishi mumkin bo'lgan qo'shimchalar (uzunlari birinchi)
_SUFFIXES = sorted({
    "", "da", "dan", "ga", "ni", "ning", "dagi", "lar", "larni", "larga", "larning", "lardan", "larda",
    "im", "imni", "ing", "ingiz", "ingizni", "i", "ini", "ta", "eda", "deb",
    "lari", "larini", "imiz",
}, key=len, reverse=True)
# faqat qo'shimcha bilan tanilganlar (yolg'iz "ext", "xel", "mosh" boshqa so'z bo'lishi mumkin)
_NEEDS_SUFFIX = {"ext", "xel", "mosh", "excel"}
# butun so'z almashtirishlari
_WORDS: dict[str, str] = {
    "liboy": "istalgan", "lyuboy": "istalgan", "lyuboi": "istalgan",
    "uchuch": "uchish", "yozibbber": "yozib ber", "yozibber": "yozib ber", "yozip": "yozib",
    "qilip": "qilib", "ochip": "ochib", "korip": "koʻrib", "kelip": "kelib", "berip": "berib",
    "yillikva": "yillik va", "oylikva": "oylik va",
}

_TOKEN = re.compile(r"`[^`]*`|[A-Za-z]:\\\S*|\S+[\\/]\S*|[A-Za-zʻʼ']+")


def _fix_word(word: str) -> str | None:
    low = word.lower()
    if low in _WORDS:
        return _WORDS[low]
    for stem, good in _STEMS.items():
        if not low.startswith(stem):
            continue
        rest = low[len(stem):]
        if rest not in _SUFFIXES or (stem in _NEEDS_SUFFIX and not rest):
            continue
        if stem == "excel" and not rest:  # to'g'ri yozilgan
            return None
        if stem in ("egze",) and rest == "":  # "egze" yolg'iz — noaniq
            continue
        if rest == "eda":  # "egzeda" → Excel'da
            rest = "da"
        if good in _PROPER:
            out = good + ("'" + rest if rest else "")
        else:
            out = good + rest
        return None if out == word else out
    return None


def normalize_request(text: str) -> str | None:
    """Tuzatilgan matnni qaytaradi; hech narsa o'zgarmasa None. Kod (`...`) va yo'llar tegilmaydi."""
    changed = False

    def repl(m: re.Match) -> str:
        nonlocal changed
        tok = m.group(0)
        if tok.startswith("`") or "\\" in tok or "/" in tok or ":" in tok:
            return tok
        fixed = _fix_word(tok)
        if fixed is None:
            return tok
        changed = True
        return fixed

    out = _TOKEN.sub(repl, text)
    # "yangi papka och" — og'zaki "yarat" (eval: model papkani Explorer'da ochmoqchi bo'lib, hech narsa yaratmadi)
    out2 = _NEW_OPEN.sub(lambda m: m.group(1) + _CREATE[m.group(2).lower()], out)
    return out2 if (changed or out2 != out) else None


_NEW_OPEN = re.compile(r"(\byangi\s+(?:papka|fayl|jadval|hujjat)\w*\s+)(och(?:ib|ip|gin|ing|ingiz)?)\b", re.IGNORECASE)
_CREATE = {"och": "yarat", "ochib": "yaratib", "ochip": "yaratib", "ochgin": "yarat", "oching": "yarating",
           "ochingiz": "yarating"}


_DESKTOP = re.compile(r"\bish\s*stol", re.IGNORECASE)
_MOVE = re.compile(r"\bk[oō]?[ʻʼ'‘’`´]?chir", re.IGNORECASE)
_COPY = re.compile(r"nusxa", re.IGNORECASE)
_NAMED = re.compile(r"«?([^\s«»\"',.]+)»?\s+(?:degan|nomli)\b", re.IGNORECASE)


def annotate(text: str) -> str:
    """Model uchun xabar: tuzatilgan matn BIRINCHI, keyin aniq ko'rsatmalar, oxirida asl yozuv.

    Eval (2026-11-25): asl matn birinchi bo'lganda kichik model "moish" ni fayl nomiga ko'chirardi;
    "ish stolida" desa ham nisbiy yo'lga yozardi; "elnazar degan papka" ni "el-nazar" qilib buzardi."""
    from elnazariy.tools.paths import desktop_dir

    fixed = normalize_request(text)
    hints = []
    if _DESKTOP.search(text):
        hints.append(f"Ish stoli yoʻli: {desktop_dir()} — yaratiladigan narsa aynan shu papka ichida boʻlsin "
                     "(toʻliq yoʻl bilan)")
    if _MOVE.search(text) and not _COPY.search(text):
        hints.append("Fayllarni KOʻCHIRISH kerak (Move-Item), nusxa emas: asl joyida qolmasin; "
                     "oxirida asl joyda qolmaganini tekshir")
    names = [n for n in _NAMED.findall(fixed or text) if n.lower() not in ("shu", "bu", "u")]
    if names:
        hints.append("Nom harfma-harf aynan shunday boʻlsin: " + ", ".join(f"«{n}»" for n in names))
    out = fixed or text
    for h in hints:
        out += f"\n[{h}]"
    if fixed is not None:
        out += f"\n\n[Foydalanuvchining asl yozuvi (imlo xatolari bilan): {text}]"
    return out
