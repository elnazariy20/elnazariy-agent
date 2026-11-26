"""ZIP: yaratish/ochish, zip-slip va bomba himoyasi."""

import zipfile

import pytest

from elnazariy.tools import archive
from elnazariy.tools.registry import ToolContext


@pytest.fixture
def ctx(settings, tmp_path):
    async def approve(name, summary):
        return True

    return ToolContext(settings=settings, workspace=tmp_path, session_id="s", approve=approve, emit=None)


def test_zip_roundtrip(ctx):
    ws = ctx.workspace
    (ws / "d").mkdir()
    (ws / "d" / "a.txt").write_text("salom", encoding="utf-8")
    (ws / "b.txt").write_text("dunyo", encoding="utf-8")
    assert archive.zip_create(ctx, ["d", "b.txt"], "o.zip").ok
    res = archive.zip_extract(ctx, "o.zip", "out")
    assert res.ok, res.output
    assert (ws / "out" / "d" / "a.txt").read_text(encoding="utf-8") == "salom"
    assert (ws / "out" / "b.txt").read_text(encoding="utf-8") == "dunyo"


def test_zip_slip_rejected(ctx):
    ws = ctx.workspace
    with zipfile.ZipFile(ws / "e.zip", "w") as z:
        z.writestr("ok.txt", "1")
        z.writestr("../evil.txt", "x")
    res = archive.zip_extract(ctx, "e.zip", "dest")
    assert not res.ok
    assert not (ws / "evil.txt").exists() and not (ws / "dest" / "ok.txt").exists()


def test_zip_absolute_path_rejected(ctx):
    ws = ctx.workspace
    with zipfile.ZipFile(ws / "e.zip", "w") as z:
        z.writestr("/abs.txt", "x")
    assert not archive.zip_extract(ctx, "e.zip", "dest").ok
    with zipfile.ZipFile(ws / "f.zip", "w") as z:
        z.writestr("C:/abs2.txt", "x")
    assert not archive.zip_extract(ctx, "f.zip", "dest").ok


def test_zip_bomb_ratio_rejected(ctx):
    ws = ctx.workspace
    with zipfile.ZipFile(ws / "b.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("zeros.bin", b"\0" * 5_000_000)
    res = archive.zip_extract(ctx, "b.zip", "dest")
    assert not res.ok and "nisbat" in res.output
    assert not (ws / "dest").exists()


def test_zip_dest_outside_rejected(ctx, tmp_path_factory):
    with zipfile.ZipFile(ctx.workspace / "o.zip", "w") as z:
        z.writestr("a.txt", "1")
    with pytest.raises(PermissionError):
        archive.zip_extract(ctx, "o.zip", str(tmp_path_factory.mktemp("x")))


@pytest.mark.parametrize("name", ["C:foo", "..\\x", "\\\\srv\\x"])
def test_zip_odd_names_rejected(ctx, name):
    with zipfile.ZipFile(ctx.workspace / "e.zip", "w") as z:
        z.writestr(name, "x")
    assert not archive.zip_extract(ctx, "e.zip", "dest").ok
    assert not (ctx.workspace / "dest").exists()


def test_zip_too_many_entries(ctx, monkeypatch):
    monkeypatch.setattr(archive, "MAX_ENTRIES", 2)
    with zipfile.ZipFile(ctx.workspace / "m.zip", "w") as z:
        for n in "abc":
            z.writestr(n, "1")
    assert not archive.zip_extract(ctx, "m.zip", "d").ok


def test_zip_total_too_big(ctx, monkeypatch):
    monkeypatch.setattr(archive, "MAX_TOTAL", 5)
    with zipfile.ZipFile(ctx.workspace / "m.zip", "w") as z:
        z.writestr("a", "123456")
    assert not archive.zip_extract(ctx, "m.zip", "d").ok


def test_zip_create_skips_secrets(ctx):
    ws = ctx.workspace
    (ws / "p").mkdir()
    (ws / "p" / ".credentials.json").write_text("sir", encoding="utf-8")
    (ws / "p" / "id_rsa").write_text("sir", encoding="utf-8")
    (ws / "p" / "ok.txt").write_text("1", encoding="utf-8")
    res = archive.zip_create(ctx, ["p"], "o.zip")
    assert res.ok and ".credentials.json" in res.output
    assert zipfile.ZipFile(ws / "o.zip").namelist() == ["p/ok.txt"]


def test_zip_extract_rollback_on_conflict(ctx):
    ws = ctx.workspace
    with zipfile.ZipFile(ws / "c.zip", "w") as z:
        z.writestr("x.txt", "1")
        z.writestr("a", "file")
        z.writestr("a/b", "clash")
    res = archive.zip_extract(ctx, "c.zip", "d")
    assert not res.ok and "oʻchirildi" in res.output
    assert not (ws / "d" / "x.txt").exists() and not (ws / "d" / "a").exists()


def test_zip_extract_existing_file_survives(ctx):
    ws = ctx.workspace
    (ws / "d").mkdir()
    (ws / "d" / "x.txt").write_bytes(b"USER DATA")
    with zipfile.ZipFile(ws / "c.zip", "w") as z:
        z.writestr("new.txt", "1")
        z.writestr("x.txt", "zip")
    res = archive.zip_extract(ctx, "c.zip", "d")
    assert not res.ok and "x.txt" in res.output
    assert (ws / "d" / "x.txt").read_bytes() == b"USER DATA"
    assert not (ws / "d" / "new.txt").exists()


def test_zip_create_skips_symlink(ctx):
    ws = ctx.workspace
    (ws / "p").mkdir()
    (ws / "p" / "ok.txt").write_text("1", encoding="utf-8")
    (ws / "real.txt").write_text("2", encoding="utf-8")
    try:
        (ws / "p" / "link.txt").symlink_to(ws / "real.txt")
    except OSError:
        pytest.skip("symlink ruxsati yoq")
    assert archive.zip_create(ctx, ["p"], "o.zip").ok
    assert zipfile.ZipFile(ws / "o.zip").namelist() == ["p/ok.txt"]


@pytest.mark.parametrize("bad", [".git/hooks/pre-commit", "x/__pycache__/m.cpython-313.pyc", "lib/evil.dll", "a.PYC"])
def test_zip_extract_refuses_code_artifacts(ctx, bad):
    ws = ctx.workspace
    with zipfile.ZipFile(ws / "c.zip", "w") as z:
        z.writestr("ok.txt", "1")
        z.writestr(bad, "x")
    res = archive.zip_extract(ctx, "c.zip", "dest")
    assert not res.ok
    assert not (ws / "dest").exists()


@pytest.mark.parametrize("bad", [".git./hooks/x", ".git /hooks/x", "GIT~1/hooks/x", "a/__pycache__ /x.pyc",
                                 "x.pyc.", "a.txt:stream", "A/.GIT/config"])
def test_zip_extract_refuses_windows_name_tricks(ctx, bad):
    ws = ctx.workspace
    with zipfile.ZipFile(ws / "w.zip", "w") as z:
        z.writestr("ok.txt", "1")
        z.writestr(bad, "x")
    assert not archive.zip_extract(ctx, "w.zip", "dest").ok
    assert not (ws / "dest").exists()


def test_zip_extract_refuses_junction_parent(ctx):
    import os
    import subprocess

    ws = ctx.workspace
    real = ws / "real"
    real.mkdir()
    (ws / "dest").mkdir()
    link = ws / "dest" / "lnk"
    if os.name == "nt":
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], capture_output=True, check=False)
        if r.returncode != 0:
            pytest.skip("junction yaratib boʻlmadi")
    else:
        os.symlink(real, link)
    with zipfile.ZipFile(ws / "j.zip", "w") as z:
        z.writestr("lnk/a.txt", "x")
    res = archive.zip_extract(ctx, "j.zip", "dest")
    assert not res.ok
    assert not (real / "a.txt").exists()


def test_zip_extract_to_desktop_ok_and_still_refuses_dotgit(settings, tmp_path, monkeypatch):
    desk = tmp_path / "VICTUS~1" / "Desktop"
    desk.mkdir(parents=True)
    monkeypatch.setenv("ELNAZARIY_DESKTOP", str(desk))
    ws = tmp_path / "ws"
    ws.mkdir()

    async def approve(name, summary):
        return True

    c = ToolContext(settings=settings, workspace=ws, session_id="s", approve=approve, emit=None)
    with zipfile.ZipFile(ws / "d.zip", "w") as z:
        z.writestr("docs/a.txt", "x")
    res = archive.zip_extract(c, "d.zip", str(desk / "out"))
    assert res.ok, res.output
    assert (desk / "out" / "docs" / "a.txt").read_text(encoding="utf-8") == "x"
    with zipfile.ZipFile(ws / "g.zip", "w") as z:
        z.writestr(".git/hooks/x", "x")
    assert not archive.zip_extract(c, "g.zip", str(desk / "out2")).ok
