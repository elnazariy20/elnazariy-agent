"""Claude Code intizomi: read-before-write, xatoni avval koʻrish, tekshirmasdan «tayyor» demaslik."""

import pytest

from elnazariy.agent.discipline import (
    ERROR_REPORT,
    missing_imports,
    mostly_rewritten,
    output_notes,
    run_failed,
)
from elnazariy.agent.events import Done, Step
from elnazariy.agent.loop import NUDGES, VERIFY, VERIFY_FAILED, Agent
from elnazariy.tools import files, planning
from elnazariy.tools.registry import (
    Registry,
    ToolContext,
    ToolResult,
    collect_tools,
    tool,
)
from tests.fakes import FakeLLM, call_tool, say

RUNS = []


@tool("run_command", "test", risk="exec", params={"command": "buyruq"})
def fake_run(ctx, command: str) -> ToolResult:
    out = RUNS.pop(0) if RUNS else "[kod 0]\nok"
    return ToolResult(not out.startswith("[kod 1]"), out)


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "main.py").write_text("import json\nprint(json.load(open('s.json'))['port'])\n", encoding="utf-8")
    (tmp_path / "matn.txt").write_text("olma nok olma\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def registry():
    RUNS.clear()
    r = Registry()
    for mod in (files, planning):
        for fn in collect_tools(mod):
            r.add(fn)
    r.add(fake_run)
    return r


def make_agent(settings, ws, llm, registry, lessons=None):
    settings.max_steps = 10
    settings.auto_approve = True

    def ctx_factory(emit):
        async def approve(name, summary):
            return True

        return ToolContext(settings=settings, workspace=ws, session_id="s1", approve=approve, emit=emit)

    return Agent(settings, llm, registry, ctx_factory, system_prompt=lambda: "SYS", lessons=lessons)


async def run(agent, text):
    return [e async for e in agent.run(text)]


def outputs(events):
    return [e.output for e in events if e.type == "tool_end"]


# --- read-before-write ---

async def test_write_over_unread_file_is_refused(settings, ws, registry):
    llm = FakeLLM([call_tool("write_file", {"path": "matn.txt", "content": "boshqa"}), say("Yozildi.")])
    events = await run(make_agent(settings, ws, llm, registry), "matn.txt ni yangila")
    assert "oʻqilmagan" in outputs(events)[0]
    assert (ws / "matn.txt").read_text(encoding="utf-8") == "olma nok olma\n"


async def test_write_after_read_is_allowed(settings, ws, registry):
    llm = FakeLLM([call_tool("read_file", {"path": "matn.txt"}),
                   call_tool("write_file", {"path": "matn.txt", "content": "yangi"}, cid="c2"), say("Yozildi.")])
    await run(make_agent(settings, ws, llm, registry), "matn.txt ni yangila")
    assert (ws / "matn.txt").read_text(encoding="utf-8") == "yangi"


async def test_new_file_and_own_rewrite_allowed(settings, ws, registry):
    llm = FakeLLM([call_tool("write_file", {"path": "b.txt", "content": "1"}),
                   call_tool("write_file", {"path": "b.txt", "content": "2"}, cid="c2"), say("Tayyor.")])
    await run(make_agent(settings, ws, llm, registry), "b.txt yarat")
    assert (ws / "b.txt").read_text(encoding="utf-8") == "2"


async def test_seen_persists_across_turns(settings, ws, registry):
    llm = FakeLLM([call_tool("read_file", {"path": "matn.txt"}), say("Oʻqidim."),
                   call_tool("write_file", {"path": "matn.txt", "content": "x"}), say("Yozildi.")])
    agent = make_agent(settings, ws, llm, registry)
    await run(agent, "matn.txt ni oʻqi")
    await run(agent, "endi yangila")
    assert (ws / "matn.txt").read_text(encoding="utf-8") == "x"


def test_tool_without_seen_keeps_old_behaviour(settings, ws):
    ctx = ToolContext(settings=settings, workspace=ws, session_id="s", approve=None, emit=None)
    assert files.write_file(ctx, "matn.txt", "z").ok


# --- xatoni avval koʻrish ---

async def test_edit_before_reproducing_error_is_refused_once(settings, ws, registry):
    RUNS.append("[kod 1]\nTraceback (most recent call last):\nFileNotFoundError: s.json")
    llm = FakeLLM([
        call_tool("read_file", {"path": "main.py"}),
        call_tool("write_file", {"path": "main.py", "content": "print(8080)\n"}, cid="c2"),
        call_tool("run_command", {"command": "python main.py"}, cid="c3"),
        call_tool("write_file", {"path": "s.json", "content": '{"port": 8080}'}, cid="c4"),
        call_tool("run_command", {"command": "python main.py"}, cid="c5"),
        say("Tuzatildi: s.json yaratildi, dastur 8080 chiqaradi."),
    ])
    events = await run(make_agent(settings, ws, llm, registry), "main.py ishga tushirsam xato beryapti")
    outs = outputs(events)
    assert "Bajarilmadi" in outs[1]
    assert "json" in (ws / "main.py").read_text(encoding="utf-8")  # foydalanuvchi kodi buzilmadi
    assert any(isinstance(e, Step) for e in events)
    assert events[-1].text.startswith("Tuzatildi")


# --- tekshirmasdan «tayyor» demaslik ---

async def test_unverified_code_gets_verify_nudge(settings, ws, registry):
    llm = FakeLLM([call_tool("write_file", {"path": "x.py", "content": "print(1)\n"}), say("Tayyor."),
                   call_tool("run_command", {"command": "python x.py"}), say("Ishga tushirdim: 1 chiqdi.")])
    agent = make_agent(settings, ws, llm, registry)
    events = await run(agent, "x.py yoz")
    assert llm.requests[2][0][-1]["content"] == VERIFY
    assert events[-1].text.startswith("Ishga tushirdim")
    assert all(m.get("content") not in NUDGES for m in agent.history)
    assert agent.last_lessons == ["verify"]


async def test_failed_run_gets_verify_failed_nudge_once(settings, ws, registry):
    RUNS.append("[kod 1]\nTraceback (most recent call last):\nNameError: y")
    llm = FakeLLM([call_tool("write_file", {"path": "x.py", "content": "print(y)\n"}),
                   call_tool("run_command", {"command": "python x.py"}, cid="c2"),
                   say("Tayyor."), say("Xato qoldi: y aniqlanmagan.")])
    agent = make_agent(settings, ws, llm, registry)
    events = await run(agent, "x.py yoz")
    assert llm.requests[3][0][-1]["content"] == VERIFY_FAILED
    assert isinstance(events[-1], Done) and len(llm.requests) == 4
    assert agent.last_lessons == []  # tuzatish ishlamadi — saboq yozilmaydi


async def test_verified_code_no_nudge(settings, ws, registry):
    llm = FakeLLM([call_tool("write_file", {"path": "x.py", "content": "print(1)\n"}),
                   call_tool("run_command", {"command": "python x.py"}, cid="c2"), say("Tayyor, 1 chiqdi.")])
    await run(make_agent(settings, ws, llm, registry), "x.py yoz")
    assert len(llm.requests) == 3


async def test_lessons_go_into_context_message(settings, ws, registry):
    llm = FakeLLM([say("Salom!")])
    agent = make_agent(settings, ws, llm, registry, lessons=lambda q: "Oldingi xatolardan saboq:\n- test")
    await run(agent, "salom")
    assert "saboq" in llm.requests[0][0][1]["content"]


# --- sof yordamchilar ---

@pytest.mark.parametrize("text", ["main.py xato beryapti", "dastur ishlamayapti", "ishga tushmayapti",
                                  "testlarim oʻtmayapti", "Traceback chiqdi", "xatolik chiqyapti"])
def test_error_report_phrases(text):
    assert ERROR_REPORT.search(text)


@pytest.mark.parametrize("text", ["fibonacci.py yoz", "salom", "Excel jadval qil"])
def test_not_error_report(text):
    assert not ERROR_REPORT.search(text)


def test_output_notes_and_failures():
    assert "boʻsh satr" in output_notes("1. '' - 15 marta\n2. olma - 4")
    assert "flask" in output_notes("ModuleNotFoundError: No module named 'flask'")
    assert run_failed(True, "1. '' - 15 marta") and run_failed(True, "2 failed, 1 passed")
    assert not run_failed(True, "3 passed in 0.1s")


def test_missing_imports(tmp_path):
    (tmp_path / "yordam.py").write_text("", encoding="utf-8")
    code = "import json, os\nfrom flask import Flask\nimport yordam\nfrom . import x\n"
    assert missing_imports(code, tmp_path) == ["flask"]


def test_mostly_rewritten():
    old = "import json\n\ndef yukla(yol):\n    with open(yol) as f:\n        return json.load(f)\n"
    assert not mostly_rewritten(old, old.replace("yol", "path"))
    assert mostly_rewritten(old, "from flask import Flask\napp = Flask(__name__)\napp.run(port=8080)\n")


# --- Opus review regressiyalari ---

@pytest.mark.parametrize("text", ["main.py ga error handling qoʻsh", "try/except exception qoʻshib qoʻy",
                                  "terrorizm haqida maqola yoz", "ishga tushmasin deb sozla",
                                  "Excel faylda xatolik bormi tekshir", "xato bormi tekshirib ber"])
def test_error_report_no_false_positive(text):
    assert not ERROR_REPORT.search(text)


@pytest.mark.parametrize("out", ["[kod 0]\nError rate: 0.1", "no Error found", "5 passed, 0 failed"])
def test_successful_runs_not_failed(out):
    assert not run_failed(True, out)


async def test_failed_run_without_code_change_no_nudge(settings, ws, registry):
    RUNS.append("[kod 1]\nTraceback (most recent call last):\nFileNotFoundError: s.json")
    llm = FakeLLM([call_tool("run_command", {"command": "python main.py"}), say("Xato: s.json topilmadi.")])
    await run(make_agent(settings, ws, llm, registry), "main.py ni ishga tushir, qanday xato chiqadi?")
    assert len(llm.requests) == 2


async def test_reproduce_lesson_needs_a_run(settings, ws, registry):
    llm = FakeLLM([call_tool("read_file", {"path": "main.py"}),
                   call_tool("edit_file", {"path": "main.py", "old": "s.json", "new": "t.json"}, cid="c2"),
                   say("Tushunarli."), say("Ishga tushirmadim, kod tahrirlanmadi.")])
    agent = make_agent(settings, ws, llm, registry)
    await run(agent, "main.py xato beryapti")
    assert "reproduce" not in agent.last_lessons
