"""TTS uchun matn tayyorlash: markdown/kodni olib tashlash, kirill → lotin, raqamlarni so'z bilan yozish."""

from __future__ import annotations

import re

from elnazariy.tools.uzbek import to_latin

_ONES = ["nol", "bir", "ikki", "uch", "toʻrt", "besh", "olti", "yetti", "sakkiz", "toʻqqiz"]
_TENS = ["", "oʻn", "yigirma", "oʻttiz", "qirq", "ellik", "oltmish", "yetmish", "sakson", "toʻqson"]
_BIG = [(10**9, "milliard"), (10**6, "million"), (1000, "ming")]


def _under_thousand(n: int) -> list[str]:
    out = []
    if n >= 100:
        out += [_ONES[n // 100], "yuz"]
        n %= 100
    if n >= 10:
        out.append(_TENS[n // 10])
        n %= 10
    if n:
        out.append(_ONES[n])
    return out


def number_words(n: int) -> str:
    """Butun sonni o'zbekcha so'z bilan yozadi (0 … 999 milliard)."""
    if n == 0:
        return _ONES[0]
    if n < 0:
        return "minus " + number_words(-n)
    words = []
    for value, name in _BIG:
        if n >= value:
            words += _under_thousand(n // value) + [name]
            n %= value
    words += _under_thousand(n)
    return " ".join(words)


def _num(m: re.Match) -> str:
    whole, frac = m.group(1), m.group(2)
    whole = whole.replace(" ", "")
    if len(whole) > 12:
        return " ".join(_ONES[int(d)] for d in whole)
    text = number_words(int(whole))
    if frac:
        text += " butun " + (number_words(int(frac)) if len(frac) <= 3 else " ".join(_ONES[int(d)] for d in frac))
    return text


def prepare_for_speech(markdown: str) -> str:
    t = markdown
    t = re.sub(r"```.*?```", " ", t, flags=re.DOTALL)           # kod bloklari o'qilmaydi
    t = re.sub(r"`[^`\n]*`", " ", t)                      # ichki kod
    t = re.sub(r"\$\$.*?\$\$", " ", t, flags=re.DOTALL)        # formulalar
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)           # rasm
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)        # havola → matni
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.MULTILINE)   # sarlavha belgisi
    t = re.sub(r"^\s*[-*+]\s+", "", t, flags=re.MULTILINE)        # ro'yxat belgisi
    t = re.sub(r"^\s*\|?[-:| ]+\|?\s*$", " ", t, flags=re.MULTILINE)  # jadval chizig'i
    t = t.replace("|", ", ")
    t = re.sub(r"[*_~>#]+", "", t)
    t = to_latin(t)
    t = re.sub(r"(\d[\d ]*\d|\d)(?:[.,](\d+))?", _num, t)
    t = re.sub(r"%", " foiz", t)
    t = re.sub(r"\s*\n\s*", ". ", t)
    t = re.sub(r"(\.\s*){2,}", ". ", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" .")
    return t
