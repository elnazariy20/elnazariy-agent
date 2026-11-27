import os
from pathlib import Path

import pytest

from elnazariy.tools import files
from elnazariy.tools.paths import resolve_path
from elnazariy.tools.registry import Registry, ToolContext, collect_tools


@pytest.fixture
def ws(tmp_path):
    w = tmp_path / "ish"
    w.mkdir()
    return w


@pytest.fixture
def call(settings, ws):
    reg = Registry()
    for fn in collect_tools(files):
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


# ---------- resolve_path ----------

def test_relative_inside_ok(ws):
    assert resolve_path("a/b.txt", ws, write=True) == (ws / "a" / "b.txt").resolve()


def test_traversal_refused(ws):
    with pytest.raises(PermissionError, match="Ruxsat yoʻq"):
        resolve_path("..\\..\\Windows\\win.ini", ws, write=False)


def test_absolute_outside_refused(ws):
    with pytest.raises(PermissionError):
        resolve_path("C:\\Windows\\win.ini", ws, write=False)


def test_absolute_inside_ok(ws):
    assert resolve_path(str(ws / "x.txt"), ws, write=True) == (ws / "x.txt").resolve()


def test_claude_dir_read_only(ws):
    p = str(Path.home() / ".claude" / "x.md")
    resolve_path(p, ws, write=False)
    resolve_path("~/.claude/x.md", ws, write=False)
    with pytest.raises(PermissionError):
        resolve_path(p, ws, write=True)


@pytest.mark.parametrize("secret", [".credentials.json", ".CREDENTIALS.JSON"])
def test_claude_credentials_never_readable(ws, secret):
    with pytest.raises(PermissionError, match="maxfiy"):
        resolve_path(str(Path.home() / ".claude" / secret), ws, write=False)


@pytest.mark.parametrize("name", [".credentials.json", "id_rsa", "id_ed25519"])
def test_secret_files_blocked_even_in_workspace(ws, name):
    with pytest.raises(PermissionError, match="maxfiy"):
        resolve_path(name, ws, write=False)


def test_sibling_with_same_prefix_refused(tmp_path, ws):
    (tmp_path / "ish2").mkdir()
    with pytest.raises(PermissionError):
        resolve_path(str(tmp_path / "ish2" / "a.txt"), ws, write=False)


def test_symlink_escape_refused(tmp_path, ws):
    outside = tmp_path / "tashqi"
    outside.mkdir()
    link = ws / "havola"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except OSError:
        pytest.skip("symlink yaratishga ruxsat yo'q")
    with pytest.raises(PermissionError):
        resolve_path("havola/a.txt", ws, write=True)


# ---------- read_file ----------

async def test_read_uzbek_utf8(call, ws):
    (ws / "oʻzbek ш.txt").write_text("birinchi\noʻzbek gʻisht ш 😀\n", encoding="utf-8")
    r = await call("read_file", path="oʻzbek ш.txt")
    assert r.ok
    assert "oʻzbek gʻisht ш 😀" in r.output
    assert "2→" in r.output  # qator raqami


async def test_read_cp1251_cyrillic(call, ws):
    (ws / "eski.txt").write_bytes("Ўзбекистон шаҳри".encode("cp1251", errors="replace"))
    (ws / "rus.txt").write_bytes("Привет мир".encode("cp1251"))
    r = await call("read_file", path="rus.txt")
    assert r.ok and "Привет мир" in r.output


async def test_read_offset_limit(call, ws):
    (ws / "k.txt").write_text("\n".join(f"q{i}" for i in range(1, 1001)), encoding="utf-8")
    r = await call("read_file", path="k.txt", offset=500, limit=3)
    assert "q500" in r.output and "q502" in r.output and "q503" not in r.output
    assert "1000" in r.output  # jami qatorlar soni ko'rsatiladi


async def test_big_table_file_shows_sample_and_redirects(call, ws):
    # eval: model 2000 qatorli CSV ni read_file bilan o'qib, kontekstni to'ldirdi va adashdi
    (ws / "sotuv.csv").write_text("id,viloyat,summa\n" + "\n".join(f"{i},Toshkent,{i}" for i in range(2000)), encoding="utf-8")
    r = await call("read_file", path="sotuv.csv")
    assert r.ok
    assert "id,viloyat,summa" in r.output and "data_profile" in r.output and "data_query" in r.output
    assert len(r.output.splitlines()) < 40


async def test_small_csv_read_fully(call, ws):
    (ws / "k.csv").write_text("a,b\n1,2\n3,4\n", encoding="utf-8")
    r = await call("read_file", path="k.csv")
    assert "3,4" in r.output and "data_profile" not in r.output


async def test_binary_file_refused(call, ws):
    (ws / "b.bin").write_bytes(b"\x00\x01\x02" * 100)
    r = await call("read_file", path="b.bin")
    assert not r.ok and "binar fayl" in r.output


async def test_read_missing_file(call):
    r = await call("read_file", path="yoq.txt")
    assert not r.ok and "topilmadi" in r.output


async def test_read_directory_hint(call, ws):
    (ws / "papka").mkdir()
    r = await call("read_file", path="papka")
    assert not r.ok and "list_dir" in r.output


# ---------- write / edit / make_dir ----------

async def test_write_creates_parents(call, ws):
    r = await call("write_file", path="yangi/ichki/a.py", content="print('oʻ')\n")
    assert r.ok and r.files == ["yangi/ichki/a.py"]
    assert (ws / "yangi" / "ichki" / "a.py").read_text(encoding="utf-8") == "print('oʻ')\n"


@pytest.mark.parametrize("name, hint", [("h.docx", "word_write"), ("j.xlsx", "excel_write"), ("r.png", "run_python")])
async def test_write_file_refuses_binary_office_formats(call, ws, name, hint):
    r = await call("write_file", path=name, content="oddiy matn")
    assert not r.ok and hint in r.output
    assert not (ws / name).exists()


async def test_write_outside_refused(call, tmp_path):
    r = await call("write_file", path=str(tmp_path / "tashqi.txt"), content="x")
    assert not r.ok and "Ruxsat" in r.output
    assert not (tmp_path / "tashqi.txt").exists()


async def test_edit_unique_match(call, ws):
    (ws / "a.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    r = await call("edit_file", path="a.py", old="y = 2", new="y = 3")
    assert r.ok
    assert (ws / "a.py").read_text(encoding="utf-8") == "x = 1\ny = 3\n"


async def test_edit_requires_unique_match(call, ws):
    (ws / "a.py").write_text("a\na\n", encoding="utf-8")
    r0 = await call("edit_file", path="a.py", old="b", new="c")
    assert not r0.ok and "topilmadi" in r0.output
    r2 = await call("edit_file", path="a.py", old="a", new="c")
    assert not r2.ok and "2 marta" in r2.output
    r_all = await call("edit_file", path="a.py", old="a", new="c", replace_all=True)
    assert r_all.ok and (ws / "a.py").read_text(encoding="utf-8") == "c\nc\n"


async def test_edit_preserves_crlf(call, ws):
    (ws / "w.txt").write_bytes(b"bir\r\nikki\r\n")
    r = await call("edit_file", path="w.txt", old="ikki", new="uch")
    assert r.ok and (ws / "w.txt").read_bytes() == b"bir\r\nuch\r\n"


async def test_edit_cp1251_keeps_encoding_when_possible(call, ws):
    (ws / "r.txt").write_bytes("Привет мир".encode("cp1251"))
    r = await call("edit_file", path="r.txt", old="мир", new="друг")
    assert r.ok and (ws / "r.txt").read_bytes().decode("cp1251") == "Привет друг"


async def test_edit_cp1251_with_uzbek_latin_switches_to_utf8_without_loss(call, ws):
    (ws / "r.txt").write_bytes("Привет мир".encode("cp1251"))
    r = await call("edit_file", path="r.txt", old="мир", new="oʻzbek")
    assert r.ok
    assert (ws / "r.txt").read_bytes().decode("utf-8") == "Привет oʻzbek"
    assert "UTF-8" in r.output


async def test_make_dir_nested(call, ws):
    r = await call("make_dir", path="hisobotlar/2026")
    assert r.ok and (ws / "hisobotlar" / "2026").is_dir()


# ---------- list_dir / glob / grep ----------

async def test_list_dir_tree(call, ws):
    (ws / "src").mkdir()
    (ws / "src" / "m.py").write_text("x", encoding="utf-8")
    (ws / ".venv").mkdir()
    (ws / ".venv" / "z.py").write_text("x", encoding="utf-8")
    (ws / "r.md").write_text("abc", encoding="utf-8")
    r = await call("list_dir", path=".", depth=2)
    assert r.ok
    assert "src/" in r.output and "m.py" in r.output and "r.md" in r.output
    assert ".venv" not in r.output or "o'tkazib" in r.output
    assert "z.py" not in r.output


async def test_glob(call, ws):
    (ws / "a").mkdir()
    (ws / "a" / "x.py").write_text("", encoding="utf-8")
    (ws / "y.txt").write_text("", encoding="utf-8")
    r = await call("glob", pattern="**/*.py")
    assert r.ok and "a/x.py" in r.output and "y.txt" not in r.output


async def test_grep_finds_and_skips_venv(call, ws):
    (ws / "m.py").write_text("def salom():\n    return 'oʻzbek'\n", encoding="utf-8")
    (ws / ".venv").mkdir()
    (ws / ".venv" / "lib.py").write_text("def salom(): pass\n", encoding="utf-8")
    r = await call("grep", pattern=r"def \w+")
    assert r.ok and "m.py:1" in r.output and "lib.py" not in r.output


async def test_grep_and_glob_skip_secret_files(call, ws):
    (ws / ".credentials.json").write_text('{"token": "MAXFIY_TOKEN_123"}', encoding="utf-8")
    r = await call("grep", pattern="MAXFIY_TOKEN")
    assert "MAXFIY_TOKEN_123" not in r.output
    g = await call("glob", pattern="*.json")
    assert ".credentials.json" not in g.output


async def test_grep_glob_filter_and_ignore_case(call, ws):
    (ws / "a.py").write_text("XATO bor\n", encoding="utf-8")
    (ws / "b.md").write_text("xato bor\n", encoding="utf-8")
    r = await call("grep", pattern="xato", glob="*.py", ignore_case=True)
    assert "a.py:1" in r.output and "b.md" not in r.output


async def test_grep_bad_regex(call):
    r = await call("grep", pattern="(")
    assert not r.ok and "regex" in r.output.lower()
