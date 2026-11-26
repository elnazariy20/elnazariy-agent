"""Kontekst byudjeti: bir navbatda koʻp katta asbob natijasi + katta xotira oynadan oshmasligi kerak (final review I1)."""

from elnazariy.agent.context import (
    OUTPUT_RESERVE,
    PLACEHOLDER,
    estimate_tokens,
    make_trimmer,
    trim_history,
)
from elnazariy.agent.events import ApprovalRequest
from elnazariy.agent.loop import Agent
from elnazariy.agent.prompt import build_context
from elnazariy.tools.registry import Registry, ToolContext, tool
from tests.fakes import FakeLLM, call_tool, say

NUM_CTX = 16384
FIXED = 9400


@tool("big_read", "katta natija qaytaradi", risk="read", params={"n": "tartib raqami"})
def big_read(ctx, n: int = 0) -> str:
    return f"{n}:" + "m" * 8000


async def test_five_big_results_and_big_memory_fit_context(settings, tmp_path):
    ws = tmp_path / "ish"
    ws.mkdir()
    settings.home.mkdir(parents=True)
    (settings.home / "memory.md").write_text("- xotira satri\n" * 2000, encoding="utf-8")
    (ws / "ELNAZARIY.md").write_text("y" * 20_000, encoding="utf-8")
    settings.max_steps = 8
    reg = Registry()
    reg.add(big_read)

    def ctx_factory(emit):
        async def approve(name, summary):
            await emit(ApprovalRequest(id="a", tool=name, summary=summary))
            return True

        return ToolContext(settings=settings, workspace=ws, session_id="s", approve=approve, emit=emit)

    llm = FakeLLM([call_tool("big_read", {"n": i}) for i in range(5)] + [say("Tayyor, hammasi oʻqildi")])
    agent = Agent(settings, llm, reg, ctx_factory, system_prompt=lambda: "SYS",
                  context=lambda: build_context(settings, ws),
                  trim=make_trimmer(NUM_CTX, FIXED), fixed_tokens=FIXED)
    question = "5 ta faylni oʻqib chiq"
    _ = [e async for e in agent.run(question)]
    assert len(llm.requests) == 6
    for msgs, _tools in llm.requests:
        total = estimate_tokens(msgs[1:]) + FIXED
        assert total <= NUM_CTX - OUTPUT_RESERVE, total
        assert any(m.get("role") == "user" and m["content"].startswith(question) for m in msgs)
    # oxirgi soʻrovda eng yangi natija butun, eng eskilari almashtirilgan
    last = llm.requests[-1][0]
    tools = [m["content"] for m in last if m.get("role") == "tool"]
    assert tools[-1].startswith("4:") and "m" * 1500 in tools[-1]
    assert tools[0] == PLACEHOLDER


def test_trimmer_subtracts_per_step_context():
    h = [{"role": "user", "content": "savol"}] + [
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "t", "arguments": {}}}]}
        if i % 2 == 0 else {"role": "tool", "content": "z" * 6000}
        for i in range(8)
    ]
    trim = make_trimmer(NUM_CTX, FIXED)
    without = estimate_tokens(trim(h, 0))
    with_extra = estimate_tokens(trim(h, 1500))
    assert with_extra <= without
    assert with_extra + 1500 + FIXED <= NUM_CTX - OUTPUT_RESERVE


def test_current_turn_keeps_newest_two_results_when_they_fit():
    h = [{"role": "user", "content": "s"}]
    for i in range(4):
        h += [{"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "t", "arguments": {}}}]},
              {"role": "tool", "content": str(i) * 3000}]
    out = trim_history(h, 2200)
    tools = [m["content"] for m in out if m["role"] == "tool"]
    assert tools[:2] == [PLACEHOLDER, PLACEHOLDER] and tools[-1].startswith("3")
    assert out[0] == h[0]


def test_context_files_capped_combined(settings, tmp_path):
    ws = tmp_path / "w"
    ws.mkdir()
    settings.home.mkdir(parents=True)
    (settings.home / "memory.md").write_text("a" * 9000, encoding="utf-8")
    (ws / "CLAUDE.md").write_text("b" * 9000, encoding="utf-8")
    c = build_context(settings, ws)
    assert len(c) < 4900 + 400
