import pytest
from PIL import Image

from elnazariy.tools import files, pdf
from elnazariy.tools.registry import Registry, ToolContext, collect_tools


def make_text_pdf(path, pages):
    """Haqiqiy matnli PDF (reportlab yo'q — pdfium bilan emas, oddiy PDF yozamiz)."""
    objs, kids = [], []
    font_id = 3 + 2 * len(pages)
    for i, text in enumerate(pages):
        page_id, content_id = 3 + 2 * i, 4 + 2 * i
        kids.append(f"{page_id} 0 R")
        stream = f"BT /F1 18 Tf 50 750 Td ({text}) Tj ET".encode("latin-1")
        objs.append((page_id, f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content_id} 0 R "
                              f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode()))
        objs.append((content_id, b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"))
    objs = [(1, b"<< /Type /Catalog /Pages 2 0 R >>"),
            (2, f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>".encode())] + objs
    objs.append((font_id, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"))
    out = bytearray(b"%PDF-1.4\n")
    offsets = {}
    for oid, body in sorted(objs):
        offsets[oid] = len(out)
        out += f"{oid} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    n = max(offsets) + 1
    out += f"xref\n0 {n}\n0000000000 65535 f \n".encode()
    for oid in range(1, n):
        out += f"{offsets[oid]:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {n} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))
    return path


def make_scanned_pdf(path):
    Image.new("RGB", (600, 800), "white").save(path, "PDF")
    return path


@pytest.fixture
def call(settings, tmp_path):
    reg = Registry()
    for mod in (pdf, files):
        for fn in collect_tools(mod):
            reg.add(fn)

    async def approve(n, s):
        return True

    async def emit(e):
        pass

    ctx = ToolContext(settings, tmp_path, "s", approve, emit)

    async def _call(_tool, **args):
        return await reg.call(_tool, args, ctx)

    return _call


async def test_pdf_read_all_pages(call, tmp_path):
    make_text_pdf(tmp_path / "h.pdf", ["Birinchi sahifa matni", "Ikkinchi sahifa: eksport 120"])
    r = await call("pdf_read", path="h.pdf")
    assert r.ok
    assert "jami 2 sahifa" in r.output
    assert "--- 1-sahifa ---" in r.output and "Birinchi sahifa matni" in r.output
    assert "eksport 120" in r.output


async def test_pdf_read_page_range(call, tmp_path):
    make_text_pdf(tmp_path / "k.pdf", [f"Sahifa {i}" for i in range(1, 8)])
    r = await call("pdf_read", path="k.pdf", pages="3-4")
    assert "Sahifa 3" in r.output and "Sahifa 4" in r.output and "Sahifa 5" not in r.output


async def test_scanned_pdf_suggests_page_image(call, tmp_path):
    make_scanned_pdf(tmp_path / "skan.pdf")
    r = await call("pdf_read", path="skan.pdf")
    assert r.ok and "skaner" in r.output and "pdf_page_image" in r.output


async def test_pdf_page_image_renders_png(call, tmp_path):
    make_text_pdf(tmp_path / "h.pdf", ["Salom"])
    r = await call("pdf_page_image", path="h.pdf", page=1)
    assert r.ok and r.files
    png = tmp_path / r.files[0]
    assert png.suffix == ".png" and png.is_file()
    assert Image.open(png).size[0] >= 600
    assert "view_image" in r.output


async def test_pdf_page_out_of_range(call, tmp_path):
    make_text_pdf(tmp_path / "h.pdf", ["x"])
    r = await call("pdf_page_image", path="h.pdf", page=5)
    assert not r.ok and "1 ta sahifa" in r.output


async def test_read_file_redirects_pdf(call, tmp_path):
    make_text_pdf(tmp_path / "h.pdf", ["x"])
    r = await call("read_file", path="h.pdf")
    assert not r.ok and "pdf_read" in r.output


async def test_broken_pdf(call, tmp_path):
    (tmp_path / "buzuq.pdf").write_bytes(b"bu pdf emas")
    r = await call("pdf_read", path="buzuq.pdf")
    assert not r.ok and "ochib boʻlmadi" in r.output


def test_huge_page_range_is_clamped_without_expanding():
    import time

    t0 = time.time()
    assert pdf.parse_pages("1-999999999", 5) == [1, 2, 3, 4, 5]
    assert pdf.parse_pages("3-2", 5) == []
    assert time.time() - t0 < 0.5  # milliardlik ro'yxat yaratilmaydi


async def test_page_image_refuses_symlinked_cache(call, tmp_path, tmp_path_factory):
    import os

    make_text_pdf(tmp_path / "h.pdf", ["x"])
    outside = tmp_path_factory.mktemp("tashqi")
    try:
        os.symlink(outside, tmp_path / pdf.CACHE_DIR, target_is_directory=True)
    except OSError:
        pytest.skip("symlink yaratishga ruxsat yo'q")
    r = await call("pdf_page_image", path="h.pdf", page=1)
    assert not r.ok and "Ruxsat" in r.output
    assert list(outside.iterdir()) == []


def test_render_scale_respects_pixel_budget():
    assert pdf.render_scale(612, 792) == 1.5  # oddiy A4/Letter
    s = pdf.render_scale(14400, 14400)  # PDF maksimal sahifa o'lchami
    assert 14400 * s * 14400 * s <= pdf.MAX_PIXELS


def test_rag_extracts_pdf_text(tmp_path):
    from elnazariy.tools.rag import extract_text

    make_text_pdf(tmp_path / "h.pdf", ["Qidiruv uchun matn"])
    assert "Qidiruv uchun matn" in extract_text(tmp_path / "h.pdf")


async def test_page_image_cache_has_gitignore(call, tmp_path):
    make_text_pdf(tmp_path / "h.pdf", ["x"])
    r = await call("pdf_page_image", path="h.pdf", page=1)
    assert r.ok, r.output
    assert (tmp_path / pdf.CACHE_DIR / ".gitignore").read_text(encoding="utf-8").strip() == "*"
