"""Word (.docx) va Excel (.xlsx) asboblari — formatlashni saqlagan holda, yozgandan keyin qayta tekshirib."""

from __future__ import annotations

import builtins  # excel_read dagi `range` parametri ichki range ni to'sadi
import datetime as dt
import math
import re
from pathlib import Path

from elnazariy.tools.paths import rel, resolve_path
from elnazariy.tools.registry import ToolResult, tool

READ_ROWS, READ_COLS = 50, 26
_INT = re.compile(r"^-?(0|[1-9]\d{0,14})$")
_FLOAT = re.compile(r"^-?(0|[1-9]\d*)\.\d+$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_UZ_DATE = re.compile(r"^\d{2}\.\d{2}\.\d{4}$")


# ======================= Excel =======================

def to_cell_value(v):
    """Matnni to'g'ri turga o'giradi: raqam, sana. '007' kabi kodlar matn bo'lib qoladi."""
    if isinstance(v, float) and math.isnan(v):
        return None
    if hasattr(v, "to_pydatetime"):  # pandas Timestamp
        return v.to_pydatetime()
    if not isinstance(v, str):
        return v
    s = v.strip()
    if _INT.match(s):
        return int(s)
    if _FLOAT.match(s):
        return float(s)
    try:
        if _ISO_DATE.match(s):
            return dt.datetime.strptime(s, "%Y-%m-%d")
        if _UZ_DATE.match(s):
            return dt.datetime.strptime(s, "%d.%m.%Y")
    except ValueError:
        pass
    return v


def _style_sheet(sh, rows: list[list], r0: int, c0: int, header: bool, widths: dict | None):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    ncols = max((len(r) for r in rows), default=0)
    if header and rows:
        fill = PatternFill("solid", fgColor="DDEBF7")
        for j in range(ncols):
            cell = sh.cell(row=r0, column=c0 + j)
            cell.font = Font(bold=True)
            cell.fill = fill
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        sh.freeze_panes = sh.cell(row=r0 + 1, column=c0).coordinate
        last = sh.cell(row=r0 + len(rows) - 1, column=c0 + ncols - 1).coordinate
        sh.auto_filter.ref = f"{sh.cell(row=r0, column=c0).coordinate}:{last}"
    for j in range(ncols):
        letter = get_column_letter(c0 + j)
        longest = max((len(str(r[j])) for r in rows[:1000] if j < len(r) and r[j] is not None), default=8)
        sh.column_dimensions[letter].width = min(60, max(8, longest + 2))
    for letter, w in (widths or {}).items():
        sh.column_dimensions[letter.upper()].width = float(w)


# Formula tekshiruvi: faqat sonli formulalar (arifmetika va SUM/AVERAGE...) — matn formulalari (&, CONCATENATE)
# tekshirilmaydi. Eval: model ustun qo'shib, =C2*12 ni matn ustuniga qaratgan (Excel'da #VALUE!).
_REF = re.compile(r"(?<![A-Za-z0-9_$])\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?(?![A-Za-z0-9_(])")
_FUNC = re.compile(r"([A-Z][A-Z0-9.]*)\(")
_NUMERIC_FUNCS = {"SUM", "AVERAGE", "MIN", "MAX", "PRODUCT", "ROUND", "ROUNDUP", "ROUNDDOWN", "ABS", "INT",
                  "SQRT", "POWER", "LOG10", "LN", "EXP", "MEDIAN"}


def _is_text(v) -> bool:
    return isinstance(v, str) and v.strip() != "" and not v.startswith("=")


def _formula_problems(sh) -> list[str]:
    from openpyxl.utils.cell import column_index_from_string

    out = []
    for row in sh.iter_rows():
        for c in row:
            f = c.value
            if not (isinstance(f, str) and f.startswith("=")):
                continue
            body = f[1:].upper()
            if '"' in body or "&" in body or set(_FUNC.findall(body)) - _NUMERIC_FUNCS:
                continue  # matnli yoki noma'lum funksiya — semantikasini bilmaymiz
            for m in _REF.finditer(body):
                c1, r1, c2, r2 = m.groups()
                # Faqat varaqning to'ldirilgan chegarasi ichida o'qiladi: =SUM(A1:XFD1048576) milliardlab katak
                # yaratib, xotirani tugatardi; sh.cell()/sh[...] chegaradan tashqarida yangi katak qo'shadi.
                ra, ca = int(r1), column_index_from_string(c1)
                rb, cb = (ra, ca) if c2 is None else (int(r2), column_index_from_string(c2))
                ra, rb, ca, cb = min(ra, rb), min(max(ra, rb), sh.max_row), min(ca, cb), min(max(ca, cb), sh.max_column)
                if ra > rb or ca > cb:
                    continue
                cells = [v for row_vals in sh.iter_rows(min_row=ra, max_row=rb, min_col=ca, max_col=cb, values_only=True)
                         for v in row_vals]
                if c2 is None:
                    if cells and _is_text(cells[0]):
                        out.append(f"{c.coordinate}: {f} — {c1}{r1} da son emas, matn bor ({cells[0]!r})")
                    continue
                filled = [v for v in cells if v not in (None, "")]
                if filled and all(_is_text(v) for v in filled):
                    out.append(f"{c.coordinate}: {f} — {c1}{r1}:{c2}{r2} oraligʻida son yoʻq, faqat matn "
                               f"({filled[0]!r}…)")
    return out


def _write_rows(sh, rows: list[list], r0: int, c0: int) -> list[list]:
    written = []
    for i, row in enumerate(rows):
        out = []
        for j, v in enumerate(row):
            val = to_cell_value(v)
            out.append(val)
            if val is None:
                continue
            cell = sh.cell(row=r0 + i, column=c0 + j, value=val)
            if isinstance(val, dt.datetime):
                cell.number_format = "DD.MM.YYYY" if val.time() == dt.time() else "DD.MM.YYYY HH:MM"
        written.append(out)
    return written


def _open_or_new(path: Path):
    import openpyxl

    if path.exists():
        return openpyxl.load_workbook(path)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    return wb


def _fresh_sheet(wb, name: str):
    if name in wb.sheetnames:
        idx = wb.sheetnames.index(name)
        wb.remove(wb[name])
        return wb.create_sheet(name, idx)
    return wb.create_sheet(name)


def write_dataframe_xlsx(df, path: Path, sheet: str = "Natija") -> None:
    rows = [list(map(str, df.columns))] + df.astype(object).where(df.notna(), None).values.tolist()
    wb = _open_or_new(path)
    sh = _fresh_sheet(wb, sheet[:31])
    _write_rows(sh, rows, 1, 1)
    _style_sheet(sh, rows, 1, 1, True, None)
    wb.save(path)


@tool(
    "excel_write",
    "Excel varagʻiga QOʻLDA tuzilgan kichik jadval yozadi. Fayl yoki SQL natijasini Excel'ga chiqarish uchun BU ASBOBNI "
    "EMAS, data_export ni ishlat (raqamlarni qoʻlda koʻchirsang xato boʻladi). "
    "Fayl boʻlmasa yaratadi, boshqa varaqlar saqlanadi, shu varaq qayta yoziladi. "
    "Mavjud varaqqa QOʻSHISH ('yana N ta qoʻsh'): append=true va faqat YANGI qatorlarni ber — eski qatorlar yoʻqolmaydi. "
    "Raqam va sanalar (2026-11-24 yoki 24.11.2026) avtomatik turga oʻgiriladi. Sarlavha qatori qalin, "
    "qotirilgan va filtrli. formulas: {\"D2\": \"=B2*C2\"}. Yozilgandan keyin fayl qayta tekshiriladi.",
    risk="write",
    params={
        "path": "fayl.xlsx",
        "sheet": "varaq nomi",
        "data": "qatorlar roʻyxati: [[sarlavha1, sarlavha2], [qiymat, qiymat], ...]",
        "start": "boshlangʻich katak, masalan A1",
        "header_style": "birinchi qator sarlavhami",
        "formulas": "katak: formula lugʻati",
        "col_widths": "ustun: kenglik lugʻati",
        "append": "true: varaq oxiriga yangi qatorlar qoʻshadi (formula katagi qator raqamini oʻzing ber)",
    },
)
def excel_write(
    ctx,
    path: str,
    sheet: str,
    data: list[list],
    start: str = "A1",
    header_style: bool = True,
    formulas: dict | None = None,
    col_widths: dict | None = None,
    append: bool = False,
) -> ToolResult:
    import openpyxl
    from openpyxl.utils.cell import coordinate_from_string, column_index_from_string

    p = resolve_path(path, ctx.workspace, write=True)
    if p.suffix.lower() not in (".xlsx", ".xlsm"):
        return ToolResult(False, "Fayl kengaytmasi .xlsx boʻlishi kerak")
    if not isinstance(data, list) or any(not isinstance(r, list) for r in data):
        return ToolResult(False, "data qatorlar roʻyxati boʻlishi kerak: [[...], [...]]")
    for cell, f in (formulas or {}).items():
        if not str(f).startswith("="):
            return ToolResult(False, f"Formula '=' bilan boshlanishi kerak: {cell}: {f}")
    col_letter, r0 = coordinate_from_string(start.upper())
    c0 = column_index_from_string(col_letter)

    wb = _open_or_new(p)
    skipped_header = False
    if append and sheet[:31] in wb.sheetnames:
        sh = wb[sheet[:31]]
        if sh.max_row > 1 or sh.cell(1, c0).value is not None:
            r0 = sh.max_row + 1
            if header_style and data:
                existing = [sh.cell(1, c0 + j).value for j in range(len(data[0]))]
                if existing == [to_cell_value(v) for v in data[0]]:
                    data = data[1:]
                    skipped_header = True
            appended = True
        else:
            appended = False
    else:
        sh = wb[sheet[:31]] if append and sheet[:31] in wb.sheetnames else _fresh_sheet(wb, sheet[:31])
        appended = False
    written = _write_rows(sh, data, r0, c0)
    for cell, f in (formulas or {}).items():
        sh[cell.upper()] = f
    problems = _formula_problems(sh)
    if problems:  # saqlamaymiz — model ustun harfini tuzatib qayta yozadi
        return ToolResult(False, "Formula xatosi (fayl saqlanmadi), ustun harflarini tekshirib qayta yoz:\n"
                          + "\n".join(problems[:5]))
    if appended:
        _style_sheet(sh, data, r0, c0, False, col_widths)
        if sh.auto_filter.ref:
            first = sh.auto_filter.ref.split(":")[0]
            last_col = coordinate_from_string(sh.auto_filter.ref.split(":")[1])[0]
            sh.auto_filter.ref = f"{first}:{last_col}{sh.max_row}"
    else:
        _style_sheet(sh, data, r0, c0, header_style, col_widths)
    wb.calculation.fullCalcOnLoad = True  # Excel ochilganda formulalar hisoblanadi
    p.parent.mkdir(parents=True, exist_ok=True)
    wb.save(p)

    # qayta ochib tekshirish
    check = openpyxl.load_workbook(p, read_only=True)[sheet[:31]]
    for i, row in enumerate(check.iter_rows(min_row=r0, max_row=r0 + len(written) - 1, min_col=c0,
                                            max_col=c0 + max((len(r) for r in written), default=1) - 1,
                                            values_only=True)):
        expect = written[i] + [None] * (len(row) - len(written[i]))
        for j, (got, want) in enumerate(zip(row, expect)):
            if (want is not None and got != want) and not (isinstance(want, float) and abs(got - want) < 1e-9):
                return ToolResult(False, f"Tekshiruv xatosi: {i + r0}-qator {j + c0}-ustun: kutilgan {want!r}, yozilgan {got!r}")
    name = rel(p, ctx.workspace)
    if appended:
        total = sh.max_row - (1 if header_style else 0)
        note = ", takroriy sarlavha tashlandi" if skipped_header else ""
        return ToolResult(True, f"Qoʻshildi: {name} › {sheet} (+{len(data)} ta maʼlumot qatori, jami {total}{note})",
                          files=[name])
    extra = f", {len(formulas)} ta formula (Excel ochilganda hisoblanadi)" if formulas else ""
    rows = f"sarlavha + {len(data) - 1} ta maʼlumot qatori" if header_style and data else f"{len(data)} ta maʼlumot qatori"
    return ToolResult(True, f"Yozildi va tekshirildi: {name} › {sheet} ({rows}{extra})", files=[name])


@tool(
    "excel_read",
    "Excel faylini oʻqiydi: varaqlar roʻyxati va jadval (qator raqami + ustun harflari bilan). Formulalar ham koʻrsatiladi. "
    "Katta jadvalni tahlil qilish uchun data_profile/data_query ishlat.",
    risk="read",
    params={"path": "fayl.xlsx", "sheet": "varaq nomi (standart: birinchi)", "range": "katak oraligʻi, masalan A1:F30"},
)
def excel_read(ctx, path: str, sheet: str | None = None, range: str | None = None) -> ToolResult:  # noqa: A002
    import openpyxl
    from openpyxl.utils import get_column_letter, range_boundaries

    p = resolve_path(path, ctx.workspace, write=False)
    if not p.is_file():
        return ToolResult(False, f"Fayl topilmadi: {path}")
    wb_f = openpyxl.load_workbook(p, read_only=True)
    wb_v = openpyxl.load_workbook(p, read_only=True, data_only=True)
    if sheet and sheet not in wb_f.sheetnames:
        return ToolResult(False, f"Varaq topilmadi: {sheet}. Mavjud: {', '.join(wb_f.sheetnames)}")
    name = sheet or wb_f.sheetnames[0]
    sf, sv = wb_f[name], wb_v[name]
    sheets = ", ".join(f"{n} ({wb_f[n].max_row or '?'}×{wb_f[n].max_column or '?'})" for n in wb_f.sheetnames)
    if range:
        min_c, min_r, max_c, max_r = range_boundaries(range.upper())
    else:
        min_c, min_r = 1, 1
        max_r = min(sf.max_row or READ_ROWS, READ_ROWS)
        max_c = min(sf.max_column or READ_COLS, READ_COLS)
    cols = [get_column_letter(c) for c in builtins.range(min_c, max_c + 1)]
    lines = ["| # | " + " | ".join(cols) + " |", "|" + "---|" * (len(cols) + 1)]
    rows_f = sf.iter_rows(min_row=min_r, max_row=max_r, min_col=min_c, max_col=max_c, values_only=True)
    rows_v = sv.iter_rows(min_row=min_r, max_row=max_r, min_col=min_c, max_col=max_c, values_only=True)
    for i, (rf, rv) in enumerate(zip(rows_f, rows_v)):
        cells = []
        for f, v in zip(rf, rv):
            if isinstance(f, str) and f.startswith("="):
                cells.append(f"{f} → {v}" if v is not None else f)
            elif isinstance(v, dt.datetime):
                cells.append(v.strftime("%d.%m.%Y") if v.time() == dt.time() else v.strftime("%d.%m.%Y %H:%M"))
            else:
                cells.append("" if v is None else str(v).replace("|", "/").replace("\n", " "))
        lines.append(f"| {min_r + i} | " + " | ".join(cells) + " |")
    note = ""
    if not range and ((sf.max_row or 0) > READ_ROWS or (sf.max_column or 0) > READ_COLS):
        note = f"\n(faqat birinchi {READ_ROWS} qator / {READ_COLS} ustun koʻrsatildi; range bilan boshqa qismni oʻqi)"
    return ToolResult(True, f"Varaqlar: {sheets}\nVaraq: {name}\n" + "\n".join(lines) + note)


# ======================= Word =======================

ALIGN = {"left": 0, "center": 1, "right": 2, "justify": 3}
BLOCK_TYPES = ("heading", "paragraph", "bullets", "numbered", "table", "image", "page_break")


def _set_font(style, name: str, size: float | None = None, bold: bool | None = None, black: bool = False):
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    style.font.name = name
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rfonts.set(qn(attr), name)
    if size:
        style.font.size = Pt(size)
    if bold is not None:
        style.font.bold = bold
    if black:
        style.font.color.rgb = RGBColor(0, 0, 0)


def _setup_styles(doc, font: str = "Times New Roman", size: float = 14, spacing: float = 1.5):
    normal = doc.styles["Normal"]
    _set_font(normal, font, size)
    normal.paragraph_format.line_spacing = spacing
    for name, sz in (("Title", size + 6), ("Heading 1", size + 2), ("Heading 2", size), ("Heading 3", size)):
        try:
            _set_font(doc.styles[name], font, sz, bold=True, black=True)
        except KeyError:
            pass


def _add_block(doc, block: dict, ctx) -> None:
    from docx.enum.text import WD_BREAK
    from docx.shared import Cm

    t = block.get("type")
    if t not in BLOCK_TYPES:
        raise ValueError(f"nomaʼlum blok turi: {t!r}. Mavjud: {', '.join(BLOCK_TYPES)}")
    if t == "heading":
        doc.add_heading(str(block["text"]), level=int(block.get("level", 1)))
    elif t == "paragraph":
        p = doc.add_paragraph()
        run = p.add_run(str(block.get("text", "")))
        run.bold = bool(block.get("bold")) or None
        run.italic = bool(block.get("italic")) or None
        if block.get("align") in ALIGN:
            p.alignment = ALIGN[block["align"]]
    elif t in ("bullets", "numbered"):
        style = "List Bullet" if t == "bullets" else "List Number"
        for item in block.get("items", []):
            doc.add_paragraph(str(item), style=style)
    elif t == "table":
        rows = block.get("rows") or []
        if not rows:
            raise ValueError("table bloki uchun rows kerak")
        ncols = max(len(r) for r in rows)
        table = doc.add_table(rows=len(rows), cols=ncols)
        table.style = "Table Grid"
        for i, row in enumerate(rows):
            for j in range(ncols):
                cell = table.cell(i, j)
                cell.text = "" if j >= len(row) or row[j] is None else str(row[j])
                if i == 0 and block.get("header", True):
                    for r in cell.paragraphs[0].runs:
                        r.bold = True
    elif t == "image":
        img = resolve_path(block["path"], ctx.workspace, write=False)
        doc.add_picture(str(img), width=Cm(float(block.get("width_cm", 15))))
    elif t == "page_break":
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def _block_texts(blocks: list[dict]) -> list[str]:
    out = []
    for b in blocks:
        if b.get("text"):
            out.append(str(b["text"]))
        out += [str(i) for i in b.get("items", [])]
        out += [str(c) for r in b.get("rows", []) for c in r if c not in (None, "")]
    return out


@tool(
    "word_write",
    "Word hujjat (.docx) yaratadi yoki oxiriga qoʻshadi (append=true). Bloklar: "
    "{type:heading,text,level 0-3}, {type:paragraph,text,bold?,italic?,align?: left|center|right|justify}, "
    "{type:bullets,items}, {type:numbered,items}, {type:table,rows:[[..],[..]],header:true}, "
    "{type:image,path,width_cm}, {type:page_break}. Shrift Times New Roman 14, interval 1.5.",
    risk="write",
    params={"path": "fayl.docx", "blocks": "bloklar roʻyxati", "append": "mavjud hujjat oxiriga qoʻshish"},
)
def word_write(ctx, path: str, blocks: list[dict], append: bool = False) -> ToolResult:
    from docx import Document

    p = resolve_path(path, ctx.workspace, write=True)
    if p.suffix.lower() != ".docx":
        return ToolResult(False, "Fayl kengaytmasi .docx boʻlishi kerak")
    if not isinstance(blocks, list) or not all(isinstance(b, dict) for b in blocks):
        return ToolResult(False, "blocks — obyektlar roʻyxati boʻlishi kerak")
    if append and p.exists():
        doc = Document(str(p))
    else:
        doc = Document()
        _setup_styles(doc)
        blocks = _promote_title(blocks)
    try:
        for b in blocks:
            _add_block(doc, b, ctx)
    except (ValueError, KeyError, TypeError) as e:
        return ToolResult(False, f"Blok xatosi: {e}")
    p.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(p))
    content = _read_docx(p)
    missing = [t for t in _block_texts(blocks) if t not in content]
    if missing:
        return ToolResult(False, f"Tekshiruv xatosi: hujjatda topilmadi: {missing[:3]}")
    name = rel(p, ctx.workspace)
    return ToolResult(True, f"{'Qoʻshildi' if append else 'Yaratildi'} va tekshirildi: {name} ({len(blocks)} blok)", files=[name])


def _promote_title(blocks: list[dict]) -> list[dict]:
    """Yangi hujjatda sarlavha bloki bo'lmasa, birinchi qisqa paragraf — sarlavha (Heading 1).

    Eval: kichik model sarlavhani {type:paragraph,bold:true} qilib yozardi — Word navigatsiyasi va mundarijada
    sarlavha ko'rinmasdi."""
    if not blocks or any(b.get("type") == "heading" for b in blocks):
        return blocks
    first = blocks[0]
    text = str(first.get("text", "")).strip()
    if first.get("type") == "paragraph" and text and len(text) <= 120 and "\n" not in text:
        return [{"type": "heading", "text": text, "level": 1}] + blocks[1:]
    return blocks


def _iter_block_items(doc):
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            yield Paragraph(child, doc)
        elif tag == "tbl":
            yield Table(child, doc)


def _heading_level(style_name: str) -> int | None:
    s = (style_name or "").lower().strip()
    if s in ("title", "название", "sarlavha"):
        return 1
    for prefix in ("heading", "заголовок", "sarlavha"):
        if s.startswith(prefix):
            num = re.findall(r"\d+", s)
            return int(num[0]) if num else 1
    return None


def _read_docx(path: Path) -> str:
    from docx import Document
    from docx.table import Table

    doc = Document(str(path))
    out, num = [], 0
    for item in _iter_block_items(doc):
        if isinstance(item, Table):
            num = 0
            rows = [[c.text.replace("\n", " ").replace("|", "/") for c in r.cells] for r in item.rows]
            if rows:
                out.append("| " + " | ".join(rows[0]) + " |")
                out.append("|" + "---|" * len(rows[0]))
                out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
            continue
        text = item.text.strip()
        if not text:
            continue
        style = item.style.name if item.style is not None else ""
        level = _heading_level(style)
        if level is not None:
            num = 0
            out.append("#" * level + " " + text)
        elif "list number" in style.lower():
            num += 1
            out.append(f"{num}. {text}")
        elif "list" in style.lower():
            out.append("- " + text)
        else:
            num = 0
            out.append(text)
    return "\n".join(out)


@tool(
    "word_read",
    "Word (.docx) hujjatni Markdown koʻrinishida oʻqiydi: sarlavhalar (#), roʻyxatlar, jadvallar — asl tartibda.",
    risk="read",
    params={"path": "fayl.docx"},
)
def word_read(ctx, path: str) -> ToolResult:
    p = resolve_path(path, ctx.workspace, write=False)
    if not p.is_file():
        return ToolResult(False, f"Fayl topilmadi: {path}")
    text = _read_docx(p)
    return ToolResult(True, text if text else "(hujjat boʻsh)")


def replace_in_paragraph(paragraph, old: str, new: str) -> int:
    """old ni bir nechta run'ga bo'lingan bo'lsa ham topib almashtiradi; birinchi run formati saqlanadi."""
    runs = paragraph.runs
    full = "".join(r.text for r in runs)
    if not old or old not in full:
        return 0
    positions, i = [], full.find(old)
    while i != -1:
        positions.append(i)
        i = full.find(old, i + len(old))
    for start in reversed(positions):
        end = start + len(old)
        bounds, pos = [], 0
        for r in runs:
            bounds.append((pos, pos + len(r.text)))
            pos += len(r.text)
        first = next(k for k, (a, b) in enumerate(bounds) if a <= start < b)
        last = next(k for k, (a, b) in enumerate(bounds) if a < end <= b)
        a0 = start - bounds[first][0]
        b1 = end - bounds[last][0]
        if first == last:
            t = runs[first].text
            runs[first].text = t[:a0] + new + t[b1:]
        else:
            runs[first].text = runs[first].text[:a0] + new
            for k in range(first + 1, last):
                runs[k].text = ""
            runs[last].text = runs[last].text[b1:]
    return len(positions)


def all_paragraphs(doc):
    def from_tables(tables):
        for t in tables:
            for row in t.rows:
                for cell in row.cells:
                    yield from cell.paragraphs
                    yield from from_tables(cell.tables)

    yield from doc.paragraphs
    yield from from_tables(doc.tables)
    for section in doc.sections:
        for part in (section.header, section.footer):
            yield from part.paragraphs
            yield from from_tables(part.tables)


@tool(
    "word_edit",
    "Word hujjatdagi matnni HAMMA joyda almashtiradi (paragraflar, jadvallar, kolontitullar), formatlash "
    "(qalin, kursiv, shrift) saqlanadi. Matn bir nechta qismga boʻlingan boʻlsa ham topiladi.",
    risk="write",
    params={"path": "fayl.docx", "old": "eski matn", "new": "yangi matn"},
)
def word_edit(ctx, path: str, old: str, new: str) -> ToolResult:
    from docx import Document

    p = resolve_path(path, ctx.workspace, write=True)
    if not p.is_file():
        return ToolResult(False, f"Fayl topilmadi: {path}")
    doc = Document(str(p))
    seen, count = set(), 0
    for para in all_paragraphs(doc):
        if id(para._p) in seen:  # birlashtirilgan kataklar takrorlanadi
            continue
        seen.add(id(para._p))
        count += replace_in_paragraph(para, old, new)
    if count == 0:
        return ToolResult(False, f"'{old}' hujjatda topilmadi. word_read bilan aniq matnni tekshir.")
    doc.save(str(p))
    name = rel(p, ctx.workspace)
    return ToolResult(True, f"Almashtirildi: {count} joy — {name}", files=[name])
