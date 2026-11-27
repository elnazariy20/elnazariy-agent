import openpyxl
import pytest
from docx import Document

from elnazariy.tools import uzbek
from elnazariy.tools.registry import Registry, ToolContext, collect_tools
from elnazariy.tools.uzbek import normalize_uz, to_cyrillic, to_latin


@pytest.mark.parametrize("cyr, lat", [
    ("Ўзбекистон Республикаси", "Oʻzbekiston Respublikasi"),
    ("цирк", "sirk"),
    ("концерт", "konsert"),
    ("милиция", "militsiya"),
    ("ер", "yer"),
    ("поезд", "poyezd"),
    ("маъно", "maʼno"),
    ("Ғалаба", "Gʻalaba"),
    ("ҳаёт", "hayot"),
    ("Юлдуз", "Yulduz"),
    ("яхши", "yaxshi"),
    ("ШАҲАР", "SHAHAR"),
    ("Шаҳар", "Shahar"),
    ("ЎЗБЕКИСТОН", "OʻZBEKISTON"),
    ("қўшиқ", "qoʻshiq"),
    ("Эшик", "Eshik"),
    ("2026 йил, 24-ноябр.", "2026 yil, 24-noyabr."),
])
def test_cyrillic_to_latin(cyr, lat):
    assert to_latin(cyr) == lat


@pytest.mark.parametrize("lat, cyr", [
    ("shahar", "шаҳар"),
    ("Oʻzbekiston", "Ўзбекистон"),
    ("o'zbek g'isht", "ўзбек ғишт"),
    ("yer", "ер"),
    ("eshik", "эшик"),
    ("maʼno", "маъно"),
    ("Choy", "Чой"),
    ("SHAHAR", "ШАҲАР"),
    ("yaxshi", "яхши"),
    ("qoʻshiq", "қўшиқ"),
])
def test_latin_to_cyrillic(lat, cyr):
    assert to_cyrillic(lat) == cyr


@pytest.mark.parametrize("text, expected", [
    ("Salom! Men sizga yordam bera olaman va fayllar bilan ishlayman.", True),
    ("Natija: **x = 2** va **x = 3**.\n```python\nprint('hello world, this is code')\n```", True),
    ("Görüntülerin yüklenmesi için bir sorun var. Lütfen sayfayı yenileyin.", False),
    ("Hello! I am an assistant and I can help you with your files today.", False),
    ("Привет, я помощник и могу помочь вам с файлами сегодня.", False),
    ("| Viloyat | Summa |\n|---|---|\n| Toshkent | 130 |", True),
    ("42", True),
])
def test_looks_uzbek(text, expected):
    from elnazariy.tools.uzbek import looks_uzbek

    assert looks_uzbek(text) is expected


def test_normalize_apostrophes():
    assert normalize_uz("o'quvchi g'oya O‘zbek g`alla") == "oʻquvchi gʻoya Oʻzbek gʻalla"
    assert normalize_uz("ma'no va san'at") == "maʼno va sanʼat"


def test_normalize_skips_code():
    text = "o'qish:\n```python\nprint('salom')\nx = 'o'\n```\nva `a='b'` g'oya"
    out = normalize_uz(text)
    assert "print('salom')" in out and "x = 'o'" in out and "`a='b'`" in out
    assert out.startswith("oʻqish") and out.endswith("gʻoya")


def test_normalize_keeps_quotes_not_between_letters():
    assert normalize_uz("'salom' dedi") == "'salom' dedi"


# ---------- asboblar ----------

@pytest.fixture
def ws(tmp_path):
    w = tmp_path / "ish"
    w.mkdir()
    return w


@pytest.fixture
def call(settings, ws):
    reg = Registry()
    for fn in collect_tools(uzbek):
        reg.add(fn)
    settings.auto_approve = True

    async def approve(n, s):
        return True

    async def emit(e):
        pass

    ctx = ToolContext(settings=settings, workspace=ws, session_id="s", approve=approve, emit=emit)

    async def _call(name, **args):
        return await reg.call(name, args, ctx)

    return _call


async def test_uz_convert_tool(call):
    r = await call("uz_convert", text="Тошкент шаҳри", to="lotin")
    assert r.ok and r.output == "Toshkent shahri"
    r = await call("uz_convert", text="Toshkent", to="kirill")
    assert r.output == "Тошкент"


async def test_word_convert_keeps_formatting_and_original(call, ws):
    d = Document()
    p = d.add_paragraph("Ҳурматли ")
    b = p.add_run("Ўзбекистон")
    b.bold = True
    p.add_run(" фуқаролари")
    d.add_table(rows=1, cols=1).cell(0, 0).text = "Ер юзи"
    d.save(ws / "eski.docx")
    r = await call("word_convert", path="eski.docx", to="lotin")
    assert r.ok and r.files == ["eski_lotin.docx"]
    d2 = Document(ws / "eski_lotin.docx")
    assert d2.paragraphs[0].text == "Hurmatli Oʻzbekiston fuqarolari"
    assert [r.text for r in d2.paragraphs[0].runs if r.bold] == ["Oʻzbekiston"]
    assert d2.tables[0].cell(0, 0).text == "Yer yuzi"
    assert Document(ws / "eski.docx").paragraphs[0].text.startswith("Ҳурматли")  # asl fayl o'zgarmagan


async def test_word_convert_word_initial_across_runs(call, ws):
    d = Document()
    p = d.add_paragraph()
    p.add_run("Бу ")
    p.add_run("ер")  # yangi run, lekin so'z boshi — "yer"
    d.save(ws / "r.docx")
    await call("word_convert", path="r.docx", to="lotin")
    assert Document(ws / "r_lotin.docx").paragraphs[0].text == "Bu yer"


async def test_excel_convert_does_not_break_cross_sheet_formulas(call, ws):
    wb = openpyxl.Workbook()
    wb.active.title = "Маълумот"
    wb.active["A1"] = 7
    other = wb.create_sheet("Ҳисобот")
    other["A1"] = "='Маълумот'!A1"
    wb.save(ws / "f.xlsx")
    await call("excel_convert", path="f.xlsx", to="lotin")
    wb2 = openpyxl.load_workbook(ws / "f_lotin.xlsx")
    ref = wb2.worksheets[1]["A1"].value
    sheet_in_formula = ref.split("!")[0].strip("='")
    assert sheet_in_formula in wb2.sheetnames  # formula hali ham mavjud varaqqa ishora qiladi


async def test_excel_convert(call, ws):
    wb = openpyxl.Workbook()
    wb.active.append(["Вилоят", 5, "=A1"])
    wb.active.append(["Самарқанд", None, "ok"])
    wb.save(ws / "v.xlsx")
    r = await call("excel_convert", path="v.xlsx", to="lotin", out_path="v2.xlsx")
    assert r.ok
    sh = openpyxl.load_workbook(ws / "v2.xlsx").active
    assert sh["A1"].value == "Viloyat" and sh["B1"].value == 5 and sh["C1"].value == "=A1"
    assert sh["A2"].value == "Samarqand"
