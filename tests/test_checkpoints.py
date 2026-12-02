"""Checkpointlar: har yozishdan oldin nusxa, undo_changes."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from elnazariy.agent.loop import Agent
from elnazariy.agent.prompt import build_static_prompt
from elnazariy.safety.checkpoints import CheckpointStore
from elnazariy.tools import files, planning, trash, undo
from elnazariy.tools.registry import (
    Registry,
    ToolContext,
    ToolResult,
    collect_tools,
    tool,
)
from tests.fakes import FakeLLM, call_tool, say


class Bin(list):
    def __init__(self):
        super().__init__()
        self.contents = {}


@pytest.fixture
def bin_(monkeypatch):
    """Soxta Savat: yoʻllar roʻyxatga yoziladi va diskdan olib tashlanadi (haqiqiy Savatga tegilmaydi)."""
    sent = Bin()

    def fake(paths):
        for p in paths:
            sent.append(p)
            if os.path.isfile(p):
                sent.contents[p] = Path(p).read_bytes()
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
    lines = store.undo("s", workspace=ws)
    assert f.read_bytes() == original
    assert any("tiklandi" in line for line in lines)


def test_created_file_removed_on_undo(store, ws, bin_):
    f = ws / "yangi" / "a.txt"
    store.snapshot("s", "t1", f)
    f.parent.mkdir()
    f.write_text("x", encoding="utf-8")
    lines = store.undo("s", workspace=ws)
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
    lines = store.undo("s", workspace=ws)
    assert f.exists()  # hech qachon doimiy oʻchirilmaydi
    assert any("savat yoʻq" in line for line in lines)


def test_two_turns_undo_order(store, ws, bin_):
    f = ws / "a.txt"
    f.write_text("asl", encoding="utf-8")
    store.snapshot("s", "t1", f)
    f.write_text("birinchi", encoding="utf-8")
    store.snapshot("s", "t2", f)
    f.write_text("ikkinchi", encoding="utf-8")
    store.undo("s", workspace=ws, turns=2)
    assert f.read_text(encoding="utf-8") == "asl"
    assert store.undo("s", workspace=ws) == []  # hammasi qaytarildi


def test_undo_one_turn_then_next(store, ws, bin_):
    f = ws / "a.txt"
    f.write_text("asl", encoding="utf-8")
    store.snapshot("s", "t1", f)
    f.write_text("birinchi", encoding="utf-8")
    store.snapshot("s", "t2", f)
    f.write_text("ikkinchi", encoding="utf-8")
    store.undo("s", workspace=ws)
    assert f.read_text(encoding="utf-8") == "birinchi"
    store.undo("s", workspace=ws)
    assert f.read_text(encoding="utf-8") == "asl"


def test_undo_skips_current_turn(store, ws, bin_):
    f = ws / "a.txt"
    f.write_text("asl", encoding="utf-8")
    store.snapshot("s", "t1", f)
    f.write_text("birinchi", encoding="utf-8")
    store.snapshot("s", "t2", f)
    f.write_text("ikkinchi", encoding="utf-8")
    store.undo("s", workspace=ws, turns=1, current_turn="t2")
    assert f.read_text(encoding="utf-8") == "asl"  # t1 qaytarildi, t2 (joriy) tegilmadi


def test_large_file_skipped_and_reported(tmp_path, ws, bin_):
    store = CheckpointStore(tmp_path / "cp", max_snapshot_bytes=1000)
    f = ws / "katta.bin"
    f.write_bytes(b"x" * 5000)
    store.snapshot("s", "t1", f)
    f.write_bytes(b"y")
    lines = store.undo("s", workspace=ws)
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
    store.undo("s", workspace=ws)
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


# ---------------- Fix round 1: havolalar, sandbox, foydalanuvchi tahrirlari, cheklovlar ----------------

win_only = pytest.mark.skipif(sys.platform != "win32", reason="junction faqat Windows")


def _junction(link, target):
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


@win_only
def test_restore_refuses_junction_parent(store, ws, tmp_path, bin_):
    outside = tmp_path / "tashqi"
    outside.mkdir()
    (ws / "a").mkdir()
    f = ws / "a" / "f.txt"
    f.write_text("asl", encoding="utf-8")
    store.snapshot("s", "t1", f)
    shutil.rmtree(ws / "a")
    _junction(ws / "a", outside)
    lines = store.undo("s", workspace=ws)
    assert not (outside / "f.txt").exists()
    assert any("rad etildi" in line for line in lines)
    assert store.failed
    os.rmdir(ws / "a")


def test_restore_refuses_target_outside_sandbox(store, ws, tmp_path, bin_):
    other = tmp_path / "boshqa.txt"
    other.write_text("asl", encoding="utf-8")
    store.snapshot("s", "t1", other)
    other.write_text("hozirgi", encoding="utf-8")
    lines = store.undo("s", workspace=ws)
    assert other.read_text(encoding="utf-8") == "hozirgi"
    assert any("rad etildi" in line for line in lines)


@win_only
def test_restore_dir_does_not_write_through_junction(store, ws, tmp_path, bin_):
    outside = tmp_path / "tashqi"
    outside.mkdir()
    d = ws / "d"
    (d / "sub").mkdir(parents=True)
    (d / "sub" / "x.txt").write_text("X", encoding="utf-8")
    store.snapshot("s", "t1", d)
    shutil.rmtree(d / "sub")
    _junction(d / "sub", outside)
    store.undo("s", workspace=ws)
    assert not (outside / "x.txt").exists()
    assert store.failed
    os.rmdir(d / "sub")


@win_only
@pytest.mark.parametrize("inside", [True, False])
async def test_delete_junction_undo_recreates_link(settings, ws, tmp_path, bin_, inside):
    target = (ws / "manzil") if inside else (tmp_path / "tashqi")
    target.mkdir()
    (target / "katta.bin").write_bytes(b"x" * 1000)
    _junction(ws / "j", target)
    reg = _registry()
    res = await reg.call("delete_path", {"paths": ["j"]}, _ctx(settings, ws, "t1"))
    assert res.ok and not os.path.lexists(ws / "j")
    turn = settings.home / "checkpoints" / "s" / "t1"
    assert not any((turn / "files").iterdir())  # manzil nusxalanmadi
    res = await reg.call("undo_changes", {}, _ctx(settings, ws, "t2"))
    assert res.ok, res.output
    assert (ws / "j").is_junction()
    assert os.path.samefile(ws / "j" / "katta.bin", target / "katta.bin")
    assert "havola" in res.output.lower() and "Fayl tiklandi" not in res.output
    os.rmdir(ws / "j")


def test_symlink_recreated(store, ws, bin_):
    (ws / "m.txt").write_text("m", encoding="utf-8")
    link = ws / "l.txt"
    try:
        os.symlink(ws / "m.txt", link)
    except OSError:
        pytest.skip("symlink yaratish huquqi yoʻq")
    store.snapshot_link("s", "t1", link)
    os.unlink(link)
    store.undo("s", workspace=ws)
    assert link.is_symlink() and link.read_text(encoding="utf-8") == "m"


def test_user_edit_after_turn_goes_to_bin(store, ws, bin_):
    f = ws / "a.txt"
    f.write_text("asl", encoding="utf-8")
    store.snapshot("s", "t1", f)
    f.write_text("foydalanuvchi tahriri", encoding="utf-8")
    lines = store.undo("s", workspace=ws)
    assert f.read_text(encoding="utf-8") == "asl"
    assert bin_.contents[f] == b"foydalanuvchi tahriri"
    assert any("joriy versiya Savatga oʻtkazildi" in line for line in lines)


def test_unchanged_file_not_binned(store, ws, bin_):
    f = ws / "a.txt"
    f.write_text("asl", encoding="utf-8")
    store.snapshot("s", "t1", f)
    store.undo("s", workspace=ws)
    assert f.read_text(encoding="utf-8") == "asl" and not bin_


def test_dir_user_edit_goes_to_bin(store, ws, bin_):
    d = ws / "d"
    d.mkdir()
    (d / "a.txt").write_text("asl", encoding="utf-8")
    store.snapshot("s", "t1", d)
    (d / "a.txt").write_text("yangi", encoding="utf-8")
    store.undo("s", workspace=ws)
    assert (d / "a.txt").read_text(encoding="utf-8") == "asl"
    assert bin_.contents[d / "a.txt"] == b"yangi"


def test_bin_failure_keeps_current_version(store, ws, monkeypatch):
    def boom(paths):
        raise OSError("savat yoʻq")

    monkeypatch.setattr(trash, "send_to_recycle_bin", boom)
    f = ws / "a.txt"
    f.write_text("asl", encoding="utf-8")
    store.snapshot("s", "t1", f)
    f.write_text("hozirgi", encoding="utf-8")
    store.undo("s", workspace=ws)
    assert f.read_text(encoding="utf-8") == "hozirgi" and store.failed


def test_turn_size_cap(tmp_path, ws, bin_):
    store = CheckpointStore(tmp_path / "cp", max_turn_bytes=1000)
    paths = []
    for i in range(3):
        p = ws / f"{i}.bin"
        p.write_bytes(b"x" * 400)
        store.snapshot("s", "t1", p)
        paths.append(p)
    manifest = store._manifest(store.root / "s" / "t1")
    assert [m["skipped"] for m in manifest] == [None, None, "katta"]
    lines = store.undo("s", workspace=ws)
    assert any("katta" in line for line in lines)


def test_prune_removes_orphans(store, ws):
    f = ws / "a.txt"
    f.write_text("x", encoding="utf-8")
    store.snapshot("s", "t1", f)
    (store.root / "s" / "yetim").mkdir()
    (store.root / "eski_sessiya" / "t9").mkdir(parents=True)
    store.prune()
    assert not (store.root / "s" / "yetim").exists()
    assert not (store.root / "eski_sessiya").exists()
    assert (store.root / "s" / "t1").is_dir()


def test_corrupt_turns_json_tolerated(store, ws, bin_, capsys):
    f = ws / "a.txt"
    f.write_text("x", encoding="utf-8")
    store.snapshot("s", "t1", f)
    (store.root / "s" / "turns.json").write_text("{buzuq", encoding="utf-8")
    store.prune()
    assert store.undo("s", workspace=ws) == []
    assert "turns.json" in capsys.readouterr().err
    store.snapshot("s", "t2", f)  # yangi navbat baribir ishlaydi
    assert (store.root / "s" / "t2").is_dir()


async def test_non_delete_tool_does_not_snapshot_directory(settings, ws):
    reg = Registry()
    reg.add(yoz_test)
    (ws / "d").mkdir()
    await reg.call("yoz_test", {"path": "d"}, _ctx(settings, ws, "t1"))
    assert not (settings.home / "checkpoints" / "s" / "t1").exists()


async def test_delegate_reuses_parent_turn(settings, ws, bin_):
    reg = _registry()
    reg.add(planning.delegate)
    llm = FakeLLM([
        call_tool("delegate", {"task": "b.txt yoz"}),
        call_tool("write_file", {"path": "b.txt", "content": "b"}),
        say("Yordamchi tayyor."),
        call_tool("write_file", {"path": "a.txt", "content": "a"}),
        say("Tayyor."),
    ])

    def ctx_factory(emit):
        c = _ctx(settings, ws)
        c.emit = emit
        return c

    agent = Agent(settings, llm, reg, ctx_factory, system_prompt=lambda: "SYS")
    [e async for e in agent.run("ikkita fayl yoz")]
    assert (ws / "a.txt").exists() and (ws / "b.txt").exists()
    turns = [p for p in (settings.home / "checkpoints" / "s").iterdir() if p.is_dir()]
    assert len(turns) == 1


# ---------------- Fix round 2: cmd.exe yoʻq, vaqtinchalik oʻqish xatosi ----------------


@win_only
def test_junction_recreated_without_shell_metachar_injection(store, ws, tmp_path, bin_, monkeypatch):
    target = tmp_path / "a&b^c"
    target.mkdir()
    link = ws / "j&x^y"
    from elnazariy.safety import checkpoints

    checkpoints._make_link(link, {"link_target": str(target), "is_junction": True, "is_dir": True})
    store.snapshot_link("s", "t1", link)
    os.rmdir(link)

    def no_process(*a, **k):
        pytest.fail("jarayon ishga tushirilmasligi kerak")

    monkeypatch.setattr(subprocess, "run", no_process)
    monkeypatch.setattr(subprocess, "Popen", no_process)
    lines = store.undo("s", workspace=ws)
    assert link.is_junction() and os.path.samefile(link, target), lines
    assert not (ws / "x^y").exists() and not list(tmp_path.glob("b^c*"))
    os.rmdir(link)


def test_checkpoints_module_has_no_cmd():
    from elnazariy.safety import checkpoints

    src = Path(checkpoints.__file__).read_text(encoding="utf-8")
    assert "subprocess" not in src and "mklink" not in src


def test_transient_turns_read_error_is_not_corruption(store, ws, monkeypatch, capsys):
    f = ws / "a.txt"
    f.write_text("x", encoding="utf-8")
    store.snapshot("s", "t1", f)
    real = Path.read_text

    def flaky(self, *a, **k):
        if self.name == "turns.json":
            raise PermissionError("sharing violation")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", flaky)
    store.prune()
    monkeypatch.setattr(Path, "read_text", real)
    assert (store.root / "s" / "t1").is_dir()  # checkpoint yoʻqolmadi
    assert "turns.json" in capsys.readouterr().err
    assert [t["turn"] for t in store._turns("s")] == ["t1"]


def test_invalid_structure_turns_json_is_corrupt(store, ws, capsys):
    f = ws / "a.txt"
    f.write_text("x", encoding="utf-8")
    store.snapshot("s", "t1", f)
    (store.root / "s" / "turns.json").write_text('{"a": 1}', encoding="utf-8")
    store.prune()
    assert not (store.root / "s" / "t1").exists()
    assert "buzuq" in capsys.readouterr().err


async def test_pdf_export_default_output_is_checkpointed(settings, ws, bin_):
    from elnazariy.tools import docs_extra

    reg = Registry()
    for fn in collect_tools(docs_extra) + collect_tools(undo):
        reg.add(fn)
    (ws / "hisobot.txt").write_text("Salom dunyo hisobot", encoding="utf-8")
    old = b"%PDF-eski-foydalanuvchi-fayli"
    (ws / "hisobot.pdf").write_bytes(old)
    res = await reg.call("pdf_export", {"path": "hisobot.txt"}, _ctx(settings, ws, "t1"))
    assert res.ok, res.output
    assert (ws / "hisobot.pdf").read_bytes() != old
    res = await reg.call("undo_changes", {}, _ctx(settings, ws, "t2"))
    assert res.ok, res.output
    assert (ws / "hisobot.pdf").read_bytes() == old


async def test_word_convert_default_output_is_checkpointed(settings, ws, bin_):
    from docx import Document

    from elnazariy.tools import uzbek

    reg = Registry()
    for fn in collect_tools(uzbek) + collect_tools(undo):
        reg.add(fn)
    d = Document()
    d.add_paragraph("Салом")
    d.save(str(ws / "x.docx"))
    d.save(str(ws / "x_lotin.docx"))
    old = (ws / "x_lotin.docx").read_bytes()
    res = await reg.call("word_convert", {"path": "x.docx", "to": "lotin"}, _ctx(settings, ws, "t1"))
    assert res.ok, res.output
    assert (ws / "x_lotin.docx").read_bytes() != old
    assert (await reg.call("undo_changes", {}, _ctx(settings, ws, "t2"))).ok
    assert (ws / "x_lotin.docx").read_bytes() == old


async def test_move_path_is_undoable(settings, ws, bin_):
    (ws / "h").mkdir()
    (ws / "h" / "a.pdf").write_bytes(b"pdf-a")
    reg = _registry()
    res = await reg.call("move_path", {"paths": ["h/a.pdf"], "dest": "h/arxiv"}, _ctx(settings, ws, "t1"))
    assert res.ok and not (ws / "h" / "a.pdf").exists() and (ws / "h" / "arxiv" / "a.pdf").exists()
    res = await reg.call("undo_changes", {}, _ctx(settings, ws, "t2"))
    assert res.ok, res.output
    assert (ws / "h" / "a.pdf").read_bytes() == b"pdf-a" and not (ws / "h" / "arxiv" / "a.pdf").exists()
