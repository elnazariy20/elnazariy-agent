from pathlib import Path
from typing import Literal

import pytest

from elnazariy.tools.registry import (
    Registry,
    ToolContext,
    ToolResult,
    collect_tools,
    load_plugins,
    tool,
    truncate,
)


def make_ctx(settings, tmp_path, allow=True, asked=None):
    async def approve(name, summary):
        if asked is not None:
            asked.append((name, summary))
        return allow

    async def emit(event):
        pass

    return ToolContext(settings=settings, workspace=tmp_path, session_id="s1", approve=approve, emit=emit)


@tool("echo", "Matnni qaytaradi", risk="read", params={"text": "qaytariladigan matn"})
async def echo(ctx, text: str, times: int = 1) -> str:
    return text * times


@tool("writer", "Yozadi", risk="write")
async def writer(ctx, x: str) -> str:
    return "yozildi " + x


@tool("boom", "Xato beradi", risk="read")
def boom(ctx) -> str:  # sync funksiya ham qo'llab-quvvatlanadi
    raise RuntimeError("portladi")


@tool("typed", "Turlar", risk="read")
async def typed(
    ctx,
    path: str,
    limit: int = 100,
    ratio: float = 0.5,
    flag: bool = False,
    mode: Literal["a", "b"] = "a",
    items: list[str] | None = None,
) -> str:
    return "ok"


@pytest.fixture
def reg():
    r = Registry()
    for fn in (echo, writer, boom, typed):
        r.add(fn)
    return r


async def test_call_ok(reg, settings, tmp_path):
    r = await reg.call("echo", {"text": "ab", "times": 2}, make_ctx(settings, tmp_path))
    assert r == ToolResult(True, "abab")


async def test_unknown_tool_returns_error(reg, settings, tmp_path):
    r = await reg.call("yoq_asbob", {}, make_ctx(settings, tmp_path))
    assert not r.ok and "Nomaʼlum asbob" in r.output and "echo" in r.output


async def test_raw_arguments_return_error_not_raise(reg, settings, tmp_path):
    r = await reg.call("echo", {"_raw": "{bad"}, make_ctx(settings, tmp_path))
    assert not r.ok and "argument" in r.output.lower()


async def test_missing_required_argument(reg, settings, tmp_path):
    r = await reg.call("echo", {}, make_ctx(settings, tmp_path))
    assert not r.ok and "text" in r.output


async def test_string_number_is_coerced_and_extra_args_dropped(reg, settings, tmp_path):
    r = await reg.call("echo", {"text": "x", "times": "3", "keraksiz": 1}, make_ctx(settings, tmp_path))
    assert r.ok and r.output == "xxx"


async def test_bad_number_gives_error(reg, settings, tmp_path):
    r = await reg.call("echo", {"text": "x", "times": "uch"}, make_ctx(settings, tmp_path))
    assert not r.ok and "times" in r.output


async def test_fractional_float_for_int_is_error(reg, settings, tmp_path):
    r = await reg.call("echo", {"text": "x", "times": 2.5}, make_ctx(settings, tmp_path))
    assert not r.ok and "times" in r.output
    r = await reg.call("echo", {"text": "x", "times": 2.0}, make_ctx(settings, tmp_path))
    assert r.ok and r.output == "xx"


async def test_write_tool_asks_and_denied(reg, settings, tmp_path):
    asked = []
    r = await reg.call("writer", {"x": "1"}, make_ctx(settings, tmp_path, allow=False, asked=asked))
    assert not r.ok and "rad etildi" in r.output
    assert asked and asked[0][0] == "writer" and "1" in asked[0][1]


async def test_approval_shows_full_untruncated_arguments(reg, settings, tmp_path):
    asked = []
    long_value = "a" * 500 + " ; rm -rf YASHIRIN\t"
    await reg.call("writer", {"x": long_value}, make_ctx(settings, tmp_path, allow=False, asked=asked))
    summary = asked[0][1]
    assert "YASHIRIN" in summary  # oxiri kesilmagan
    assert "\\t" in summary  # boshqaruv belgilari ko'rinadi


async def test_write_tool_allowed(reg, settings, tmp_path):
    r = await reg.call("writer", {"x": "1"}, make_ctx(settings, tmp_path, allow=True))
    assert r.ok and r.output == "yozildi 1"


async def test_auto_approve_skips_question(reg, settings, tmp_path):
    settings.auto_approve = True
    asked = []
    r = await reg.call("writer", {"x": "1"}, make_ctx(settings, tmp_path, allow=False, asked=asked))
    assert r.ok and asked == []


async def test_read_tool_never_asks(reg, settings, tmp_path):
    asked = []
    await reg.call("echo", {"text": "a"}, make_ctx(settings, tmp_path, asked=asked))
    assert asked == []


async def test_exception_becomes_error_result(reg, settings, tmp_path):
    r = await reg.call("boom", {}, make_ctx(settings, tmp_path))
    assert not r.ok and "portladi" in r.output


def test_schema_from_type_hints(reg):
    schema = {s["function"]["name"]: s for s in reg.schemas()}["typed"]
    p = schema["function"]["parameters"]
    assert schema["type"] == "function"
    assert p["type"] == "object"
    assert p["required"] == ["path"]
    props = p["properties"]
    assert props["path"]["type"] == "string"
    assert props["limit"]["type"] == "integer"
    assert props["ratio"]["type"] == "number"
    assert props["flag"]["type"] == "boolean"
    assert props["mode"] == {"type": "string", "enum": ["a", "b"]}
    assert props["items"]["type"] == "array" and props["items"]["items"]["type"] == "string"


def test_param_descriptions(reg):
    schema = {s["function"]["name"]: s for s in reg.schemas()}["echo"]
    assert schema["function"]["parameters"]["properties"]["text"]["description"] == "qaytariladigan matn"


def test_collect_tools_from_module():
    import sys

    names = [fn.__tool__.name for fn in collect_tools(sys.modules[__name__])]
    assert set(names) == {"echo", "writer", "boom", "typed"}


async def test_add_external(settings, tmp_path):
    r = Registry()

    async def handler(args):
        return "tashqi " + args["q"]

    r.add_external("mcp__x__q", "tashqi asbob", {"type": "object", "properties": {"q": {"type": "string"}}}, "read", handler)
    assert "mcp__x__q" in r.names()
    res = await r.call("mcp__x__q", {"q": "salom"}, make_ctx(settings, tmp_path))
    assert res.ok and res.output == "tashqi salom"


def test_plugin_loaded(tmp_path):
    d = tmp_path / "tools"
    d.mkdir()
    (d / "salom.py").write_text(
        "from elnazariy.tools.registry import tool\n"
        "@tool('salom', 'Salom beradi', risk='read')\n"
        "async def salom(ctx, ism: str) -> str:\n"
        "    return f'Salom, {ism}!'\n",
        encoding="utf-8",
    )
    (d / "buzuq.py").write_text("import yoq_modul\n", encoding="utf-8")
    r = Registry()
    loaded = load_plugins(d, r)
    assert loaded == ["salom"]
    assert "salom" in r.names()


def test_plugin_dir_missing_is_ok(tmp_path):
    assert load_plugins(tmp_path / "yoq", Registry()) == []


def test_truncate():
    assert truncate("a" * 100) == "a" * 100
    t = truncate("a" * 9000)
    assert t.startswith("a" * 8000) and t.endswith("…[kesildi: 1000 belgi]")


async def test_output_is_truncated(reg, settings, tmp_path):
    r = await reg.call("echo", {"text": "a", "times": 9000}, make_ctx(settings, tmp_path))
    assert len(r.output) < 8100
