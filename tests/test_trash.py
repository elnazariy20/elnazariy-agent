"""delete_path: Savatga oʻchirish, himoyalangan ildizlar."""

import sys

import pytest

from elnazariy.agent.prompt import build_static_prompt
from elnazariy.tools import trash
from elnazariy.tools.registry import ToolContext


@pytest.fixture
def ws(tmp_path, monkeypatch):
    d = tmp_path / "ish"
    d.mkdir()
    monkeypatch.setenv("ELNAZARIY_DESKTOP", str(tmp_path / "desk"))
    (tmp_path / "desk").mkdir()
    return d


def _ctx(settings, ws):
    async def approve(name, summary):
        return True

    return ToolContext(settings=settings, workspace=ws, session_id="s", approve=approve, emit=None)


def test_deletes_file_to_recycle_bin(settings, ws, monkeypatch):
    f = ws / "a.txt"
    f.write_text("x", encoding="utf-8")
    sent = []
    monkeypatch.setattr(trash, "send_to_recycle_bin", lambda paths: (sent.extend(paths), [p.unlink() for p in paths]))
    res = trash.delete_path(_ctx(settings, ws), ["a.txt"])
    assert res.ok and not f.exists()
    assert [p.name for p in sent] == ["a.txt"]


@pytest.mark.skipif(sys.platform != "win32", reason="faqat Windows")
def test_real_recycle_bin(settings, ws):
    f = ws / "real_savat_sinov.txt"
    f.write_text("x", encoding="utf-8")
    res = trash.delete_path(_ctx(settings, ws), [str(f)])
    assert res.ok and not f.exists()


def test_refuses_workspace_root(settings, ws, monkeypatch):
    monkeypatch.setattr(trash, "send_to_recycle_bin", lambda p: pytest.fail("chaqirilmasligi kerak"))
    res = trash.delete_path(_ctx(settings, ws), ["."])
    assert not res.ok and "ish papkasining oʻzi" in res.output


def test_refuses_ancestor_of_workspace(settings, ws, monkeypatch):
    monkeypatch.setattr(trash, "send_to_recycle_bin", lambda p: pytest.fail("chaqirilmasligi kerak"))
    res = trash.delete_path(_ctx(settings, ws), [".."])
    assert not res.ok


def test_refuses_outside_sandbox(settings, ws, tmp_path, monkeypatch):
    other = tmp_path / "boshqa.txt"
    other.write_text("x", encoding="utf-8")
    monkeypatch.setattr(trash, "send_to_recycle_bin", lambda p: pytest.fail("chaqirilmasligi kerak"))
    res = trash.delete_path(_ctx(settings, ws), [str(other)])
    assert not res.ok and other.exists()


def test_reports_missing_paths(settings, ws, monkeypatch):
    (ws / "bor.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(trash, "send_to_recycle_bin", lambda paths: [p.unlink() for p in paths])
    res = trash.delete_path(_ctx(settings, ws), ["bor.txt", "yoq.txt"])
    assert res.ok and "yoq.txt" in res.output
    res = trash.delete_path(_ctx(settings, ws), ["yoq.txt"])
    assert not res.ok and "yoq.txt" in res.output


def test_flags_include_nuke_warnings():
    assert trash.FOF_WANTNUKEWARNINGS == 0x4000


def test_refuses_non_fixed_drive(settings, ws, monkeypatch):
    (ws / "a.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(trash, "_drive_type", lambda p: 4)
    monkeypatch.setattr(trash, "send_to_recycle_bin", lambda p: pytest.fail("chaqirilmasligi kerak"))
    res = trash.delete_path(_ctx(settings, ws), ["a.txt"])
    assert not res.ok and "Savat yoʻq" in res.output and (ws / "a.txt").exists()


def test_parent_and_child_only_parent(settings, ws, monkeypatch):
    (ws / "p").mkdir()
    (ws / "p" / "c.txt").write_text("x", encoding="utf-8")
    sent = []
    import shutil
    monkeypatch.setattr(trash, "send_to_recycle_bin", lambda paths: (sent.extend(paths), [shutil.rmtree(p) for p in paths]))
    res = trash.delete_path(_ctx(settings, ws), ["p", "p/c.txt"])
    assert res.ok and [p.name for p in sent] == ["p"]


def test_partial_failure_reports_both(settings, ws, monkeypatch):
    (ws / "a.txt").write_text("x", encoding="utf-8")
    (ws / "b.txt").write_text("x", encoding="utf-8")

    def fake(paths):
        paths[0].unlink()
        raise OSError("boom")

    monkeypatch.setattr(trash, "send_to_recycle_bin", fake)
    res = trash.delete_path(_ctx(settings, ws), ["a.txt", "b.txt"])
    assert not res.ok and "Savatga oʻtkazildi: a.txt" in res.output and "Oʻchirilmadi: b.txt" in res.output


@pytest.mark.skipif(sys.platform != "win32", reason="faqat Windows")
def test_junction_removes_link_only(settings, ws, monkeypatch):
    import subprocess
    target = ws / "maqsad"
    target.mkdir()
    (target / "f.txt").write_text("x", encoding="utf-8")
    link = ws / "havola"
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=False, capture_output=True)
    if r.returncode != 0:
        pytest.skip("junction yaratib boʻlmadi")
    monkeypatch.setattr(trash, "send_to_recycle_bin", lambda p: pytest.fail("chaqirilmasligi kerak"))
    res = trash.delete_path(_ctx(settings, ws), ["havola"])
    assert res.ok and "havola oʻchirildi (manzil saqlandi)" in res.output
    assert not link.exists() and (target / "f.txt").exists()


def test_cloud_reparse_point_goes_to_recycle_bin(settings, ws, monkeypatch):
    import os
    from types import SimpleNamespace

    f = ws / "bulut.txt"
    f.write_text("x", encoding="utf-8")
    real = os.lstat

    def fake(p, *a, **k):
        if os.path.basename(str(p)) == "bulut.txt":
            return SimpleNamespace(st_file_attributes=0x400, st_reparse_tag=0x9000001A, st_mode=0o100666)
        return real(p, *a, **k)

    sent = []
    monkeypatch.setattr(os, "lstat", fake)
    monkeypatch.setattr(os, "unlink", lambda p: pytest.fail("unlink chaqirilmasligi kerak"))
    monkeypatch.setattr(trash, "send_to_recycle_bin", lambda paths: sent.extend(paths))
    trash.delete_path(_ctx(settings, ws), ["bulut.txt"])
    assert [p.name for p in sent] == ["bulut.txt"]


def test_registered(settings):
    from elnazariy.runtime import build_registry

    assert "delete_path" in build_registry(settings, plugins=False).names()


def test_prompt_mentions_delete_path_and_ask_when_unclear():
    p = build_static_prompt([])
    assert "delete_path" in p
    assert "Oʻchirish faqat delete_path bilan" in p and "oʻchirma, soʻra" in p
