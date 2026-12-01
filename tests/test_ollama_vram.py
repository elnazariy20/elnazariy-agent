import json

import httpx
import respx

from elnazariy.llm.ollama import OllamaClient

MB = 1024 * 1024


def ndjson(*lines):
    return "\n".join(json.dumps(line) for line in lines) + "\n"


async def run(client):
    return [c async for c in client.chat([{"role": "user", "content": "x"}], [])]


def sent(route, i=-1):
    return json.loads(route.calls[i].request.content)["options"]


@respx.mock
async def test_big_model_does_not_force_num_gpu(settings):
    settings.model = "qwen3.5:9b"
    respx.get(f"{settings.ollama_url}/api/tags").respond(
        json={"models": [{"name": "qwen3.5:9b", "size": 6600 * MB}]})
    route = respx.post(f"{settings.ollama_url}/api/chat").respond(content=ndjson({"done": True}))
    await run(OllamaClient(settings))
    assert "num_gpu" not in sent(route)


@respx.mock
async def test_small_model_keeps_num_gpu(settings):
    settings.model = "qwen3.5:4b"
    respx.get(f"{settings.ollama_url}/api/tags").respond(
        json={"models": [{"name": "qwen3.5:4b", "size": 3400 * MB}]})
    route = respx.post(f"{settings.ollama_url}/api/chat").respond(content=ndjson({"done": True}))
    await run(OllamaClient(settings))
    assert sent(route)["num_gpu"] == settings.num_gpu == 99


@respx.mock
async def test_tags_failure_keeps_old_behaviour(settings):
    respx.get(f"{settings.ollama_url}/api/tags").respond(500)
    route = respx.post(f"{settings.ollama_url}/api/chat").respond(content=ndjson({"done": True}))
    await run(OllamaClient(settings))
    assert sent(route)["num_gpu"] == 99


@respx.mock
async def test_size_cached_and_model_switch_recomputed(settings):
    settings.model = "qwen3.5:4b"
    t = respx.get(f"{settings.ollama_url}/api/tags").respond(json={"models": [
        {"name": "qwen3.5:4b", "size": 3400 * MB}, {"name": "qwen3.5:9b", "size": 6600 * MB}]})
    route = respx.post(f"{settings.ollama_url}/api/chat").respond(content=ndjson({"done": True}))
    client = OllamaClient(settings)
    await run(client)
    await run(client)
    assert t.call_count == 1  # model nomi bo'yicha keshlangan
    assert "num_gpu" in sent(route)
    settings.model = "qwen3.5:9b"  # /model bilan almashtirildi
    await run(client)
    assert "num_gpu" not in sent(route)
    assert t.call_count == 2


@respx.mock
async def test_failure_not_cached(settings):
    t = respx.get(f"{settings.ollama_url}/api/tags")
    t.side_effect = [httpx.ConnectError("x"),
                     httpx.Response(200, json={"models": [{"name": settings.model, "size": 9000 * MB}]})]
    route = respx.post(f"{settings.ollama_url}/api/chat").respond(content=ndjson({"done": True}))
    client = OllamaClient(settings)
    await run(client)
    assert "num_gpu" in sent(route)
    await run(client)
    assert "num_gpu" not in sent(route)
