import json
import sys
from pathlib import Path

import pytest

from elnazariy.mcp_client import McpManager, safe_name
from elnazariy.tools.registry import Registry, ToolContext

SERVER = Path(__file__).parent / "fixtures" / "mcp_echo_server.py"


def write_config(path: Path, servers: dict) -> Path:
    path.write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    return path


def ctx(settings, tmp_path, asked):
    async def approve(n, s):
        asked.append(n)
        return True

    async def emit(e):
        pass

    return ToolContext(settings, tmp_path, "s", approve, emit)


@pytest.fixture
async def manager(tmp_path):
    cfg = write_config(tmp_path / "mcp.json", {
        "echo": {"command": sys.executable, "args": [str(SERVER)]},
        "oqish": {"command": sys.executable, "args": [str(SERVER)], "risk": "read"},
        "buzuq": {"command": "yoq_dastur_12345"},
    })
    reg = Registry()
    m = McpManager(cfg, reg)
    await m.start(timeout=60)
    yield m, reg
    await m.stop()


async def test_status_ok_and_broken(manager):
    m, _ = manager
    st = m.status()
    assert st["echo"] == "ulangan" and st["oqish"] == "ulangan"
    assert st["buzuq"].startswith("xato")


async def test_tools_registered_and_callable(manager, settings, tmp_path):
    m, reg = manager
    assert "mcp__echo__salom" in reg.names()
    asked = []
    r = await reg.call("mcp__echo__salom", {"ism": "Ali"}, ctx(settings, tmp_path, asked))
    assert r.ok and r.output == "Salom, Ali!"
    assert asked == ["mcp__echo__salom"]  # standart xavf: exec — ruxsat so'raladi


async def test_tool_error_is_reported(manager, settings, tmp_path):
    _, reg = manager
    r = await reg.call("mcp__echo__bol", {"a": 1, "b": 0}, ctx(settings, tmp_path, []))
    assert not r.ok and "nolga" in r.output


async def test_risk_read_from_config(manager, settings, tmp_path):
    _, reg = manager
    asked = []
    r = await reg.call("mcp__oqish__bol", {"a": 6, "b": 3}, ctx(settings, tmp_path, asked))
    assert r.ok and r.output.startswith("2") and asked == []


async def test_schema_passed_through(manager):
    _, reg = manager
    schema = {s["function"]["name"]: s for s in reg.schemas()}["mcp__echo__salom"]["function"]
    assert schema["parameters"]["properties"]["ism"]["type"] == "string"
    assert "Salom" in schema["description"]


async def test_stop_removes_tools(tmp_path):
    cfg = write_config(tmp_path / "mcp.json", {"echo": {"command": sys.executable, "args": [str(SERVER)]}})
    reg = Registry()
    m = McpManager(cfg, reg)
    await m.start(timeout=60)
    assert "mcp__echo__salom" in reg.names()
    await m.stop()
    assert not [n for n in reg.names() if n.startswith("mcp__")]


async def test_missing_or_broken_config(tmp_path):
    reg = Registry()
    m = McpManager(tmp_path / "yoq.json", reg)
    await m.start()
    assert m.status() == {}
    (tmp_path / "b.json").write_text("{buzuq", encoding="utf-8")
    m2 = McpManager(tmp_path / "b.json", reg)
    await m2.start()
    assert m2.status() == {"mcp.json": "xato: JSON notoʻgʻri"}


def test_safe_name():
    assert safe_name("my server.v2") == "my_server_v2"
    assert safe_name("blender") == "blender"
