import json

import httpx
import pytest
import respx

from elnazariy.llm.ollama import ChatChunk, OllamaClient, OllamaUnavailable, ToolCall


def ndjson(*lines):
    return "\n".join(json.dumps(line) for line in lines) + "\n"


async def collect(client, messages=None, tools=None):
    return [c async for c in client.chat(messages or [{"role": "user", "content": "x"}], tools or [])]


@respx.mock
async def test_streams_text_and_tool_calls(settings):
    respx.post(f"{settings.ollama_url}/api/chat").respond(
        content=ndjson(
            {"message": {"role": "assistant", "content": "Sal"}, "done": False},
            {"message": {"role": "assistant", "content": "om"}, "done": False},
            {"message": {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "read_file", "arguments": {"path": "a.py"}}}]}, "done": False},
            {"message": {"role": "assistant", "content": ""}, "done": True},
        )
    )
    chunks = await collect(OllamaClient(settings))
    assert all(isinstance(c, ChatChunk) for c in chunks)
    assert "".join(c.text for c in chunks) == "Salom"
    calls = [tc for c in chunks for tc in c.tool_calls]
    assert len(calls) == 1 and isinstance(calls[0], ToolCall)
    assert calls[0].name == "read_file" and calls[0].arguments == {"path": "a.py"}
    assert calls[0].id
    assert chunks[-1].done


@respx.mock
async def test_request_body_has_model_ctx_tools(settings):
    route = respx.post(f"{settings.ollama_url}/api/chat").respond(content=ndjson({"done": True}))
    tools = [{"type": "function", "function": {"name": "t", "description": "d", "parameters": {}}}]
    await collect(OllamaClient(settings), tools=tools)
    body = json.loads(route.calls.last.request.content)
    assert body["model"] == "qwen3.5:4b"
    assert body["stream"] is True
    assert body["options"]["num_ctx"] == settings.num_ctx
    assert body["keep_alive"] == settings.keep_alive == "2h"
    assert body["tools"] == tools
    assert body["think"] is settings.think
    # o'lchangan: num_gpu=99 → 100% GPU, 31.6 tok/s (50/50 bo'linishda 10 tok/s)
    assert body["options"]["num_gpu"] == 99
    assert body["options"]["temperature"] == 0.6
    assert body["options"]["top_p"] == 0.8 and body["options"]["top_k"] == 20


@respx.mock
async def test_gpu_out_of_memory_retries_without_num_gpu(settings):
    route = respx.post(f"{settings.ollama_url}/api/chat")
    route.side_effect = [
        httpx.Response(500, json={"error": "CUDA error: out of memory"}),
        httpx.Response(200, content=ndjson({"message": {"content": "ok"}}, {"done": True})),
    ]
    client = OllamaClient(settings)
    chunks = await collect(client)
    assert "".join(c.text for c in chunks) == "ok"
    second = json.loads(route.calls[1].request.content)
    assert "num_gpu" not in second["options"]
    # keyingi so'rovlar ham to'liq GPU'ni qayta urinmaydi
    assert client.gpu_fallback is True


@respx.mock
async def test_thinking_is_separated(settings):
    respx.post(f"{settings.ollama_url}/api/chat").respond(
        content=ndjson({"message": {"content": "", "thinking": "hmm"}}, {"message": {"content": "ok"}}, {"done": True})
    )
    chunks = await collect(OllamaClient(settings))
    assert "".join(c.thinking for c in chunks) == "hmm"
    assert "".join(c.text for c in chunks) == "ok"


@respx.mock
async def test_string_arguments_are_parsed(settings):
    respx.post(f"{settings.ollama_url}/api/chat").respond(
        content=ndjson(
            {"message": {"tool_calls": [{"function": {"name": "f", "arguments": '{"path": "oʻ.py"}'}}]}},
            {"message": {"tool_calls": [{"function": {"name": "g", "arguments": "{buzuq"}}]}},
            {"done": True},
        )
    )
    calls = [tc for c in await collect(OllamaClient(settings)) for tc in c.tool_calls]
    assert calls[0].arguments == {"path": "oʻ.py"}
    assert calls[1].arguments == {"_raw": "{buzuq"}


@respx.mock
async def test_unavailable_message_is_uzbek(settings, monkeypatch):
    from elnazariy.llm import ollama as mod

    monkeypatch.setattr(mod, "_start_ollama_server", lambda: False)
    respx.get(f"{settings.ollama_url}/api/version").mock(side_effect=httpx.ConnectError("x"))
    respx.post(f"{settings.ollama_url}/api/chat").mock(side_effect=httpx.ConnectError("x"))
    with pytest.raises(OllamaUnavailable, match="Ollama ishlamayapti"):
        await collect(OllamaClient(settings))


@respx.mock
async def test_missing_model_suggests_pull(settings):
    respx.post(f"{settings.ollama_url}/api/chat").respond(
        404, json={"error": 'model "qwen3.5:4b" not found, try pulling it first'}
    )
    with pytest.raises(OllamaUnavailable, match="ollama pull qwen3.5:4b"):
        await collect(OllamaClient(settings))


@respx.mock
async def test_error_inside_stream_raises(settings):
    respx.post(f"{settings.ollama_url}/api/chat").respond(
        content=ndjson({"message": {"content": "a"}}, {"error": "out of memory"})
    )
    with pytest.raises(OllamaUnavailable, match="out of memory"):
        await collect(OllamaClient(settings))


@respx.mock
async def test_warmup_fills_cache_with_one_token(settings):
    route = respx.post(f"{settings.ollama_url}/api/chat").respond(json={"done": True, "message": {"content": ""}})
    tools = [{"type": "function", "function": {"name": "t", "description": "d", "parameters": {}}}]
    await OllamaClient(settings).warmup([{"role": "system", "content": "SYS"}], tools)
    body = json.loads(route.calls.last.request.content)
    assert body["stream"] is False and body["options"]["num_predict"] == 1
    assert body["tools"] == tools and body["messages"][0]["content"] == "SYS"
    assert body["options"]["num_ctx"] == settings.num_ctx  # boshqa num_ctx keshni ishlatmaydi


@respx.mock
async def test_warmup_never_raises(settings):
    respx.post(f"{settings.ollama_url}/api/chat").mock(side_effect=httpx.ConnectError("x"))
    assert await OllamaClient(settings).warmup([], []) is False


@respx.mock
async def test_embed(settings):
    route = respx.post(f"{settings.ollama_url}/api/embed").respond(
        json={"embeddings": [[0.1, 0.2], [0.3, 0.4]]}
    )
    vecs = await OllamaClient(settings).embed(["a", "b"])
    assert vecs == [[0.1, 0.2], [0.3, 0.4]]
    body = json.loads(route.calls.last.request.content)
    assert body == {"model": "nomic-embed-text", "input": ["a", "b"]}


@respx.mock
async def test_ensure_ollama_ok_when_running(settings):
    from elnazariy.llm.ollama import ensure_ollama

    respx.get(f"{settings.ollama_url}/api/version").respond(json={"version": "0.40.16"})
    await ensure_ollama(settings)  # xatosiz


@respx.mock
async def test_ensure_ollama_starts_server_then_fails_cleanly(settings, monkeypatch):
    from elnazariy.llm import ollama as mod

    respx.get(f"{settings.ollama_url}/api/version").mock(side_effect=httpx.ConnectError("x"))
    started = []
    monkeypatch.setattr(mod, "_start_ollama_server", lambda: started.append(1) or True)
    with pytest.raises(OllamaUnavailable, match="Ollama ishlamayapti"):
        await mod.ensure_ollama(settings, wait_seconds=0.2)
    assert started == [1]


@respx.mock
async def test_chat_restarts_ollama_if_it_died(settings, monkeypatch):
    """Server ishlab turganda Ollama yopilsa — o'zi qayta yoqib, xabarni yana yuboradi."""
    from elnazariy.llm import ollama as mod

    started = []
    up = {"v": False}
    monkeypatch.setattr(mod, "_start_ollama_server", lambda: started.append(1) or up.update(v=True) or True)

    def version(request):
        return httpx.Response(200, json={"version": "x"}) if up["v"] else (_ for _ in ()).throw(httpx.ConnectError("x"))

    respx.get(f"{settings.ollama_url}/api/version").mock(side_effect=version)
    calls = []

    def chat(request):
        calls.append(1)
        if not up["v"]:
            raise httpx.ConnectError("x")  # Ollama yopilgan
        return httpx.Response(200, text=ndjson({"message": {"content": "salom"}, "done": True}))

    respx.post(f"{settings.ollama_url}/api/chat").mock(side_effect=chat)
    chunks = await collect(OllamaClient(settings))
    assert "".join(c.text for c in chunks) == "salom"
    assert started == [1] and len(calls) == 2


@respx.mock
async def test_embed_restarts_ollama_if_it_died(settings, monkeypatch):
    from elnazariy.llm import ollama as mod

    monkeypatch.setattr(mod, "_start_ollama_server", lambda: True)
    respx.get(f"{settings.ollama_url}/api/version").respond(json={"version": "x"})
    n = []

    def emb(request):
        n.append(1)
        if len(n) == 1:
            raise httpx.ConnectError("x")
        return httpx.Response(200, json={"embeddings": [[0.1]]})

    respx.post(f"{settings.ollama_url}/api/embed").mock(side_effect=emb)
    assert await OllamaClient(settings).embed(["a"]) == [[0.1]]
