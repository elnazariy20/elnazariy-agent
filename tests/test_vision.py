import base64
import io
import json

import httpx
import pytest
import respx
from PIL import Image

from elnazariy.agent.loop import Agent
from elnazariy.llm.ollama import OllamaClient, prepare_messages
from elnazariy.tools import vision
from elnazariy.tools.registry import Registry, ToolContext, collect_tools
from tests.fakes import FakeLLM, call_tool, say


def make_png(path, size=(64, 48), color=(200, 30, 30)):
    Image.new("RGB", size, color).save(path)
    return path


# ---------- Ollama: rasmlarni tayyorlash ----------

def test_last_user_image_encoded_older_replaced_by_note(tmp_path):
    a = make_png(tmp_path / "eski.png")
    b = make_png(tmp_path / "yangi.png")
    msgs = [
        {"role": "user", "content": "birinchi", "images": [str(a)]},
        {"role": "assistant", "content": "ok"},
        {"role": "user", "content": "bu nima?", "images": [str(b)]},
    ]
    out = prepare_messages(msgs)
    assert "images" not in out[0] and "eski.png" in out[0]["content"]  # eski rasm qayta yuborilmaydi
    img = base64.b64decode(out[2]["images"][0])
    assert Image.open(io.BytesIO(img)).size == (64, 48)
    assert msgs[2]["images"] == [str(b)]  # asl tarix o'zgarmaydi


def test_big_image_is_downscaled(tmp_path):
    p = make_png(tmp_path / "katta.png", size=(3000, 2000))
    out = prepare_messages([{"role": "user", "content": "x", "images": [str(p)]}])
    w, h = Image.open(io.BytesIO(base64.b64decode(out[0]["images"][0]))).size
    assert max(w, h) <= 1024 and abs(w / h - 1.5) < 0.02


def test_missing_image_becomes_note(tmp_path):
    out = prepare_messages([{"role": "user", "content": "x", "images": [str(tmp_path / "yoq.png")]}])
    assert "images" not in out[0] and "topilmadi" in out[0]["content"]


@respx.mock
async def test_client_sends_base64_images(settings, tmp_path):
    p = make_png(tmp_path / "r.png")
    route = respx.post(f"{settings.ollama_url}/api/chat").respond(content=json.dumps({"done": True}) + "\n")
    async for _ in OllamaClient(settings).chat([{"role": "user", "content": "x", "images": [str(p)]}], []):
        pass
    body = json.loads(route.calls.last.request.content)
    assert len(body["messages"][0]["images"]) == 1 and len(body["messages"][0]["images"][0]) > 50


# ---------- Agent: rasm bilan xabar ----------

async def test_agent_run_with_images(settings, tmp_path):
    p = make_png(tmp_path / "r.png")
    llm = FakeLLM([say("Qizil kvadrat")])

    def ctx_factory(emit):
        async def approve(n, s):
            return True

        return ToolContext(settings, tmp_path, "s", approve, emit)

    agent = Agent(settings, llm, Registry(), ctx_factory, system_prompt=lambda: "SYS")
    events = [e async for e in agent.run("bu nima?", images=[str(p)])]
    assert events[-1].text == "Qizil kvadrat"
    assert agent.history[0] == {"role": "user", "content": "bu nima?", "images": [str(p)]}
    assert llm.requests[0][0][-1]["images"] == [str(p)]


# ---------- view_image asbobi ----------

@pytest.fixture
def setup(settings, tmp_path):
    reg = Registry()
    for fn in collect_tools(vision):
        reg.add(fn)
    llm = FakeLLM([say("Rasmda qizil kvadrat bor")])

    class FakeAgent:
        pass

    agent = FakeAgent()
    agent.llm = llm

    async def approve(n, s):
        return True

    async def emit(e):
        pass

    ctx = ToolContext(settings, tmp_path, "s", approve, emit, agent=agent)
    return reg, ctx, llm, tmp_path


async def test_view_image_asks_model_with_image(setup):
    reg, ctx, llm, ws = setup
    make_png(ws / "chizma.png")
    r = await reg.call("view_image", {"path": "chizma.png", "question": "Rangi qanday?"}, ctx)
    assert r.ok and "qizil kvadrat" in r.output
    msg = llm.requests[0][0][-1]
    assert msg["images"] == [str((ws / "chizma.png").resolve())] and "Rangi qanday?" in msg["content"]
    assert llm.requests[0][1] == []  # ichki so'rovda asbob yo'q


@pytest.mark.parametrize("name, err", [("yoq.png", "topilmadi"), ("matn.txt", "rasm emas")])
async def test_view_image_errors(setup, name, err):
    reg, ctx, llm, ws = setup
    (ws / "matn.txt").write_text("x", encoding="utf-8")
    r = await reg.call("view_image", {"path": name}, ctx)
    assert not r.ok and err in r.output


async def test_view_image_outside_workspace(setup, tmp_path_factory):
    reg, ctx, llm, ws = setup
    other = make_png(tmp_path_factory.mktemp("tashqi") / "r.png")
    r = await reg.call("view_image", {"path": str(other)}, ctx)
    assert not r.ok and "Ruxsat" in r.output
