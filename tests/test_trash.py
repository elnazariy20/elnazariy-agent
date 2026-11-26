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


def test_registered(settings):
    from elnazariy.runtime import build_registry

    assert "delete_path" in build_registry(settings, plugins=False).names()


def test_prompt_mentions_delete_path_and_ask_when_unclear():
    p = build_static_prompt([])
    assert "delete_path" in p
    assert "Oʻchirish faqat delete_path bilan" in p and "oʻchirma, soʻra" in p
