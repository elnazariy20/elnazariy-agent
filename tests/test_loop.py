import asyncio

import pytest

from elnazariy.agent.events import (
    ApprovalRequest,
    Done,
    Error,
    TodoUpdate,
    ToolEnd,
    ToolStart,
)
from elnazariy.agent.loop import Agent
from elnazariy.tools import files, planning
from elnazariy.tools.registry import Registry, ToolContext, collect_tools, tool
from tests.fakes import DownLLM, FakeLLM, call_tool, say


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "a.py").write_text("print('salom')\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def registry():
    r = Registry()
    for mod in (files, planning):
        for fn in collect_tools(mod):
            r.add(fn)
    return r


def make_agent(settings, ws, llm, registry, allow=True):
    settings.max_steps = 6

    def ctx_factory(emit):
        async def approve(name, summary):
            await emit(ApprovalRequest(id="ap1", tool=name, summary=summary))
            return allow

        return ToolContext(settings=settings, workspace=ws, session_id="s1", approve=approve, emit=emit)

    return Agent(settings, llm, registry, ctx_factory, system_prompt=lambda: "SYS")


async def run(agent, text):
    return [e async for e in agent.run(text)]


async def test_tool_then_answer(settings, ws, registry):
    llm = FakeLLM([call_tool("read_file", {"path": "a.py"}), say("Tayyor: fayl salom chiqaradi")])
    agent = make_agent(settings, ws, llm, registry)
    events = await run(agent, "a.py ni o'qi")
    assert [e.type for e in events] == ["usage", "tool_start", "tool_end", "usage", "text", "done"]
    assert events[2].ok and "salom" in events[2].output
    assert events[-1].text == "Tayyor: fayl salom chiqaradi"
    roles = [m["role"] for m in agent.history]
    assert roles == ["user", "assistant", "tool", "assistant"]
    assert agent.history[2]["tool_name"] == "read_file"
    # LLM ga system prompt + tarix yuborildi
    msgs, tools = llm.requests[1]
    assert msgs[0] == {"role": "system", "content": "SYS"}
    assert any(t["function"]["name"] == "read_file" for t in tools)


async def test_context_is_second_system_message_after_static_prompt(settings, ws, registry):
    # tezlik: [statik prompt + asboblar] kesh uchun birinchi, o'zgaruvchan kontekst keyin
    llm = FakeLLM([say("ok")])
    agent = make_agent(settings, ws, llm, registry)
    agent.context = lambda: "Ish papkasi: X"
    await run(agent, "salom")
    msgs = llm.requests[0][0]
    assert msgs[0] == {"role": "system", "content": "SYS"}
    assert msgs[1] == {"role": "system", "content": "Ish papkasi: X"}
    assert msgs[2] == {"role": "user", "content": "salom"}
    assert agent.history == [{"role": "user", "content": "salom"}, {"role": "assistant", "content": "ok"}]


async def test_final_text_is_normalized(settings, ws, registry):
    agent = make_agent(settings, ws, FakeLLM([say("o'zbek g'oya")]), registry)
    events = await run(agent, "salom")
    assert events[-1].text == "oʻzbek gʻoya"
    # tarixda ham normallashgan matn saqlanadi (ilovani qayta ochganda ham to'g'ri ko'rinsin)
    assert agent.history[-1]["content"] == "oʻzbek gʻoya"


async def test_non_uzbek_answer_is_rewritten_once(settings, ws, registry):
    # eval: model to'satdan turkcha uydirma javob berdi
    llm = FakeLLM([say("Görüntülerin yüklenmesi için bir sorun var. Lütfen sayfayı yenileyin."),
                   say("Papkada projects va plugins bor.")])
    agent = make_agent(settings, ws, llm, registry)
    events = await run(agent, "papkada nima bor?")
    assert events[-1].text == "Papkada projects va plugins bor."
    assert "oʻzbek" in llm.requests[1][0][-1]["content"].lower()  # tuzatish so'rovi yuborildi
    assert [m["role"] for m in agent.history] == ["user", "assistant"]  # tarix toza
    assert agent.history[-1]["content"] == "Papkada projects va plugins bor."


async def test_claimed_fix_without_any_change_is_challenged(settings, ws, registry):
    # eval: model "tuzatdim" dedi, lekin edit_file chaqirmadi — bajarilmagan ishni bajarilgan deb aytdi
    llm = FakeLLM([
        say("Bagni topdim va tuzatdim."),
        call_tool("write_file", {"path": "yangi.txt", "content": "tuzatildi\n"}),
        say("Endi haqiqatan tuzatdim: yangi.txt yaratildi."),
    ])
    settings.auto_approve = True
    agent = make_agent(settings, ws, llm, registry)
    events = await run(agent, "yangi.txt dagi bagni tuzat")
    nudge = llm.requests[1][0][-1]["content"]
    assert nudge.startswith("Sen") and "oʻzgartirmading" in nudge
    assert (ws / "yangi.txt").read_text(encoding="utf-8") == "tuzatildi\n"
    assert events[-1].text.startswith("Endi haqiqatan")
    assert "Bagni topdim va tuzatdim." not in [m.get("content") for m in agent.history]


async def test_claim_after_real_change_is_not_challenged(settings, ws, registry):
    settings.auto_approve = True
    llm = FakeLLM([call_tool("write_file", {"path": "b.txt", "content": "x"}), say("b.txt ni yaratdim.")])
    agent = make_agent(settings, ws, llm, registry)
    events = await run(agent, "b.txt yarat")
    assert len(llm.requests) == 2 and events[-1].text == "b.txt ni yaratdim."


async def test_language_retry_only_once(settings, ws, registry):
    llm = FakeLLM([say("Hello, I can help you with your files today."), say("Sorry, still English answer here.")])
    agent = make_agent(settings, ws, llm, registry)
    events = await run(agent, "x")
    assert isinstance(events[-1], Done) and len(llm.requests) == 2


async def test_unknown_tool_fed_back_and_loop_continues(settings, ws, registry):
    llm = FakeLLM([call_tool("yoq_asbob", {}), say("Kechirasiz, boshqa yo'l bilan qildim")])
    agent = make_agent(settings, ws, llm, registry)
    events = await run(agent, "x")
    end = [e for e in events if isinstance(e, ToolEnd)][0]
    assert not end.ok and "Nomaʼlum asbob" in end.output
    assert isinstance(events[-1], Done)


async def test_max_steps_stops_with_uzbek_error(settings, ws, registry):
    llm = FakeLLM([call_tool("read_file", {"path": "a.py"})], repeat_last=True)
    agent = make_agent(settings, ws, llm, registry)
    events = await run(agent, "x")
    assert isinstance(events[-1], Error) and "qadam" in events[-1].message
    assert sum(isinstance(e, ToolStart) for e in events) == 6


async def test_ollama_unavailable_becomes_error_event(settings, ws, registry):
    agent = make_agent(settings, ws, DownLLM(), registry)
    events = await run(agent, "x")
    assert [e.type for e in events] == ["usage", "error"] and "Ollama" in events[1].message


async def test_unexpected_exception_becomes_error(settings, ws, registry):
    agent = make_agent(settings, ws, FakeLLM([RuntimeError("kutilmagan")]), registry)
    events = await run(agent, "x")
    assert isinstance(events[-1], Error) and "kutilmagan" in events[-1].message


async def test_approval_request_is_emitted_before_tool_end(settings, ws, registry):
    llm = FakeLLM([call_tool("write_file", {"path": "b.txt", "content": "x"}), say("ok")])
    agent = make_agent(settings, ws, llm, registry, allow=False)
    events = await run(agent, "yoz")
    types = [e.type for e in events]
    assert types.index("approval") < types.index("tool_end")
    assert not (ws / "b.txt").exists()


async def test_todo_emits_update(settings, ws, registry):
    items = [{"text": "oʻqish", "status": "bajarildi"}, {"text": "tuzatish", "status": "bajarilmoqda"}]
    llm = FakeLLM([call_tool("todo", {"items": items}), say("davom")])
    agent = make_agent(settings, ws, llm, registry)
    events = await run(agent, "x")
    upd = [e for e in events if isinstance(e, TodoUpdate)]
    assert upd and upd[0].items == items


async def test_todo_rejects_bad_status(settings, ws, registry):
    llm = FakeLLM([call_tool("todo", {"items": [{"text": "a", "status": "boshqa"}]}), say("ok")])
    agent = make_agent(settings, ws, llm, registry)
    events = await run(agent, "x")
    end = [e for e in events if isinstance(e, ToolEnd)][0]
    assert not end.ok and "kutilmoqda" in end.output


async def test_delegate_runs_subagent_without_delegate_tool(settings, ws, registry):
    llm = FakeLLM([
        call_tool("delegate", {"task": "a.py ni oʻqib xulosa ber"}),  # bosh agent
        call_tool("read_file", {"path": "a.py"}, cid="s1"),           # ichki agent
        say("ICHKI: salom chiqaradi"),                                  # ichki agent javobi
        say("Yakun: ichki agent aytdi"),                                # bosh agent
    ])
    agent = make_agent(settings, ws, llm, registry)
    events = await run(agent, "x")
    end = [e for e in events if isinstance(e, ToolEnd) and e.name == "delegate"][0]
    assert end.ok and "ICHKI: salom chiqaradi" in end.output
    sub_tools = [t["function"]["name"] for t in llm.requests[1][1]]
    assert "delegate" not in sub_tools and "read_file" in sub_tools
    assert llm.requests[1][0][1] == {"role": "user", "content": "a.py ni oʻqib xulosa ber"}  # toza tarix
    assert isinstance(events[-1], Done)


async def test_history_persists_between_runs(settings, ws, registry):
    llm = FakeLLM([say("birinchi"), say("ikkinchi")])
    agent = make_agent(settings, ws, llm, registry)
    await run(agent, "1")
    await run(agent, "2")
    msgs = llm.requests[1][0]
    assert [m["content"] for m in msgs if m["role"] == "user"] == ["1", "2"]


async def test_load_history_and_reset(settings, ws, registry):
    agent = make_agent(settings, ws, FakeLLM([]), registry)
    agent.load_history([{"role": "user", "content": "eski"}])
    assert agent.history == [{"role": "user", "content": "eski"}]
    agent.reset()
    assert agent.history == []


async def test_cancel_by_closing_stream(settings, ws, registry):
    @tool("sekin", "sekin", risk="read")
    async def sekin(ctx) -> str:
        await asyncio.sleep(30)
        return "x"

    registry.add(sekin)
    agent = make_agent(settings, ws, FakeLLM([call_tool("sekin", {})]), registry)
    gen = agent.run("x")
    assert (await gen.__anext__()).type == "usage"
    first = await gen.__anext__()
    assert first.type == "tool_start"
    await asyncio.wait_for(gen.aclose(), timeout=2)  # osilib qolmaydi


async def test_usage_event_emitted_each_step(settings, ws, registry):
    settings.num_ctx = 8000
    llm = FakeLLM([call_tool("read_file", {"path": "a.py"}), say("Tayyor: fayl salom chiqaradi")])
    agent = make_agent(settings, ws, llm, registry)
    agent.fixed_tokens = 1000
    events = await run(agent, "a.py ni o'qi")
    usages = [e for e in events if e.type == "usage"]
    assert len(usages) == 2  # har model chaqiruvidan oldin bittadan
    assert all(u.limit == 8000 and u.tokens >= 1000 for u in usages)
    assert usages[1].tokens > usages[0].tokens  # tarix o'sdi
    assert events[0].type == "usage" and usages[0].to_json()["type"] == "usage"


async def test_usage_includes_context_message(settings, ws, registry):
    llm = FakeLLM([say("Tayyor ok")])
    a = make_agent(settings, ws, llm, registry)
    b = make_agent(settings, ws, FakeLLM([say("Tayyor ok")]), registry)
    b.context = lambda: "X" * 3000
    ua = next(e for e in await run(a, "salom") if e.type == "usage")
    ub = next(e for e in await run(b, "salom") if e.type == "usage")
    assert ub.tokens - ua.tokens >= 900
