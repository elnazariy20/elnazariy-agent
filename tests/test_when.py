from datetime import datetime

import pytest

from elnazariy.agent.when import parse_when

NOW = datetime(2026, 11, 25, 14, 0)  # chorshanba


def d(y, mo, day, h=0, mi=0):
    return datetime(y, mo, day, h, mi)


CASES = [
    ("ertaga soat 9 da", d(2026, 11, 26, 9)),
    ("ertaga soat 9da", d(2026, 11, 26, 9)),
    ("эртага соат 9 да", d(2026, 11, 26, 9)),
    ("Эртага соат 9да", d(2026, 11, 26, 9)),
    ("30 daqiqadan keyin", d(2026, 11, 25, 14, 30)),
    ("30 дақиқадан кейин", d(2026, 11, 25, 14, 30)),
    ("2 soatdan keyin", d(2026, 11, 25, 16)),
    ("1 haftadan keyin", d(2026, 12, 2, 9)),  # kun/hafta birligi, vaqtsiz -> 09:00
    ("yarim soatdan keyin", d(2026, 11, 25, 14, 30)),
    ("soat 10 da", d(2026, 11, 26, 10)),  # oʻtib ketgan bugungi vaqt -> ertaga
    ("soat 16 da", d(2026, 11, 25, 16)),
    ("kechqurun 7 da", d(2026, 11, 25, 19)),
    ("tushdan keyin 3 da", d(2026, 11, 25, 15)),
    ("ertaga ertalab 8 da", d(2026, 11, 26, 8)),
    ("dushanba 14:30", d(2026, 11, 30, 14, 30)),
    ("dushanba soat 14.30", d(2026, 11, 30, 14, 30)),
    ("kelasi dushanba", d(2026, 11, 30, 9)),
    ("kelasi juma", d(2026, 12, 4, 9)),
    ("25-dekabr", d(2026, 12, 25, 9)),
    ("25 dekabr soat 18:15", d(2026, 12, 25, 18, 15)),
    ("25.12", d(2026, 12, 25, 9)),
    ("2026-12-01", d(2026, 12, 1, 9)),
    ("indinga", d(2026, 11, 27, 9)),
    ("bugun soat 15:45", d(2026, 11, 25, 15, 45)),
    ("ertaga", d(2026, 11, 26, 9)),
    ("3 kundan keyin soat 10 da", d(2026, 11, 28, 10)),
    ("2 kundan keyin ertalab 8da", d(2026, 11, 27, 8)),
    ("3 kundan keyin", d(2026, 11, 28, 9)),
    ("1 haftadan song soat 15 da", d(2026, 12, 2, 15)),
    ("1.5 soatdan keyin", d(2026, 11, 25, 15, 30)),
    ("1,5 soatdan keyin", d(2026, 11, 25, 15, 30)),
    ("30 daqiqadan so'ng", d(2026, 11, 25, 14, 30)),
    ("30 daqiqadan soʻng", d(2026, 11, 25, 14, 30)),
    ("yarim soatdan song", d(2026, 11, 25, 14, 30)),
    ("chorshanba soat 10", d(2026, 12, 2, 10)),  # bugun, vaqti oʻtgan -> keyingi hafta
]


@pytest.mark.parametrize("text,expected", CASES)
def test_parse_when(text, expected):
    assert parse_when(text, NOW) == expected


@pytest.mark.parametrize("apos", ["'", "ʻ", "ʼ", "‘", "’", "`"])
def test_past_words_with_apostrophe_variants_return_none(apos):
    assert parse_when(f"o{apos}tgan yili", NOW) is None
    assert parse_when(f"О{apos}tgan hafta dushanba", NOW) is None
    assert parse_when("ўтган йили", NOW) is None


@pytest.mark.parametrize("text", ["", "salom", "kecha soat 9", "2020-01-01", "bugun soat 10", "soat 25 da",
                                  "ertaga soat 9:75", "31.02 soat 9"])
def test_parse_when_none(text):
    assert parse_when(text, NOW) is None


@pytest.mark.parametrize("text,expected", [
    ("ikki yarim soatdan keyin", d(2026, 11, 25, 16, 30)),
    ("2 yarim soatdan keyin", d(2026, 11, 25, 16, 30)),
    ("bir yarim soatdan keyin", d(2026, 11, 25, 15, 30)),
    ("ertaga soat 9 da eslat", d(2026, 11, 26, 9)),
    ("soat 03:00", d(2026, 11, 26, 3)),
])
def test_parse_when_fixes(text, expected):
    assert parse_when(text, NOW) == expected


@pytest.mark.parametrize("text", ["ertaga tushlikda", "ertaga abetdan keyin", "soat 3 da", "ertaga soat 5 da",
                                  "dushanba bayramda"])
def test_parse_when_ambiguous_or_unknown_returns_none(text):
    assert parse_when(text, NOW) is None
