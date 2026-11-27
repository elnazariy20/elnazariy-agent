"""PPTX yozish va PDF eksport (Word oʻrnatilmagan boʻlsa ham): python-pptx + reportlab."""

from __future__ import annotations

import re
from pathlib import Path
from xml.sax.saxutils import escape

from elnazariy.tools.paths import rel, resolve_path
from elnazariy.tools.registry import ToolResult, tool

FONT_DIR = Path(r"C:\Windows\Fonts")
XLSX_ROWS = 2000
MARGIN_CM = 2


@tool("pptx_write", "PPTX yozadi; slayd: title, bullets, image, notes.",
      risk="write")
def pptx_write(ctx, path: str, slides: list[dict]) -> ToolResult:
    from pptx import Presentation
    from pptx.util import Emu, Inches

    out = resolve_path(path, ctx.workspace, write=True)
    if not slides:
        return ToolResult(False, "Slaydlar roʻyxati boʻsh")
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)
    for n, s in enumerate(slides):
        if not isinstance(s, dict) or not str(s.get("title", "")).strip():
            return ToolResult(False, f"{n + 1}-slaydda title yoʻq")
        bullets = [str(b) for b in (s.get("bullets") or [])]
        layout = prs.slide_layouts[0 if n == 0 and not bullets else 1 if bullets else 5]
        sl = prs.slides.add_slide(layout)
        sl.shapes.title.text = str(s["title"])
        sl.shapes.title.left, sl.shapes.title.width = Inches(0.9), Inches(11.5)
        if bullets:
            body = sl.placeholders[1]
            body.left, body.width = Inches(0.9), Inches(11.5)
            tf = body.text_frame
            tf.text = bullets[0]
            for b in bullets[1:]:
                tf.add_paragraph().text = b
        if n == 0 and not bullets:
            sub = sl.placeholders[1]
            sub._element.getparent().remove(sub._element)  # boʻsh taglavha qoldirilmaydi
        if s.get("image"):
            img = resolve_path(str(s["image"]), ctx.workspace, write=False)
            if not img.is_file():
                return ToolResult(False, f"{n + 1}-slayd rasmi topilmadi: {s['image']}")
            left = Inches(8.4) if bullets else Inches(2.2)
            sl.shapes.add_picture(str(img), left, Inches(1.9), height=Inches(4.8) if not bullets else None,
                                  width=Inches(4.4) if bullets else None)
        if s.get("notes"):
            sl.notes_slide.notes_text_frame.text = str(s["notes"])
    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out))
    back = Presentation(str(out))
    titles = sum(1 for sl in back.slides if sl.shapes.title is not None and sl.shapes.title.text.strip())
    if titles != len(slides):
        return ToolResult(False, f"Tekshiruv muvaffaqiyatsiz: {len(slides)} slayddan {titles} tasida sarlavha bor")
    return ToolResult(True, f"PPTX yozildi: {rel(out, ctx.workspace)} ({len(slides)} slayd, sarlavhalar tekshirildi)")


# ---------- PDF ----------

def _register_fonts() -> tuple[str, str]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    reg, bold = FONT_DIR / "arial.ttf", FONT_DIR / "arialbd.ttf"
    if not reg.is_file() or not bold.is_file():
        raise FileNotFoundError(f"Shrift topilmadi: {reg} / {bold}")
    if "ElnArial" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("ElnArial", str(reg)))
        pdfmetrics.registerFont(TTFont("ElnArial-Bold", str(bold)))
        pdfmetrics.registerFontFamily("ElnArial", normal="ElnArial", bold="ElnArial-Bold",
                                      italic="ElnArial", boldItalic="ElnArial-Bold")
    return "ElnArial", "ElnArial-Bold"


def _inline_md(text: str) -> str:
    t = escape(text)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    return re.sub(r"`(.+?)`", r"\1", t)


def _styles(font: str, bold: str):
    from reportlab.lib.styles import ParagraphStyle

    body = ParagraphStyle("b", fontName=font, fontSize=10.5, leading=14, spaceAfter=6)
    heads = {n: ParagraphStyle(f"h{n}", parent=body, fontName=bold, fontSize=s, leading=s + 4, spaceBefore=8,
                               spaceAfter=6) for n, s in ((1, 20), (2, 16), (3, 13))}
    return body, heads


def _table(rows: list[list[str]], body_style, bold: str):
    from reportlab.lib import colors
    from reportlab.platypus import Paragraph, Table, TableStyle

    cell = body_style.clone("c", fontSize=9, leading=11, spaceAfter=0)
    data = [[Paragraph(escape(str(c)), cell) for c in r] for r in rows if r]
    if not data:
        return None
    t = Table(data, repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8E8E8"))]))
    return t


def _docx_flow(src: Path, body, heads, bold):
    from docx import Document
    from docx.table import Table as DTable
    from docx.text.paragraph import Paragraph as DPara
    from reportlab.platypus import ListFlowable, ListItem, Paragraph

    doc = Document(str(src))
    flow, first, bullets = [], None, []

    def flush():
        if bullets:
            flow.append(ListFlowable([ListItem(Paragraph(_inline_md(b), body)) for b in bullets], bulletType="bullet",
                                     bulletFontName=body.fontName))
            bullets.clear()

    for el in doc.element.body.iterchildren():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = DPara(el, doc)
            text, style = p.text.strip(), (p.style.name if p.style is not None else "")
            if not text:
                continue
            if style.startswith("List"):
                bullets.append(text)
                continue
            flush()
            m = re.match(r"(Heading|Title)\s*(\d?)", style)
            if m:
                lvl = min(int(m.group(2) or 1), 3)
                flow.append(Paragraph(escape(text), heads[lvl]))
                first = first or text
            else:
                flow.append(Paragraph(escape(text), body))
                first = first or text
        elif tag == "tbl":
            flush()
            t = _table([[c.text for c in r.cells] for r in DTable(el, doc).rows], body, bold)
            if t is not None:
                flow.append(t)
    flush()
    return flow, first


def _xlsx_flow(src: Path, body, heads, bold):
    from openpyxl import load_workbook
    from reportlab.platypus import Paragraph, Spacer

    wb = load_workbook(str(src), read_only=True, data_only=True)
    flow, first = [], None
    for ws in wb.worksheets:
        rows = []
        for r in ws.iter_rows(values_only=True):
            rows.append(["" if c is None else str(c) for c in r])
            if len(rows) >= XLSX_ROWS:
                break
        rows = [r for r in rows if any(r)]
        if not rows:
            continue
        flow.append(Paragraph(escape(ws.title), heads[2]))
        first = first or ws.title
        t = _table(rows, body, bold)
        if t is not None:
            flow.append(t)
        flow.append(Spacer(1, 12))
    wb.close()
    return flow, first


def _text_flow(src: Path, body, heads, markdown: bool):
    from reportlab.platypus import ListFlowable, ListItem, Paragraph

    flow, first, bullets = [], None, []

    def flush():
        if bullets:
            flow.append(ListFlowable([ListItem(Paragraph(_inline_md(b), body)) for b in bullets], bulletType="bullet",
                                     bulletFontName=body.fontName))
            bullets.clear()

    for line in src.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s:
            flush()
            continue
        if markdown:
            h = re.match(r"(#{1,6})\s+(.*)", s)
            if h:
                flush()
                flow.append(Paragraph(_inline_md(h.group(2)), heads[min(len(h.group(1)), 3)]))
                first = first or h.group(2).strip()
                continue
            b = re.match(r"[-*+]\s+(.*)", s)
            if b:
                bullets.append(b.group(1))
                continue
        flush()
        flow.append(Paragraph(_inline_md(s) if markdown else escape(s), body))
        first = first or s
    flush()
    return flow, first


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s)


def _pdf_default_target(kw: dict) -> list[str]:
    return [str(Path(kw["path"]).with_suffix(".pdf"))] if kw.get("path") and not kw.get("out_path") else []


@tool("pdf_export", "docx/xlsx/md/txt → PDF.", risk="write", targets=_pdf_default_target)
def pdf_export(ctx, path: str, out_path: str | None = None) -> ToolResult:
    from pypdf import PdfReader
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import cm
    from reportlab.platypus import SimpleDocTemplate

    src = resolve_path(path, ctx.workspace, write=False)
    if not src.is_file():
        return ToolResult(False, f"Fayl topilmadi: {path}")
    ext = src.suffix.lower()
    if ext not in (".docx", ".xlsx", ".md", ".txt"):
        return ToolResult(False, f"{ext or 'bu tur'} qoʻllanmaydi (docx, xlsx, md, txt)")
    out = resolve_path(out_path or str(src.with_suffix(".pdf")), ctx.workspace, write=True)
    try:
        font, bold = _register_fonts()
    except FileNotFoundError as e:
        return ToolResult(False, str(e))
    body, heads = _styles(font, bold)
    try:
        if ext == ".docx":
            flow, first = _docx_flow(src, body, heads, bold)
        elif ext == ".xlsx":
            flow, first = _xlsx_flow(src, body, heads, bold)
        else:
            flow, first = _text_flow(src, body, heads, ext == ".md")
    except Exception as e:  # noqa: BLE001 — buzuq fayl turli istisno beradi
        return ToolResult(False, f"{src.name} ni oʻqib boʻlmadi: {e}")
    if not flow:
        return ToolResult(False, f"{src.name} boʻsh — PDF yaratilmadi")
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        SimpleDocTemplate(str(out), pagesize=A4, leftMargin=MARGIN_CM * cm, rightMargin=MARGIN_CM * cm,
                          topMargin=MARGIN_CM * cm, bottomMargin=MARGIN_CM * cm, title=src.stem).build(flow)
    except Exception as e:  # noqa: BLE001 — reportlab LayoutError va boshqalar
        out.unlink(missing_ok=True)
        return ToolResult(False, f"PDF qurib boʻlmadi: {type(e).__name__}: {str(e)[:200]}")
    text = "\n".join((pg.extract_text() or "") for pg in PdfReader(str(out)).pages)
    if first and _norm(first)[:30] not in _norm(text):
        return ToolResult(False, f"Tekshiruv muvaffaqiyatsiz: PDF matnida «{first[:40]}» topilmadi")
    return ToolResult(True, f"PDF yaratildi: {rel(out, ctx.workspace)} (matn tekshirildi)")
