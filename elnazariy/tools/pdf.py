"""PDF: matnni sahifalab o'qish (pypdf) va sahifani rasmga aylantirish (pdfium) — skaner qilingan PDF'ni
view_image bilan o'qish uchun."""

from __future__ import annotations

from pathlib import Path

from elnazariy.tools.paths import protect_cache, rel, resolve_path
from elnazariy.tools.registry import ToolResult, tool

MAX_PAGES = 30
PAGE_CUT = 6000
CACHE_DIR = ".elnazariy_cache"  # ish papkasidagi yashirin papka: PDF sahifa rasmlari


def parse_pages(spec: str | None, total: int) -> list[int]:
    """'3-5,8' → [3,4,5,8] (1 dan). Bo'sh bo'lsa birinchi MAX_PAGES sahifa."""
    if not spec or not str(spec).strip():
        return list(range(1, min(total, MAX_PAGES) + 1))
    pages: list[int] = []
    for part in str(spec).replace(" ", "").split(","):
        if len(pages) >= MAX_PAGES:
            break
        if "-" in part:
            a, b = part.split("-", 1)
            # oraliq kengaytirishdan OLDIN cheklanadi ("1-999999999" xotirani to'ldirmasin)
            lo, hi = max(1, int(a)), min(total, int(b), max(1, int(a)) + MAX_PAGES - 1)
            pages += range(lo, hi + 1)
        elif part:
            pages.append(int(part))
    return [p for p in dict.fromkeys(pages) if 1 <= p <= total][:MAX_PAGES]


MAX_PIXELS = 20_000_000  # ~20 MP: ulkan sahifali PDF (render bombasi) xotirani to'ldirmasin


def render_scale(width_pt: float, height_pt: float, preferred: float = 1.5) -> float:
    area = max(1.0, width_pt * height_pt)
    return min(preferred, (MAX_PIXELS / area) ** 0.5)


def extract_pdf_text(path: Path, pages: list[int] | None = None) -> tuple[int, list[tuple[int, str]]]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    total = len(reader.pages)
    wanted = pages or list(range(1, total + 1))
    return total, [(n, (reader.pages[n - 1].extract_text() or "").strip()) for n in wanted]


def _open_error(path: str, e: Exception) -> ToolResult:
    return ToolResult(False, f"PDF ni ochib boʻlmadi: {path} ({type(e).__name__}: {e})")


@tool(
    "pdf_read",
    "PDF hujjat matnini sahifalab oʻqiydi (hisobot, kitob, shartnoma). Katta PDF da pages bilan qism tanla. "
    "Skaner qilingan (matnsiz) PDF uchun pdf_page_image + view_image ishlat.",
    risk="read",
    params={"path": "fayl.pdf", "pages": "sahifalar, masalan 1-5 yoki 2,7 (standart: birinchi 30)"},
)
def pdf_read(ctx, path: str, pages: str | None = None) -> ToolResult:
    p = resolve_path(path, ctx.workspace, write=False)
    if not p.is_file():
        return ToolResult(False, f"Fayl topilmadi: {path}")
    try:
        from pypdf import PdfReader

        total = len(PdfReader(str(p)).pages)
        wanted = parse_pages(pages, total)
        _, texts = extract_pdf_text(p, wanted)
    except ValueError:
        return ToolResult(False, "pages notoʻgʻri: masalan 1-5 yoki 2,7")
    except Exception as e:  # noqa: BLE001 — buzuq/shifrlangan PDF
        return _open_error(path, e)
    body = []
    for n, text in texts:
        if len(text) > PAGE_CUT:
            text = text[:PAGE_CUT] + "\n…[sahifa qisqartirildi]"
        body.append(f"--- {n}-sahifa ---\n{text or '(matn yoʻq)'}")
    head = f"{rel(p, ctx.workspace)} — jami {total} sahifa"
    if wanted and (wanted[0] != 1 or wanted[-1] != total):
        head += f" (koʻrsatilgan: {wanted[0]}-{wanted[-1]})"
    if not any(t for _, t in texts):
        return ToolResult(True, f"{head}\nBu PDF da matn qatlami yoʻq (skaner qilingan). Oʻqish uchun: "
                                f"pdf_page_image(path='{path}', page=1) → keyin view_image bilan rasmni oʻqi.")
    return ToolResult(True, head + "\n" + "\n".join(body))


@tool(
    "pdf_page_image",
    "PDF sahifasini PNG rasmga aylantiradi (skaner qilingan hujjat, chizma, jadval koʻrinishi uchun). "
    "Keyin view_image bilan rasmni oʻqi.",
    risk="read",
    params={"path": "fayl.pdf", "page": "sahifa raqami (1 dan)"},
)
def pdf_page_image(ctx, path: str, page: int = 1) -> ToolResult:
    import pypdfium2 as pdfium

    p = resolve_path(path, ctx.workspace, write=False)
    if not p.is_file():
        return ToolResult(False, f"Fayl topilmadi: {path}")
    try:
        doc = pdfium.PdfDocument(str(p))
    except Exception as e:  # noqa: BLE001
        return _open_error(path, e)
    # chiqish yo'li ham qo'riqchidan o'tadi (kesh papkasi symlink bo'lsa workspace'dan tashqariga yozilmasin)
    out = resolve_path(f"{CACHE_DIR}/{p.stem}_s{page}.png", ctx.workspace, write=True)
    try:
        total = len(doc)
        if not 1 <= page <= total:
            return ToolResult(False, f"PDF da {total} ta sahifa bor; page 1..{total} boʻlishi kerak")
        pg = doc[page - 1]
        w, h = pg.get_size()
        image = pg.render(scale=render_scale(w, h)).to_pil()
    finally:
        doc.close()
    out.parent.mkdir(parents=True, exist_ok=True)
    protect_cache(ctx.workspace, CACHE_DIR)
    image.save(out)
    name = rel(out, ctx.workspace)
    return ToolResult(True, f"Sahifa {page}/{total} rasmga aylantirildi: {name}. Endi view_image(path='{name}') bilan oʻqi.",
                      files=[name])
