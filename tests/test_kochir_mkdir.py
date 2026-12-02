import pytest

from elnazariy.agent.understand import annotate
from elnazariy.tools import files as files_mod


@pytest.mark.parametrize("t", [
    "hujjatlar papkasidagi hamma .pdf fayllarni arxiv papkaga koʻchir",
    "fayllarni arxivga ko'chirib qo'y", "ko‘chiring", "kochir shu faylni", "koʻchirgin", "KO`CHIRISH kerak",
])
def test_kochir_hint(t):
    out = annotate(t)
    assert "move_path" in out and "asl joyida" in out


@pytest.mark.parametrize("t", [
    "fayllarni nusxa olib koʻchir", "nusxasini arxivga ko'chir", "oddiy savol", "papka yarat",
])
def test_kochir_no_hint(t):
    assert "move_path" not in annotate(t)


class _Ctx:
    def __init__(self, ws):
        self.workspace = ws


def test_make_dir_file_like_name(tmp_path):
    r = files_mod.make_dir(_Ctx(tmp_path), "sozlar.py")
    assert not r.ok and "write_file" in r.output
    assert not (tmp_path / "sozlar.py").exists()


def test_make_dir_existing_and_normal(tmp_path):
    (tmp_path / "v1.0").mkdir()
    assert files_mod.make_dir(_Ctx(tmp_path), "v1.0").ok
    (tmp_path / "eski.txt").mkdir()
    assert files_mod.make_dir(_Ctx(tmp_path), "eski.txt").ok
    assert files_mod.make_dir(_Ctx(tmp_path), "a/b").ok


def _pdfs(ws):
    h = ws / "hujjatlar"
    h.mkdir()
    for n in ("a.pdf", "b.pdf"):
        (h / n).write_bytes(b"%PDF " + n.encode())
    (h / "eslatma.txt").write_text("x", encoding="utf-8")
    return h


def test_move_path_moves_files(tmp_path):
    h = _pdfs(tmp_path)
    r = files_mod.move_path(_Ctx(tmp_path), ["hujjatlar/a.pdf", "hujjatlar/b.pdf"], "hujjatlar/arxiv")
    assert r.ok, r.output
    assert sorted(p.name for p in (h / "arxiv").iterdir()) == ["a.pdf", "b.pdf"]
    assert not list(h.glob("*.pdf")) and (h / "eslatma.txt").exists()
    assert (h / "arxiv" / "a.pdf").read_bytes() == b"%PDF a.pdf"


def test_move_path_atomic_refusals(tmp_path):
    h = _pdfs(tmp_path)
    (h / "arxiv").mkdir()
    (h / "arxiv" / "b.pdf").write_bytes(b"eski")
    r = files_mod.move_path(_Ctx(tmp_path), ["hujjatlar/a.pdf", "hujjatlar/b.pdf"], "hujjatlar/arxiv")
    assert not r.ok and "allaqachon bor" in r.output
    assert (h / "a.pdf").exists() and (h / "arxiv" / "b.pdf").read_bytes() == b"eski"  # hech narsa ko'chmadi
    r = files_mod.move_path(_Ctx(tmp_path), ["hujjatlar/yoq.pdf"], "hujjatlar/arxiv")
    assert not r.ok and "Topilmadi" in r.output
    r = files_mod.move_path(_Ctx(tmp_path), ["hujjatlar"], "boshqa")
    assert not r.ok and "papka" in r.output and h.exists()
    (tmp_path / "f.txt").write_text("1")
    assert not files_mod.move_path(_Ctx(tmp_path), "hujjatlar/a.pdf", "f.txt").ok


def test_move_path_outside_workspace_refused(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "a.txt").write_text("1")
    with pytest.raises(PermissionError):
        files_mod.move_path(_Ctx(ws), ["a.txt"], str(tmp_path.parent / "tashqarida"))


def test_move_targets_for_undo():
    assert files_mod._move_targets({"paths": ["h/a.pdf"], "dest": "h/arxiv"})[0].replace("\\", "/") == "h/arxiv/a.pdf"


def test_move_path_refuses_dangling_link_at_target(tmp_path):
    import os
    ws = tmp_path / "ws"
    (ws / "arxiv").mkdir(parents=True)
    (ws / "a.txt").write_text("1")
    try:
        os.symlink(tmp_path / "tashqari.txt", ws / "arxiv" / "a.txt")
    except OSError:
        pytest.skip("symlink yaratish ruxsati yoʻq")
    r = files_mod.move_path(_Ctx(ws), ["a.txt"], "arxiv")
    assert not r.ok and (ws / "a.txt").exists() and not (tmp_path / "tashqari.txt").exists()
