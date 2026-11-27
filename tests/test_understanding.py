"""Haqiqiy suhbatlardan (2026-11-25) topilgan model kamchiliklari uchun testlar."""

import asyncio

import pytest

from elnazariy.agent.loop import INTERRUPTED, Agent
from elnazariy.agent.prompt import build_context, build_static_prompt
from elnazariy.agent.understand import normalize_request
from elnazariy.tools import files
from elnazariy.tools.paths import resolve_path
from elnazariy.tools.registry import (
    Registry,
    ToolContext,
    ToolResult,
    collect_tools,
    tool,
)
from tests.fakes import FakeLLM, call_tool, say

# ---------------- 1) imlo / og'zaki so'zlarni tushunish ----------------


@pytest.mark.parametrize("raw, expected", [
    ("menga egzeda 10 tahminiy hodimni moish yillik hisobotini qilip ber",
     "menga Excel'da 10 taxminiy xodimni maosh yillik hisobotini qilib ber"),
    ("menga extdan yangi fayil ochib", "menga Excel'dan yangi fayl yaratib"),
    ("exelda ham shu papkasi ochip", "Excel'da ham shu papkasi ochib"),
    ("liboy bitta papka och", "istalgan bitta papka och"),
    ("pydonda robotni uchuch dasturini yozibbber", "Python'da robotni uchish dasturini yozib ber"),
    ("hozir kampyuterda qaysi dasturlar ochiq", "hozir kompyuterda qaysi dasturlar ochiq"),
    ("10 haodimni yillikva oylik moishlarini", "10 xodimni yillik va oylik maoshlarini"),
    ("Egzel fayl", "Excel fayl"),
    ("ish stolida elnazar degan yangi papka och", "ish stolida elnazar degan yangi papka yarat"),
    ("yangi fayil ochip ber", "yangi fayl yaratib ber"),
])
def test_normalize_request_fixes_colloquial_typos(raw, expected):
    assert normalize_request(raw) == expected


@pytest.mark.parametrize("text", [
    "salom", "x^2-5x+6=0 tenglamani yech", "sotuv.csv dan natija.xlsx ga chiqar",
    "`egzeda` nomli o'zgaruvchini top", "D:\\Projects\\liboy\\moish.txt ni o'qi", "next extension",
])
def test_normalize_request_leaves_normal_text_code_and_paths(text):
    assert normalize_request(text) is None


async def test_agent_shows_model_the_understood_meaning(settings, tmp_path):
    llm = FakeLLM([say("Xoʻp, Excel jadval tuzaman.")])
    agent = _agent(settings, tmp_path, llm, _registry())
    [e async for e in agent.run("egzeda jadval qilip ber")]
    user = [m for m in llm.requests[0][0] if m["role"] == "user"][-1]["content"]
    assert user.startswith("Excel'da jadval qilib ber")  # tuzatilgan matn birinchi (fayl nomlari to'g'ri bo'lsin)
    assert "egzeda jadval qilip ber" in user  # asl yozuv ham saqlanadi


# ---------------- so'ralgan son bajarilmasa — eslatma ----------------

@tool("jadval_yoz", "test", risk="write", params={"n": "x"})
def jadval_yoz(ctx, n: int) -> ToolResult:
    return ToolResult(True, f"Yozildi va tekshirildi: a.xlsx › S (sarlavha + {n} ta maʼlumot qatori)")


@pytest.mark.parametrize("request_text, written, warned", [
    ("10 ta xodimning maosh jadvalini tuz", 9, True),
    ("10 ta xodimning maosh jadvalini tuz", 10, False),
    ("2026 yil uchun 12 oylik jadval tuz", 11, False),  # bir nechta son — noaniq, aralashmaymiz
    ("xodimlar jadvalini tuz", 9, False),
    # audit: "yana 3 ta qo'sh" — jami 8 bo'ladi; eslatma modelni asl 5 qatorni o'chirishga undagan edi
    ("unga yana 3 ta mahsulot qoʻsh", 8, False),
    ("jadvalga 3 ta qator qoʻshib ber", 8, False),
])
async def test_requested_count_mismatch_is_flagged(settings, tmp_path, request_text, written, warned):
    r = _registry()
    r.add(jadval_yoz)
    llm = FakeLLM([call_tool("jadval_yoz", {"n": written}), say("Tayyor.")])
    agent = _agent(settings, tmp_path, llm, r)
    ends = [e for e in [e async for e in agent.run(request_text)] if e.type == "tool_end"]
    assert ("soʻragan" in ends[0].output) is warned


# ---------------- 2) takroriy chaqiruv va natijasiz qidiruv ----------------

CALLS = {"n": 0}


@tool("sanoq", "test", risk="read", params={"q": "x"})
def sanoq(ctx, q: str) -> ToolResult:
    CALLS["n"] += 1
    return ToolResult(True, "Hech narsa topilmadi.")


def _registry():
    r = Registry()
    for fn in collect_tools(files):
        r.add(fn)
    r.add(sanoq)
    return r


def _agent(settings, ws, llm, registry):
    settings.max_steps = 8

    def ctx_factory(emit):
        async def approve(name, summary):
            return True

        return ToolContext(settings=settings, workspace=ws, session_id="s", approve=approve, emit=emit)

    return Agent(settings, llm, registry, ctx_factory, system_prompt=lambda: "SYS")


async def test_identical_read_call_is_not_repeated(settings, tmp_path):
    CALLS["n"] = 0
    llm = FakeLLM([call_tool("sanoq", {"q": "egzada"}), call_tool("sanoq", {"q": "egzada"}), say("Topilmadi.")])
    agent = _agent(settings, tmp_path, llm, _registry())
    events = [e async for e in agent.run("qidir")]
    ends = [e for e in events if e.type == "tool_end"]
    assert CALLS["n"] == 1
    assert "allaqachon" in ends[1].output


async def test_fruitless_searches_tell_model_to_stop(settings, tmp_path):
    llm = FakeLLM([call_tool("sanoq", {"q": "a"}), call_tool("sanoq", {"q": "b"}), call_tool("sanoq", {"q": "c"}),
                   say("Topilmadi.")])
    agent = _agent(settings, tmp_path, llm, _registry())
    ends = [e for e in [e async for e in agent.run("qidir")] if e.type == "tool_end"]
    assert "toʻxtat" not in ends[1].output
    assert "toʻxtat" in ends[2].output.lower()


# ---------------- 3) to'xtatilgan navbat yangi buyruqni ko'mib yubormasin ----------------


@tool("kut", "test", risk="read", params={})
async def kut(ctx) -> ToolResult:
    await asyncio.sleep(30)
    return ToolResult(True, "ok")


async def test_cancelled_turn_is_closed_in_history(settings, tmp_path):
    r = _registry()
    r.add(kut)
    agent = _agent(settings, tmp_path, FakeLLM([call_tool("kut", {})]), r)

    async def consume():
        async for _ in agent.run("uzun ish"):
            pass

    t = asyncio.create_task(consume())
    await asyncio.sleep(0.2)
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    assert agent.history[-1] == {"role": "assistant", "content": INTERRUPTED}


async def test_max_steps_turn_is_closed_in_history(settings, tmp_path):
    llm = FakeLLM([call_tool("list_dir", {"path": "."})], repeat_last=True)
    agent = _agent(settings, tmp_path, llm, _registry())
    settings.max_steps = 2
    events = [e async for e in agent.run("x")]
    assert events[-1].type == "error"
    assert agent.history[-1]["role"] == "assistant" and agent.history[-1]["content"] == INTERRUPTED


def test_load_history_repairs_old_unclosed_turns(settings, tmp_path):
    agent = _agent(settings, tmp_path, FakeLLM([]), _registry())
    agent.load_history([
        {"role": "user", "content": "qidir"},
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "glob", "arguments": {}}}]},
        {"role": "tool", "tool_name": "glob", "content": "Hech narsa topilmadi."},
        {"role": "user", "content": "qidirma, oʻzing yarat"},
    ])
    assert [m["role"] for m in agent.history] == ["user", "assistant", "tool", "assistant", "user"]
    assert agent.history[3]["content"] == INTERRUPTED


# ---------------- 4) glob ulkan tizim papkalarini aylanmaydi ----------------


def _ctx(settings, ws):
    async def approve(name, summary):
        return True

    return ToolContext(settings=settings, workspace=ws, session_id="s", approve=approve, emit=None)


def test_glob_skips_appdata_and_hidden_dirs(settings, tmp_path):
    for d in ("AppData/Local/x", ".cache/y", "Hujjatlar/2026"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "AppData/Local/x/a.xlsx").write_text("x")
    (tmp_path / ".cache/y/b.xlsx").write_text("x")
    (tmp_path / "Hujjatlar/2026/c.xlsx").write_text("x")
    (tmp_path / "d.xlsx").write_text("x")
    out = files.glob(_ctx(settings, tmp_path), "**/*.xlsx").output
    assert "c.xlsx" in out and "d.xlsx" in out
    assert "a.xlsx" not in out and "b.xlsx" not in out


def test_glob_pattern_without_double_star_stays_shallow(settings, tmp_path):
    (tmp_path / "ichki").mkdir()
    (tmp_path / "ichki/a.xlsx").write_text("x")
    (tmp_path / "b.xlsx").write_text("x")
    out = files.glob(_ctx(settings, tmp_path), "*.xlsx").output
    assert "b.xlsx" in out and "a.xlsx" not in out
    assert "a.xlsx" in files.glob(_ctx(settings, tmp_path), "ichki/*.xlsx").output


# ---------------- 5) ish stoli, rollar, murojaat ----------------


def test_context_names_desktop_and_documents(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("ELNAZARIY_DESKTOP", str(tmp_path / "Stol"))
    c = build_context(settings, tmp_path)
    assert f"Ish stoli: {tmp_path / 'Stol'}" in c


def test_desktop_is_writable_even_outside_workspace(tmp_path, monkeypatch):
    stol = tmp_path / "Stol"
    stol.mkdir()
    monkeypatch.setenv("ELNAZARIY_DESKTOP", str(stol))
    ws = tmp_path / "ish"
    ws.mkdir()
    assert resolve_path(str(stol / "elnazar"), ws, write=True) == (stol / "elnazar").resolve()
    with pytest.raises(PermissionError):
        resolve_path(str(tmp_path / "boshqa"), ws, write=True)


def test_static_prompt_separates_user_and_assistant_roles():
    p = build_static_prompt([])
    assert "Foydalanuvchi — bu kompyuter egasi" in p
    assert "«siz»" in p
    assert "taxminiy" in p and "oʻzing toʻqib" in p
    assert "system_info" in p
    assert "ish stoli" in p.lower()


def test_annotate_gives_exact_desktop_path_and_name(tmp_path, monkeypatch):
    from elnazariy.agent.understand import annotate

    monkeypatch.setenv("ELNAZARIY_DESKTOP", str(tmp_path / "Stol"))
    a = annotate("ish stolida elnazar degan yangi papka och")
    assert a.startswith("ish stolida elnazar degan yangi papka yarat")
    assert str((tmp_path / "Stol").resolve()) in a
    assert "«elnazar»" in a
    assert annotate("salom") == "salom"


@pytest.mark.parametrize("path, warned", [("elnazar", True), ("{stol}/elnazar", False)])
async def test_write_outside_requested_desktop_is_flagged(settings, tmp_path, monkeypatch, path, warned):
    stol = tmp_path / "Stol"
    stol.mkdir()
    monkeypatch.setenv("ELNAZARIY_DESKTOP", str(stol))
    ws = tmp_path / "ish"
    ws.mkdir()
    llm = FakeLLM([call_tool("make_dir", {"path": path.format(stol=stol)}), say("Tayyor.")])
    agent = _agent(settings, ws, llm, _registry())
    ends = [e for e in [e async for e in agent.run("ish stolida elnazar papkasini yarat")] if e.type == "tool_end"]
    assert ("ish stolida emas" in ends[0].output) is warned


@pytest.mark.parametrize("bad", ["home", "root", "parent"])
def test_misconfigured_desktop_does_not_widen_sandbox(tmp_path, monkeypatch, bad):
    import pathlib

    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    monkeypatch.setattr(pathlib.Path, "home", classmethod(lambda cls: home))
    target = {"home": home, "root": pathlib.Path(home.anchor), "parent": tmp_path}[bad]
    monkeypatch.setenv("ELNAZARIY_DESKTOP", str(target))
    ws = home / "ish"
    ws.mkdir()
    with pytest.raises(PermissionError):
        resolve_path(str(home / "boshqa.txt"), ws, write=True)


def test_context_states_weekday_in_uzbek(settings, tmp_path, monkeypatch):
    # audit: "bugun qaysi kun" — model 2026-11-25 (chorshanba) ni "shanba" dedi
    import datetime as real_dt

    from elnazariy.agent import prompt as prompt_mod

    class D(real_dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 25)

    monkeypatch.setattr(prompt_mod.dt, "date", D)
    assert "2026-11-25 (chorshanba)" in build_context(settings, tmp_path)
