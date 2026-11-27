"""Saboqlar xotirasi — agent oʻz xatolaridan oʻrganadi (vazn emas, kontekst orqali).

Qachon yoziladi: navbatda harness tuzatishi (VERIFY, REPRODUCE ...) ishlab, oxirida kod muvaffaqiyatli
ishlagan boʻlsa — yoki evals/self_improve.py muvaffaqiyatsiz eval holatini tahlil qilganda.
Matn — oldindan yozilgan shablon (4B model yozgan saboqlar shovqinli boʻladi).
Qidiruv — kalit soʻzlar boʻyicha (embedding emas: 4 GB videokartada model almashinib sekinlashardi).
Fayl: <home>/lessons.jsonl
"""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
import time
from pathlib import Path

from elnazariy.tools.uzbek import normalize_uz

MAX_ROWS = 40
HEADER = "Oldingi xatolardan saboq (shu turdagi vazifada eʼtibor ber):"
LESSON_TEXT = {
    "verify": "Kod yozgach, uni albatta ishga tushirib (run_tests/run_command) natijani tekshir, keyin «tayyor» de.",
    "verify_failed": "Ishga tushirishda xato chiqsa — tuzat va qayta ishga tushir; xato qolsa rostini ayt.",
    "reproduce": "Foydalanuvchi «xato beryapti» desa — avval dasturni ishga tushirib xato matnini koʻr, "
                 "keyin faqat oʻsha sababni minimal tuzat (butun faylni qayta yozma).",
    "read_before_write": "Mavjud faylni oʻzgartirishdan oldin read_file bilan oʻqi; foydalanuvchi faylini "
                         "oʻz sinov matning bilan almashtirma.",
    "no_deps": "Internet yoʻq — yangi kutubxona (flask, requests ...) qoʻshma, standart kutubxona bilan yoz.",
    "empty_values": "Matnni soʻzlarga boʻlishda split() ni argumentsiz ishlat; natijada boʻsh qiymat chiqsa — bu bag.",
    "missing_file": "Dastur yoʻq faylni (sozlama.json kabi) oʻqisa — foydalanuvchidan soʻramay, kerakli "
                    "faylni toʻgʻri tuzilma bilan oʻzing yarat yoki kodga xavfsiz standart qiymat qoʻsh.",
}
_STOP = {"va", "bilan", "uchun", "ni", "da", "ga", "dan", "bu", "shu", "u", "men", "menga", "qil", "qilib",
         "ber", "bering", "kerak", "ham", "yoki", "the", "a", "an", "to", "of"}
_WORD = re.compile(r"[\wʻʼ']+", re.UNICODE)
_EXT = re.compile(r"\.(py|js|ts|ps1|bat|sh|txt|json|csv|xlsx|docx|md)\b", re.IGNORECASE)


def _path(home: Path) -> Path:
    return Path(home) / "lessons.jsonl"


def keywords(text: str, limit: int = 6) -> list[str]:
    t = normalize_uz(text or "").lower()
    exts = [f".{m.lower()}" for m in _EXT.findall(t)]
    words = [w for w in _WORD.findall(_EXT.sub(" ", t)) if len(w) > 2 and w not in _STOP and not w.isdigit()]
    out: list[str] = []
    for w in exts + words:
        if w not in out:
            out.append(w)
    return out[: limit + len(exts)]


def load(home: Path) -> list[dict]:
    p = _path(home)
    if not p.exists():
        return []
    rows = []
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for line in lines:
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        # buzilgan qator saboqlarni butunlay oʻchirib qoʻymasin (Opus review)
        if isinstance(r, dict) and isinstance(r.get("text"), str) and isinstance(r.get("keys", []), list):
            rows.append(r)
    return rows


def _save(home: Path, rows: list[dict]) -> None:
    p = _path(home)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="lessons.", suffix=".tmp", dir=p.parent)  # har yozuvchiga alohida
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    for i in range(5):  # Windows: boshqa jarayon faylni ochib turgan boʻlsa replace PermissionError beradi
        try:
            os.replace(tmp, p)
            return
        except PermissionError:
            time.sleep(0.05 * (i + 1))
    os.unlink(tmp)


def add(home: Path, kind: str, keys: list[str], source: str = "loop", text: str | None = None) -> dict:
    """Saboq qoʻshadi; shu turdagi oʻxshash (kalitlari yarmidan koʻp mos) saboq boʻlsa — birlashtiradi."""
    text = text or LESSON_TEXT[kind]
    rows = load(home)
    keys = [k for k in dict.fromkeys(keys) if k]
    for r in rows:
        if r.get("kind") != kind:
            continue
        common = set(r.get("keys", [])) & set(keys)
        if keys and len(common) * 2 >= min(len(keys), len(r.get("keys", [])) or 1):
            r["keys"] = list(dict.fromkeys(r.get("keys", []) + keys))[:24]
            r["hits"] = int(r.get("hits", 1)) + 1
            r["ts"] = time.time()
            _save(home, rows)
            return r
    row = {"kind": kind, "keys": keys, "text": text, "hits": 1, "source": source, "ts": time.time()}
    rows.append(row)
    if len(rows) > MAX_ROWS:
        rows.sort(key=lambda r: (int(r.get("hits", 1)), float(r.get("ts", 0))), reverse=True)
        rows = rows[:MAX_ROWS]
    _save(home, rows)
    return row


def remove(home: Path, row: dict) -> None:
    rows = [r for r in load(home) if not (r.get("kind") == row.get("kind") and r.get("ts") == row.get("ts"))]
    _save(home, rows)


def relevant(home: Path, query: str, k: int = 2, max_chars: int = 500) -> str:
    """Soʻrovga eng mos k ta saboq (kontekst xabari uchun). Mos kelmasa — boʻsh satr."""
    q = set(keywords(query, limit=12))
    if not q:
        return ""
    scored = []
    for r in load(home):
        common = q & set(r.get("keys", []))
        overlap = len(common)
        # bitta umumiy soz yetmaydi: kamida 2 ta yoki bir xil fayl kengaytmasi (.py)
        if overlap >= 2 or any(k.startswith(".") for k in common):
            scored.append((overlap * math.log(1 + int(r.get("hits", 1))) + overlap, r))
    scored.sort(key=lambda x: x[0], reverse=True)
    lines, seen, size = [], set(), len(HEADER)
    for _, r in scored:
        if r.get("text") in seen:
            continue
        line = f"- {r['text']}"
        if size + len(line) + 1 > max_chars or len(lines) >= k:
            break
        lines.append(line)
        seen.add(r["text"])
        size += len(line) + 1
    return HEADER + "\n" + "\n".join(lines) if lines else ""


def record_turn(home: Path, user_text: str, kinds: list[str]) -> None:
    keys = keywords(user_text)
    for kind in kinds:
        if kind in LESSON_TEXT:
            add(home, kind, keys, source="loop")
