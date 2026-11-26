"""Checkpointlar: har yozishdan oldin nusxa, undo_changes."""

import os
import shutil

import pytest

from elnazariy.agent.loop import Agent
from elnazariy.agent.prompt import build_static_prompt
from elnazariy.safety.checkpoints import CheckpointStore
from elnazariy.tools import files, trash, undo
from elnazariy.tools.registry import (
    Registry,
    ToolContext,
    ToolResult,
    collect_tools,
    tool,
)
from tests.fakes import FakeLLM, call_tool, say


@pytest.fixture
def bin_(monkeypatch):
    """Soxta Savat: yoʻllar roʻyxatga yoziladi va diskdan olib tashlanadi (haqiqiy Savatga tegilmaydi)."""
    sent = []

    def fake(paths):
        for p in paths:
            sent.append(p)
            if os.path.isdir(p):
                shutil.rmtree(p)
            else:
                os.unlink(p)

    monkeypatch.setattr(trash, "send_to_recycle_bin", fake)
    return sent


@pytest.fixture
def ws(tmp_path, monkeypatch):
    d = tmp_path / "ish"
    d.mkdir()
    monkeypatch.setenv("ELNAZARIY_DESKTOP", str(tmp_path / "desk"))
    (tmp_path / "desk").mkdir()
    return d


@pytest.fixture
def store(tmp_path):
    return CheckpointStore(tmp_path / "cp")


def _ctx(settings, ws, turn_id=""):
    async def approve(name, summary):
        return True

    return ToolContext(settings=settings, workspace=ws, session_id="s", approve=approve, emit=None, turn_id=turn_id)


def _registry():
    r = Registry()
    for mod in (files, trash, undo):
        for fn in collect_tools(mod):
            r.add(fn)
    return r


def test_modified_file_restored_bytewise(store, ws, bin_):
    f = ws / "data.bin"
    original = os.urandom(1024 * 1024)
    f.write_bytes(original)
    store.snapshot("s", "t1", f)
    f.write_bytes(b"buzildi")
    store.snapshot("s", "t1", f)  # shu navbatdagi ikkinchi snapshot asl nusxani bosib ketmasligi kerak
    f.write_bytes(b"yana buzildi")
    lines = store.undo("s")
    assert f.read_bytes() == original
    assert any("tiklandi" in line for line in lines)


def test_created_file_removed_on_undo(store, ws, bin_):
    f = ws / "yangi" / "a.txt"
    store.snapshot("s", "t1", f)
    f.parent.mkdir()
    f.write_text("x", encoding="utf-8")
    lines = store.undo("s")
    assert not f.exists()
    assert f in bin_
    assert any("Savat" in line for line in lines)


def test_created_file_reported_when_bin_fails(store, ws, monkeypatch):
    def boom(paths):
        raise OSError("savat yoʻq")

    monkeypatch.setattr(trash, "send_to_recycle_bin", boom)
    f = ws / "a.txt"
    store.snapshot("s", "t1", f)
    f.write_text("x", encoding="utf-8")
    lines = store.undo("s")
    assert f.exists()  # hech qachon doimiy oʻchirilmaydi
    assert any("savat yoʻq" in line for line in lines)


def test_two_turns_undo_order(store, ws, bin_):
    f = ws / "a.txt"
    f.write_text("asl", encoding="utf-8")
    store.snapshot("s", "t1", f)
    f.write_text("birinchi", encoding="utf-8")
    store.snapshot("s", "t2", f)
    f.write_text("ikkinchi", encoding="utf-8")
    store.undo("s", turns=2)
    assert f.read_text(encoding="utf-8") == "asl"
    assert store.undo("s") == []  # hammasi qaytarildi


def test_undo_one_turn_then_next(store, ws, bin_):
    f = ws / "a.txt"
    f.write_text("asl", encoding="utf-8")
    store.snapshot("s", "t1", f)
    f.write_text("birinchi", encoding="utf-8")
    store.snapshot("s", "t2", f)
    f.write_text("ikkinchi", encoding="utf-8")
    store.undo("s")
    assert f.read_text(encoding="utf-8") == "birinchi"
    store.undo("s")
    assert f.read_text(encoding="utf-8") == "asl"


def test_undo_skips_current_turn(store, ws, bin_):
    f = ws / "a.txt"
    f.write_text("asl", encoding="utf-8")
    store.snapshot("s", "t1", f)
    f.write_text("birinchi", encoding="utf-8")
    store.snapshot("s", "t2", f)
    f.write_text("ikkinchi", encoding="utf-8")
    store.undo("s", turns=1, current_turn="t2")
    assert f.read_text(encoding="utf-8") == "asl"  # t1 qaytarildi, t2 (joriy) tegilmadi


def test_large_file_skipped_and_reported(tmp_path, ws, bin_):
    store = CheckpointStore(tmp_path / "cp", max_snapshot_bytes=1000)
    f = ws / "katta.bin"
    f.write_bytes(b"x" * 5000)
    store.snapshot("s", "t1", f)
    f.write_bytes(b"y")
    lines = store.undo("s")
    assert f.read_bytes() == b"y"
    assert any("katta" in line for line in lines)


def test_large_dir_skipped(tmp_path, ws, bin_):
    store = CheckpointStore(tmp_path / "cp", max_snapshot_bytes=1000)
    d = ws / "papka"
    d.mkdir()
    for i in range(3):
        (d / f"{i}.bin").write_bytes(b"x" * 400)
    store.snapshot("s", "t1", d)
    [m] = store._manifest(store.root / "s" / "t1")
    assert m["skipped"] == "katta" and m["backup"] is None


def test_directory_restored(store, ws, bin_):
    d = ws / "papka"
    (d / "ich").mkdir(parents=True)
    (d / "a.txt").write_text("A", encoding="utf-8")
    (d / "ich" / "b.txt").write_text("B", encoding="utf-8")
    store.snapshot("s", "t1", d)
    shutil.rmtree(d)
    d.mkdir()
    (d / "a.txt").write_text("buzildi", encoding="utf-8")
    (d / "yangi.txt").write_text("keyin", encoding="utf-8")
    store.undo("s")
    assert (d / "a.txt").read_text(encoding="utf-8") == "A"
    assert (d / "ich" / "b.txt").read_text(encoding="utf-8") == "B"
    assert not (d / "yangi.txt").exists()
    assert d / "yangi.txt" in bin_


def test_prune_keeps_limit(store, ws):
    f = ws / "a.txt"
    f.write_bytes(b"x" * 100)
    for i in range(6):
        store.snapshot("s", f"t{i}", f)
    store.prune(max_turns=3)
    assert sorted(p.name for p in (store.root / "s").iterdir() if p.is_dir()) == ["t3", "t4", "t5"]
    store.prune(max_bytes=250)
    assert sorted(p.name for p in (store.root / "s").iterdir() if p.is_dir()) == ["t4", "t5"]


def test_snapshot_prunes_automatically(tmp_path, ws):
    store = CheckpointStore(tmp_path / "cp", max_turns=2)
    f = ws / "a.txt"
    f.write_text("x", encoding="utf-8")
    for i in range(4):
        store.snapshot("s", f"t{i}", f)
    assert sorted(p.name for p in (store.root / "s").iterdir() if p.is_dir()) == ["t2", "t3"]


async def test_registry_snapshots_before_write_tool(settings, ws, bin_):
    f = ws / "a.txt"
    f.write_text("asl matn", encoding="utf-8")
    reg = _registry()
    res = await reg.call("edit_file", {"path": "a.txt", "old": "asl", "new": "yangi"}, _ctx(settings, ws, "t1"))
    assert res.ok and f.read_text(encoding="utf-8") == "yangi matn"
    res = await reg.call("undo_changes", {}, _ctx(settings, ws, "t2"))
    assert res.ok, res.output
    assert f.read_text(encoding="utf-8") == "asl matn"
    assert (settings.home / "checkpoints" / "s").is_dir()
    assert not (settings.home / "checkpoints" / "s" / "t2").exists()  # undo_changes oʻzini nusxalamaydi


async def test_registry_no_snapshot_without_turn_id(settings, ws):
    (ws / "a.txt").write_text("asl", encoding="utf-8")
    await _registry().call("edit_file", {"path": "a.txt", "old": "asl", "new": "x"}, _ctx(settings, ws))
    assert not (settings.home / "checkpoints").exists()


async def test_registry_write_file_new_file_undo(settings, ws, bin_):
    reg = _registry()
    res = await reg.call("write_file", {"path": "yangi.txt", "content": "x"}, _ctx(settings, ws, "t1"))
    assert res.ok and (ws / "yangi.txt").exists()
    await reg.call("undo_changes", {}, _ctx(settings, ws, "t2"))
    assert not (ws / "yangi.txt").exists()


async def test_delete_path_is_undoable(settings, ws, bin_):
    f = ws / "muhim.txt"
    f.write_text("qimmatli", encoding="utf-8")
    reg = _registry()
    res = await reg.call("delete_path", {"paths": ["muhim.txt"]}, _ctx(settings, ws, "t1"))
    assert res.ok and not f.exists()
    res = await reg.call("undo_changes", {"turns": 1}, _ctx(settings, ws, "t2"))
    assert res.ok and f.read_text(encoding="utf-8") == "qimmatli"


async def test_undo_nothing_to_undo(settings, ws):
    res = await _registry().call("undo_changes", {}, _ctx(settings, ws, "t1"))
    assert "yoʻq" in res.output


async def test_snapshot_failure_does_not_block_tool(settings, ws, monkeypatch, capsys):
    from elnazariy.safety import checkpoints

    def boom(self, *a, **k):
        raise OSError("disk toʻla")

    monkeypatch.setattr(checkpoints.CheckpointStore, "snapshot", boom)
    (ws / "a.txt").write_text("asl", encoding="utf-8")
    res = await _registry().call("edit_file", {"path": "a.txt", "old": "asl", "new": "x"}, _ctx(settings, ws, "t1"))
    assert res.ok
    assert "disk toʻla" in capsys.readouterr().err


async def test_registry_skips_unresolvable_path(settings, ws, tmp_path):
    outside = tmp_path / "tashqi.txt"
    res = await _registry().call("write_file", {"path": str(outside), "content": "x"}, _ctx(settings, ws, "t1"))
    assert not res.ok and not outside.exists()


TURNS = []


@tool("yoz_test", "test", risk="write", params={"path": "x"})
def yoz_test(ctx, path: str) -> ToolResult:
    TURNS.append(ctx.turn_id)
    return ToolResult(True, "ok")


async def test_agent_sets_new_turn_id_each_turn(settings, ws):
    TURNS.clear()
    reg = Registry()
    reg.add(yoz_test)
    llm = FakeLLM([call_tool("yoz_test", {"path": "a.txt"}), say("Tayyor."),
                   call_tool("yoz_test", {"path": "a.txt"}), say("Tayyor.")])

    def ctx_factory(emit):
        return _ctx(settings, ws)

    agent = Agent(settings, llm, reg, ctx_factory, system_prompt=lambda: "SYS")
    [e async for e in agent.run("yoz")]
    [e async for e in agent.run("yana yoz")]
    assert len(TURNS) == 2 and all(len(t) == 12 for t in TURNS) and TURNS[0] != TURNS[1]


def test_prompt_mentions_undo():
    assert "undo_changes" in build_static_prompt([])
