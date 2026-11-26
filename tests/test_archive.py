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
