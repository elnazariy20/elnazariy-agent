"""Deterministik oʻzbekcha vaqt grammatikasi: «ertaga soat 9 da», «30 daqiqadan keyin», «dushanba 14:30»...

Model vaqtni oʻzi hisoblamaydi — matn shu yerda aniq sanaga aylanadi (yoki None)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from elnazariy.agent.prompt import WEEKDAYS
from elnazariy.tools.uzbek import _APOS, to_latin

MONTHS = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentyabr", "oktyabr",
          "noyabr", "dekabr"]
DEFAULT_HOUR = 9
_UNITS = {"daqiqa": "minutes", "minut": "minutes", "soat": "hours", "kun": "days", "hafta": "weeks"}
_NUM_WORDS = {"bir": 1, "ikki": 2, "uch": 3, "tort": 4, "besh": 5, "olti": 6, "yetti": 7, "sakkiz": 8,
              "toqqiz": 9, "on": 10}
# kun qismi -> (qidiruv, standart soat)
_PERIODS = [("tushdan keyin", "pm", 15), ("kechqurun", "pm", 19), ("kechasi", "night", 23),
            ("tunda", "night", 23), ("ertalab", "am", 8), ("kunduzi", "noon", 13)]
_PAST = re.compile(r"\botgan\b|\bkecha\b|\bilgari\b")
_PERIOD_RE = "|".join(re.escape(p[0]) for p in _PERIODS)
# tushunilgan soʻzlardan tashqari qolishi mumkin boʻlgan oddiy soʻzlar; boshqa har qanday soʻz -> noaniq (None)
_FILLER = {"da", "dan", "ga", "soat", "kuni", "kun", "hafta", "keyin", "song", "kelasi", "bu", "shu", "eslat",
           "eslatib", "eslatma", "menga", "iltimos", "kerak", "boʻlsin", "bolsin", "va", "yoki"}
_KNOWN_PREFIXES = ("bugun", "ertaga", "indin", *WEEKDAYS)
_PERIOD_WORDS = {w for p in _PERIODS for w in p[0].split()}


def _normalize(text: str) -> str:
    s = to_latin(text).lower()
    s = re.sub("[" + _APOS + "]", "", s)  # oʻ/gʻ/tutuq/apostrof variantlari: otgan
    s = re.sub(r"(\d)(da|dan|ga)\b", r"\1 \2", s)  # soat 9da -> soat 9 da
    return " ".join(s.split())


def _take(pattern: str, s: str):
    """Birinchi moslikni topadi va matndan olib tashlaydi: (match | None, qolgan matn)."""
    m = re.search(pattern, s)
    if not m:
        return None, s
    return m, (s[:m.start()] + " " + s[m.end():])


def _hour(h: int, period: str | None) -> int:
    if period in ("pm",) and h < 12:
        return h + 12
    if period == "night":
        return 0 if h == 12 else (h + 12 if 6 <= h < 12 else h)
    if period == "noon" and h < 7:
        return h + 12
    return h


def _unknown_words(s: str) -> bool:
    for tok in re.findall(r"[^\W\d_]\w*|[\d:.,-]+", s):
        if re.fullmatch(r"[\d:.,-]+", tok) or tok in _FILLER or tok in _PERIOD_WORDS:
            continue
        if tok.startswith(_KNOWN_PREFIXES) or tok.startswith(tuple(MONTHS)):
            continue
        return True
    return False


def parse_when(text: str, now: datetime) -> datetime | None:
    s = _normalize(text)
    s0 = s
    if not s or _PAST.search(s):
        return None

    # ---- nisbiy: «30 daqiqadan keyin», «yarim soatdan keyin»
    mh = re.search(r"\b(\d+|" + "|".join(_NUM_WORDS) + r") yarim soat(?:dan)? (?:keyin|song)\b", s)
    if mh:  # «ikki yarim soatdan keyin» = 2.5 soat (yarim soat = 30 daqiqa emas)
        n = _NUM_WORDS[mh.group(1)] if mh.group(1) in _NUM_WORDS else int(mh.group(1))
        return (now + timedelta(minutes=n * 60 + 30)).replace(second=0, microsecond=0)
    if re.search(r"\byarim soat(?:dan)? (?:keyin|song)\b", s):
        return (now + timedelta(minutes=30)).replace(second=0, microsecond=0)
    m, s2 = _take(r"\b(\d+(?:[.,]\d+)?|" + "|".join(_NUM_WORDS) + r") ?(daqiqa|minut|soat|kun|hafta)(?:dan)? "
                  r"(?:keyin|song)\b", s)
    day = None  # aniq sana (date) yoki None
    explicit_date = False
    relative_day = False
    if m:
        num = m.group(1)
        n = _NUM_WORDS[num] if num in _NUM_WORDS else float(num.replace(",", "."))
        delta = timedelta(**{_UNITS[m.group(2)]: n})
        if m.group(2) in ("kun", "hafta"):
            day, relative_day, s = (now + delta).date(), True, s2  # vaqt keyingi qadamlarda (aytilmasa 09:00)
        else:
            return (now + delta).replace(second=0, microsecond=0)
    # ---- sana
    m, s = _take(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", s)
    if m:
        try:
            day = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date()
        except ValueError:
            return None
        explicit_date = True
    if day is None:
        m, s = _take(r"\b(\d{1,2}) ?-? ?(" + "|".join(MONTHS) + r")\w*", s)
        if m:
            try:
                day = datetime(now.year, MONTHS.index(m.group(2)) + 1, int(m.group(1))).date()
            except ValueError:
                return None
            explicit_date = True

    # ---- vaqt: soat H[:MM], H:MM
    hour = minute = None
    m, s = _take(r"\bsoat (\d{1,2})(?:[:.](\d{2}))?(?!\d)", s)
    if not m:
        m, s = _take(r"(?<![\d.:])(\d{1,2}):(\d{2})(?![\d:])", s)
    if m:
        hour, minute = int(m.group(1)), int(m.group(2) or 0)
    if day is None:  # 25.11 — sana; ikkinchi son 12 dan katta boʻlsa (14.30) — vaqt
        m, s = _take(r"(?<![\d.])(\d{1,2})\.(\d{1,2})(?![\d.])", s)
        if m and 1 <= int(m.group(2)) <= 12:
            try:
                day = datetime(now.year, int(m.group(2)), int(m.group(1))).date()
            except ValueError:
                return None
            explicit_date = True
        elif m and hour is None:
            hour, minute = int(m.group(1)), int(m.group(2))
    p = re.search(r"\b(" + _PERIOD_RE + r")\b", s)
    period = next(x for x in _PERIODS if x[0] == p.group(1)) if p else None
    default_hour = False
    if hour is None:
        m = re.search(r"\b(?:" + _PERIOD_RE + r") (\d{1,2})\b", s) or re.search(r"\b(\d{1,2}) da\b", s)
        if m:
            hour, minute = int(m.group(1)), 0
        elif period:
            hour, minute, default_hour = period[2], 0, True
    if period and hour is not None and not default_hour:
        hour = _hour(hour, period[1])
    if hour is not None and (hour > 23 or minute > 59):
        return None
    if hour is not None and not default_hour and period is None and 1 <= hour <= 6 and not re.search(r"\b0\d:", s0):
        return None  # «soat 3 da» — kechasimi, kunduzimi? aniqlashtirish kerak
    if _unknown_words(s):
        return None  # «ertaga tushlikda» — tushunilmagan soʻz: 09:00 deb taxmin qilinmaydi

    # ---- kun soʻzlari / hafta kuni
    for word, delta in (("bugun", 0), ("ertaga", 1), ("indin", 2)):
        if day is None and re.search(r"\b" + word, s):
            day, relative_day = (now + timedelta(days=delta)).date(), True
            break
    wd = next((i for i, w in enumerate(WEEKDAYS) if re.search(r"\b" + w, s)), None)
    nxt = re.search(r"\bkelasi\b", s) is not None
    if day is None and wd is not None:
        monday = now.date() - timedelta(days=now.weekday())
        if nxt:
            day = monday + timedelta(days=7 + wd)
        else:
            day = now.date() + timedelta(days=(wd - now.weekday()) % 7)
            relative_day = True
    elif day is None and nxt and re.search(r"\bhafta\b", s):
        day = (now + timedelta(days=7)).date()

    if day is None and hour is None:
        return None
    if hour is None:
        hour, minute = DEFAULT_HOUR, 0

    if day is None:  # kun aytilmagan: oʻtib ketgan vaqt -> ertaga
        due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return due if due > now else due + timedelta(days=1)
    due = datetime(day.year, day.month, day.day, hour, minute)
    if due <= now:
        if explicit_date or (relative_day and wd is None):
            return None  # oʻtmishdagi aniq sana / bugungi oʻtgan vaqt
        if wd is not None:
            due += timedelta(days=7)  # bugun shu hafta kuni, vaqti oʻtgan -> keyingi hafta
    return due


def format_due(due: datetime) -> str:
    return f"{due:%Y-%m-%d} ({WEEKDAYS[due.weekday()]}) {due:%H:%M}"
