import pytest

from elnazariy.agent.understand import annotate
from elnazariy.tools import files as files_mod


@pytest.mark.parametrize("t", [
    "hujjatlar papkasidagi hamma .pdf fayllarni arxiv papkaga koʻchir",
    "fayllarni arxivga ko'chirib qo'y", "ko‘chiring", "kochir shu faylni", "koʻchirgin", "KO`CHIRISH kerak",
])
def test_kochir_hint(t):
    out = annotate(t)
    assert "Move-Item" in out and "asl joyida" in out


@pytest.mark.parametrize("t", [
    "fayllarni nusxa olib koʻchir", "nusxasini arxivga ko'chir", "oddiy savol", "papka yarat",
])
def test_kochir_no_hint(t):
    assert "Move-Item" not in annotate(t)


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
