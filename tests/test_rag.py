import hashlib
import math
import re

import pytest
from docx import Document

from elnazariy.tools import rag
from elnazariy.tools.registry import Registry, ToolContext, collect_tools

DIM = 128


def fake_vec(text: str) -> list[float]:
    v = [0.0] * DIM
    for w in re.findall(r"\w+", text.lower()):
        v[int(hashlib.md5(w.encode()).hexdigest(), 16) % DIM] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


@pytest.fixture
def embed_calls(monkeypatch):
    calls = []

    def factory(settings):
        async def embed(texts):
            calls.append(list(texts))
            return [fake_vec(t) for t in texts]

        return embed

    monkeypatch.setattr(rag, "get_embedder", factory)
    return calls


@pytest.fixture
def ws(tmp_path):
    w = tmp_path / "loyiha"
    w.mkdir()
    (w / "matematika.md").write_text("Kvadrat tenglama diskriminant orqali yechiladi.\nIldizlar formulasi.", encoding="utf-8")
    (w / "oshxona.txt").write_text("Palov uchun guruch sabzi va goʻsht kerak.", encoding="utf-8")
    (w / "server.py").write_text("def ulanish():\n    # maʼlumotlar bazasiga ulanish\n    return connect()\n", encoding="utf-8")
    (w / ".venv").mkdir()
    (w / ".venv" / "yashirin.py").write_text("kvadrat tenglama", encoding="utf-8")
    return w


@pytest.fixture
def call(settings, ws):
    reg = Registry()
    for fn in collect_tools(rag):
        reg.add(fn)

    async def approve(n, s):
        return True

    async def emit(e):
        pass

    ctx = ToolContext(settings, ws, "s", approve, emit)

    async def _call(_tool, **args):
        return await reg.call(_tool, args, ctx)

    return _call


def embedded_files(calls):
    return [t for batch in calls for t in batch]


async def test_index_and_search_finds_relevant_file_first(call, embed_calls):
    r = await call("index_folder")
    assert r.ok and "3 ta fayl" in r.output
    s = await call("search_docs", query="kvadrat tenglama ildizlar")
    assert s.ok
    first = s.output.splitlines()[1]
    assert first.startswith("matematika.md:1")
    assert "yashirin" not in s.output  # .venv o'tkazib yuborildi


async def test_unchanged_files_not_reembedded(call, embed_calls, ws):
    await call("index_folder")
    n1 = len(embedded_files(embed_calls))
    embed_calls.clear()
    r = await call("index_folder")
    assert r.ok and embedded_files(embed_calls) == []
    assert "0 ta yangilandi" in r.output and n1 > 0


async def test_changed_and_deleted_files(call, embed_calls, ws):
    await call("index_folder")
    embed_calls.clear()
    (ws / "oshxona.txt").write_text("Somsa tandirda pishiriladi.", encoding="utf-8")
    import os, time

    os.utime(ws / "oshxona.txt", (time.time() + 5, time.time() + 5))
    (ws / "server.py").unlink()
    await call("index_folder")
    texts = embedded_files(embed_calls)
    assert len(texts) == 1 and "Somsa" in texts[0]
    s = await call("search_docs", query="ulanish bazasi")
    assert "server.py" not in s.output


async def test_docx_is_indexed(call, embed_calls, ws):
    d = Document()
    d.add_paragraph("Yillik hisobot: eksport hajmi oshdi.")
    d.save(ws / "hisobot.docx")
    await call("index_folder")
    s = await call("search_docs", query="eksport hajmi")
    assert s.output.splitlines()[1].startswith("hisobot.docx")


async def test_search_auto_indexes(call, embed_calls):
    s = await call("search_docs", query="palov guruch")
    assert s.ok and "oshxona.txt" in s.output.splitlines()[1]


async def test_outside_workspace_refused(call, tmp_path):
    r = await call("index_folder", path=str(tmp_path.parent))
    assert not r.ok and "Ruxsat" in r.output


async def test_embedding_model_missing_message(call, monkeypatch):
    from elnazariy.llm.ollama import OllamaUnavailable

    def factory(settings):
        async def embed(texts):
            raise OllamaUnavailable("Embedding modeli topilmadi. Yuklab olish uchun: ollama pull nomic-embed-text")

        return embed

    monkeypatch.setattr(rag, "get_embedder", factory)
    r = await call("index_folder")
    assert not r.ok and "ollama pull nomic-embed-text" in r.output


def test_chunking_keeps_line_numbers():
    text = "\n".join(f"qator {i} " + "x" * 50 for i in range(1, 60))
    chunks = rag.chunk_text(text, size=800)
    assert chunks[0][0] == 1 and len(chunks) > 1
    assert all(len(c[1]) <= 900 for c in chunks)
    second_start = chunks[1][0]
    assert f"qator {second_start} " in chunks[1][1]
