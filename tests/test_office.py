import datetime as dt

import openpyxl
import pytest
from docx import Document

from elnazariy.tools import data, office
from elnazariy.tools.registry import Registry, ToolContext, collect_tools


@pytest.fixture
def ws(tmp_path):
    w = tmp_path / "ish"
    w.mkdir()
    return w


@pytest.fixture
def call(settings, ws):
    reg = Registry()
    for mod in (office, data):
        for fn in collect_tools(mod):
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


# ---------- Excel ----------

async def test_excel_write_10k_rows_roundtrip(call, ws):
    rows = [["id", "ism", "summa"]] + [[i, f"Mijoz {i}", i * 1.5] for i in range(10_000)]
    r = await call("excel_write", path="katta.xlsx", sheet="Maʼlumot", data=rows)
    assert r.ok, r.output
    assert r.files == ["katta.xlsx"]
    wb = openpyxl.load_workbook(ws / "katta.xlsx")
    sh = wb["Maʼlumot"]
    assert sh.max_row == 10_001
    assert sh["C10001"].value == 9999 * 1.5
    assert sh["A1"].font.bold
    assert sh.freeze_panes == "A2"
    assert sh.auto_filter.ref == "A1:C10001"


async def test_excel_types(call, ws):
    rows = [["kod", "son", "sana", "foiz", "matn"], ["007", "1234.5", "2026-11-24", "12", "oʻzbek ш"]]
    await call("excel_write", path="t.xlsx", sheet="S", data=rows)
    sh = openpyxl.load_workbook(ws / "t.xlsx")["S"]
    assert sh["A2"].value == "007"  # boshidagi nol saqlanadi
    assert sh["B2"].value == 1234.5
    assert sh["C2"].value == dt.datetime(2026, 11, 24)
    assert sh["D2"].value == 12
    assert sh["E2"].value == "oʻzbek ш"


async def test_excel_formulas_and_widths(call, ws):
    rows = [["narx", "soni", "jami"], [10, 3, None], [5, 4, None]]
    r = await call(
        "excel_write", path="f.xlsx", sheet="S", data=rows,
        formulas={"C2": "=A2*B2", "C3": "=A3*B3", "C4": "=SUM(C2:C3)"}, col_widths={"A": 20},
    )
    assert r.ok
    sh = openpyxl.load_workbook(ws / "f.xlsx")["S"]
    assert sh["C4"].value == "=SUM(C2:C3)"
    assert sh.column_dimensions["A"].width == 20


async def test_excel_write_into_existing_keeps_other_sheets(call, ws):
    await call("excel_write", path="m.xlsx", sheet="Bir", data=[["a"], [1]])
    await call("excel_write", path="m.xlsx", sheet="Ikki", data=[["b"], [2]])
    wb = openpyxl.load_workbook(ws / "m.xlsx")
    assert wb.sheetnames == ["Bir", "Ikki"]


async def test_excel_bad_formula_rejected(call):
    r = await call("excel_write", path="x.xlsx", sheet="S", data=[["a"]], formulas={"A2": "SUM(A1)"})
    assert not r.ok and "=" in r.output


async def test_excel_read(call, ws):
    wb = openpyxl.Workbook()
    sh = wb.active
    sh.title = "Natija"
    sh.append(["ism", "ball"])
    sh.append(["Ali", 90])
    sh["C2"] = "=B2*2"
    wb.create_sheet("Boshqa")
    wb.save(ws / "r.xlsx")
    r = await call("excel_read", path="r.xlsx")
    assert r.ok
    assert "Natija" in r.output and "Boshqa" in r.output
    assert "Ali" in r.output and "90" in r.output
    assert "=B2*2" in r.output
    r2 = await call("excel_read", path="r.xlsx", range="A2:B2")
    assert "Ali" in r2.output and "ism" not in r2.output


async def test_data_export_xlsx_is_styled(call, ws):
    (ws / "s.csv").write_text("r,s\nA,1\n", encoding="utf-8")
    await call("data_export", sql="SELECT * FROM 's.csv'", out_path="o.xlsx")
    sh = openpyxl.load_workbook(ws / "o.xlsx").active
    assert sh["A1"].font.bold and sh.freeze_panes == "A2"


# ---------- Word ----------

BLOCKS = [
    {"type": "heading", "text": "Yillik hisobot", "level": 0},
    {"type": "heading", "text": "1. Kirish", "level": 1},
    {"type": "paragraph", "text": "Bu hisobot oʻzbek tilida. Ўзбекча ҳам бор.", "align": "justify"},
    {"type": "paragraph", "text": "Muhim xulosa", "bold": True},
    {"type": "bullets", "items": ["birinchi", "ikkinchi"]},
    {"type": "numbered", "items": ["qadam bir", "qadam ikki"]},
    {"type": "table", "rows": [["Viloyat", "Summa"], ["Toshkent", "150"], ["Samarqand", "90"]], "header": True},
    {"type": "page_break"},
    {"type": "heading", "text": "2. Xulosa", "level": 1},
]


async def test_word_write_and_read(call, ws):
    r = await call("word_write", path="hisobot/h.docx", blocks=BLOCKS)
    assert r.ok, r.output
    assert r.files == ["hisobot/h.docx"]
    r = await call("word_read", path="hisobot/h.docx")
    out = r.output
    assert "# 1. Kirish" in out and "Ўзбекча ҳам бор" in out
    assert "- birinchi" in out and "1. qadam bir" in out
    assert "| Viloyat | Summa |" in out and "| Toshkent | 150 |" in out
    # tartib saqlanadi: jadval xulosadan oldin
    assert out.index("Toshkent") < out.index("2. Xulosa")


async def test_word_default_font_uzbek_standard(call, ws):
    await call("word_write", path="f.docx", blocks=[{"type": "paragraph", "text": "a"}])
    st = Document(ws / "f.docx").styles["Normal"]
    assert st.font.name == "Times New Roman" and st.font.size.pt == 14
    assert st.paragraph_format.line_spacing == 1.5


async def test_word_append(call, ws):
    await call("word_write", path="a.docx", blocks=[{"type": "paragraph", "text": "birinchi"}])
    await call("word_write", path="a.docx", blocks=[{"type": "paragraph", "text": "ikkinchi"}], append=True)
    texts = [p.text for p in Document(ws / "a.docx").paragraphs]
    assert "birinchi" in texts and "ikkinchi" in texts


async def test_word_bad_block(call):
    r = await call("word_write", path="b.docx", blocks=[{"type": "yoq"}])
    assert not r.ok and "yoq" in r.output


async def test_word_edit_across_runs_keeps_bold(call, ws):
    d = Document()
    p = d.add_paragraph("Hurmatli ")
    b = p.add_run("Ali Va")
    b.bold = True
    p.add_run("liyev, salom")
    d.add_table(rows=1, cols=1).cell(0, 0).text = "Ali Valiyev jadvalda"
    d.save(ws / "e.docx")
    r = await call("word_edit", path="e.docx", old="Ali Valiyev", new="Vali Aliyev")
    assert r.ok and "2" in r.output
    d2 = Document(ws / "e.docx")
    para = d2.paragraphs[0]
    assert para.text == "Hurmatli Vali Aliyev, salom"
    bold_text = "".join(r.text for r in para.runs if r.bold)
    assert bold_text == "Vali Aliyev"
    assert d2.tables[0].cell(0, 0).text == "Vali Aliyev jadvalda"


async def test_word_edit_not_found(call, ws):
    Document().save(ws / "n.docx")
    r = await call("word_edit", path="n.docx", old="yoq", new="x")
    assert not r.ok and "topilmadi" in r.output


async def test_word_write_promotes_bold_first_paragraph_to_title(call, ws):
    # eval: model sarlavhani {type:paragraph,bold:true} qilib yozardi — Word'da sarlavha (Heading) bo'lmasdi
    from docx import Document

    blocks = [{"type": "paragraph", "text": "Sotuv hisoboti", "bold": True},
              {"type": "table", "rows": [["A", "B"], ["x", 1]], "header": True},
              {"type": "paragraph", "text": "Xulosa: hammasi yaxshi."}]
    r = await call("word_write", path="h.docx", blocks=blocks)
    assert r.ok, r.output
    paras = Document(str(ws / "h.docx")).paragraphs
    assert paras[0].text == "Sotuv hisoboti" and paras[0].style.name.lower().startswith(("heading", "title"))
    assert not paras[-1].style.name.lower().startswith("heading")


async def test_word_write_keeps_explicit_headings_and_append(call, ws):
    from docx import Document

    r = await call("word_write", path="h.docx", blocks=[{"type": "heading", "text": "Bosh", "level": 1},
                                                         {"type": "paragraph", "text": "Oddiy", "bold": True}])
    assert r.ok
    r = await call("word_write", path="h.docx", append=True, blocks=[{"type": "paragraph", "text": "Qoʻshimcha"}])
    styles = [p.style.name.lower() for p in Document(str(ws / "h.docx")).paragraphs]
    assert styles[1] == styles[2] and not styles[1].startswith("heading")


async def test_excel_write_rejects_formula_pointing_at_text(call, ws):
    # eval: model "Familiya" ustunini qo'shib, =C2*12 ni Lavozim (matn) ustuniga qaratdi → Excel'da #VALUE!
    data = [["Ism", "Familiya", "Lavozim", "Oylik", "Yillik"],
            ["Ali", "Valiyev", "Dasturchi", 5000000, "=C2*12"]]
    r = await call("excel_write", path="m.xlsx", sheet="Maosh", data=data)
    assert not r.ok
    assert "C2" in r.output and "Dasturchi" in r.output


async def test_excel_write_rejects_sum_over_text_range(call, ws):
    data = [["Ism", "Oylik"], ["Ali", 5], ["Vali", 6]]
    r = await call("excel_write", path="m.xlsx", sheet="S", data=data, formulas={"B4": "=SUM(A2:A3)"})
    assert not r.ok and "A2:A3" in r.output


async def test_excel_write_accepts_correct_and_text_formulas(call, ws):
    data = [["Ism", "Familiya", "Oylik", "Yillik", "Toʻliq ism"],
            ["Ali", "Valiyev", 5000000, "=C2*12", '=A2&" "&B2'],
            ["Vali", "Aliyev", 6000000, "=C3*12", "=CONCATENATE(A3,B3)"]]
    r = await call("excel_write", path="m.xlsx", sheet="Maosh", data=data,
                   formulas={"C4": "=SUM(C2:C3)", "D4": "=ROUND(AVERAGE(D2:D3),0)", "E4": "=LOG10(C2)"})
    assert r.ok, r.output


async def test_excel_write_reports_data_rows_without_header(call, ws):
    # model 9 ta xodim + sarlavha yozib, "(10 qator)" ni ko'rib 10 ta yozdim deb o'ylardi
    data = [["Ism", "Oylik"]] + [[f"X{i}", 100 + i] for i in range(9)]
    r = await call("excel_write", path="m.xlsx", sheet="S", data=data)
    assert r.ok and "sarlavha + 9 ta maʼlumot qatori" in r.output
    r = await call("excel_write", path="n.xlsx", sheet="S", data=data, header_style=False)
    assert "10 ta maʼlumot qatori" in r.output


async def test_formula_check_handles_huge_range_fast_and_adds_no_cells(call, ws):
    import time

    import openpyxl

    data = [["Ism", "Oylik"], ["Ali", 5], ["Vali", 6]]
    t = time.time()
    r = await call("excel_write", path="m.xlsx", sheet="S", data=data, formulas={"C1": "=SUM(A1:XFD1048576)"})
    assert time.time() - t < 3
    assert r.ok, r.output
    sh = openpyxl.load_workbook(ws / "m.xlsx").active
    assert sh.max_row == 3 and sh.max_column == 3


# ---------- Excel append ----------

async def test_excel_append_keeps_existing_rows(call, ws):
    first = [["id", "ism"]] + [[i, f"Mijoz {i}"] for i in range(1, 5)]
    await call("excel_write", path="a.xlsx", sheet="S", data=first)
    r = await call("excel_write", path="a.xlsx", sheet="S", data=[[5, "Mijoz 5"], [6, "Mijoz 6"], [7, "Mijoz 7"]], append=True)
    assert r.ok, r.output
    assert "+3 ta maʼlumot qatori" in r.output and "jami 7" in r.output
    sh = openpyxl.load_workbook(ws / "a.xlsx")["S"]
    assert sh.max_row == 8
    assert [[c.value for c in row] for row in sh.iter_rows(min_row=1, max_row=5)] == first
    assert sh["B8"].value == "Mijoz 7"


async def test_excel_append_skips_repeated_header(call, ws):
    await call("excel_write", path="b.xlsx", sheet="S", data=[["id", "ism"], [1, "a"]])
    r = await call("excel_write", path="b.xlsx", sheet="S", data=[["id", "ism"], [2, "b"], [3, "c"]], append=True)
    assert r.ok, r.output
    sh = openpyxl.load_workbook(ws / "b.xlsx")["S"]
    assert sh.max_row == 4
    assert [sh.cell(i, 1).value for i in range(1, 5)] == ["id", 1, 2, 3]
    assert "+2 ta maʼlumot qatori" in r.output


async def test_excel_append_to_missing_file_creates_it(call, ws):
    r = await call("excel_write", path="yangi.xlsx", sheet="S", data=[["id", "ism"], [1, "a"]], append=True)
    assert r.ok, r.output
    sh = openpyxl.load_workbook(ws / "yangi.xlsx")["S"]
    assert sh.max_row == 2 and sh["A1"].font.bold and sh["B2"].value == "a"


async def test_excel_append_checks_formulas_in_new_rows(call, ws):
    await call("excel_write", path="c.xlsx", sheet="S", data=[["ism", "son"], ["a", 1]])
    r = await call("excel_write", path="c.xlsx", sheet="S", data=[["b", 2]], append=True, formulas={"C3": "=A3*2"})
    assert not r.ok and "Formula xatosi" in r.output
    assert openpyxl.load_workbook(ws / "c.xlsx")["S"].max_row == 2


async def test_excel_append_to_missing_file_via_append_flag(call, ws):
    r = await call("excel_write", path="m.xlsx", sheet="S", data=[["id"], [1], [2]], append=True)
    assert r.ok, r.output
    sh = openpyxl.load_workbook(ws / "m.xlsx")["S"]
    assert sh.max_row == 3 and sh["A1"].value == "id"


async def test_excel_append_keeps_widths_other_sheets_formats(call, ws):
    await call("excel_write", path="w.xlsx", sheet="Boshqa", data=[["x"], [1]])
    await call("excel_write", path="w.xlsx", sheet="S", data=[["ism", "sana"], ["Juda uzun ism qiymati bu yerda", "2026-11-24"]])
    before = openpyxl.load_workbook(ws / "w.xlsx")["S"]
    wA, fmt = before.column_dimensions["A"].width, before["B2"].number_format
    assert wA > 20
    r = await call("excel_write", path="w.xlsx", sheet="S", data=[["q", "2026-11-25"]], append=True)
    assert r.ok, r.output
    wb = openpyxl.load_workbook(ws / "w.xlsx")
    sh = wb["S"]
    assert sh.column_dimensions["A"].width >= wA
    assert sh["B2"].number_format == fmt and sh["A1"].font.bold
    assert "Boshqa" in wb.sheetnames and wb["Boshqa"]["A2"].value == 1
