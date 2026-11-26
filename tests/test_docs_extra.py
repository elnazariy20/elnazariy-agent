"""PPTX yozish va PDF eksport."""

import pytest
from pptx import Presentation
from pypdf import PdfReader

from elnazariy.tools import docs_extra
from elnazariy.tools.registry import ToolContext


@pytest.fixture
def ctx(settings, tmp_path):
    async def approve(name, summary):
        return True

    return ToolContext(settings=settings, workspace=tmp_path, session_id="s", approve=approve, emit=None)


def _pdf_text(p):
    return "\n".join(pg.extract_text() or "" for pg in PdfReader(str(p)).pages)


def test_pptx_roundtrip(ctx):
    slides = [{"title": "Kirish"}, {"title": "Asosiy", "bullets": ["bir", "ikki"], "notes": "izoh"},
              {"title": "Xulosa", "bullets": ["tamom"]}]
    res = docs_extra.pptx_write(ctx, "t.pptx", slides)
    assert res.ok, res.output
    prs = Presentation(str(ctx.workspace / "t.pptx"))
    assert len(prs.slides) == 3
    assert [s.shapes.title.text for s in prs.slides] == ["Kirish", "Asosiy", "Xulosa"]
    assert prs.slide_width * 9 == prs.slide_height * 16


def test_pptx_outside_workspace_rejected(ctx, tmp_path_factory):
    out = tmp_path_factory.mktemp("o") / "x.pptx"
    with pytest.raises(PermissionError):
        docs_extra.pptx_write(ctx, str(out), [{"title": "a"}])


def test_pdf_from_docx_contains_uzbek(ctx):
    from docx import Document

    d = Document()
    d.add_heading("Oʻzbekiston", 1)
    d.add_paragraph("Gʻoya va matn.")
    d.add_paragraph("element", style="List Bullet")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text = "A"
    t.cell(1, 1).text = "B"
    d.save(str(ctx.workspace / "a.docx"))
    res = docs_extra.pdf_export(ctx, "a.docx")
    assert res.ok, res.output
    assert "Oʻzbekiston" in _pdf_text(ctx.workspace / "a.pdf")


def test_pdf_from_xlsx(ctx):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["Ism", "Son"])
    ws.append(["Ali", 5])
    wb.save(str(ctx.workspace / "b.xlsx"))
    res = docs_extra.pdf_export(ctx, "b.xlsx", "out.pdf")
    assert res.ok, res.output
    assert "Ali" in _pdf_text(ctx.workspace / "out.pdf")


def test_pdf_from_md(ctx):
    (ctx.workspace / "n.md").write_text("# Sarlavha\n\nmatn **qalin**\n\n- bir\n- ikki\n", encoding="utf-8")
    res = docs_extra.pdf_export(ctx, "n.md")
    assert res.ok, res.output
    assert "Sarlavha" in _pdf_text(ctx.workspace / "n.pdf")


def test_pdf_unsupported(ctx):
    (ctx.workspace / "x.bin").write_bytes(b"1")
    assert not docs_extra.pdf_export(ctx, "x.bin").ok
