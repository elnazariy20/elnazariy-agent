import json

import pytest
from fastapi.testclient import TestClient

from elnazariy.runtime import build_registry
from elnazariy.server.app import create_app
from elnazariy.store import SessionStore
from elnazariy.tools import files
from elnazariy.tools.registry import Registry, collect_tools
from tests.fakes import FakeLLM, call_tool, say

HOST = {"host": "127.0.0.1:8765"}


class LocalClient(TestClient):
    """Starlette TestClient WebSocket'da Host=testserver yuboradi; haqiqiy mijoz 127.0.0.1:port yuboradi."""

    def websocket_connect(self, url, *args, headers=None, **kwargs):
        return super().websocket_connect(url, *args, headers={**HOST, **(headers or {})}, **kwargs)


@pytest.fixture
def ws_dir(tmp_path):
    d = tmp_path / "ish"
    d.mkdir()
    (d / "a.py").write_text("print('salom')\n", encoding="utf-8")
    return d


@pytest.fixture
def env(settings, tmp_path):
    store = SessionStore(tmp_path / "e.db")
    llm = FakeLLM([])
    registry = Registry()
    for fn in collect_tools(files):
        registry.add(fn)

    from elnazariy.runtime import default_agent_factory

    real_factory = default_agent_factory(settings, registry)

    def agent_factory(session, sess_settings, approve):
        agent = real_factory(session, sess_settings, approve)  # haqiqiy ctx/approve ulanishi
        agent.llm = llm
        agent.system_prompt = lambda: "SYS"
        return agent

    app = create_app(settings, store, agent_factory, registry=registry)
    client = LocalClient(app, base_url="http://127.0.0.1:8765")
    return client, store, llm


def collect_until(ws, end_types=("done", "error"), limit=50):
    out = []
    for _ in range(limit):
        m = ws.receive_json()
        out.append(m)
        if m["type"] in end_types:
            break
    return out


def test_health(env, settings):
    client, _, _ = env
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["model"] == settings.model


def test_create_session_broadcasts_to_events(env, ws_dir):
    client, store, _ = env
    with client.websocket_connect("/ws/events") as ev:
        r = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "terminal"})
        assert r.status_code == 200
        sid = r.json()["id"]
        msg = ev.receive_json()
        assert msg["type"] == "session_created" and msg["session"]["id"] == sid
    assert [s["id"] for s in client.get("/api/sessions").json()] == [sid]


def test_create_session_bad_workspace(env, tmp_path):
    client, _, _ = env
    r = client.post("/api/sessions", json={"workspace": str(tmp_path / "yoq"), "source": "app"})
    assert r.status_code == 400 and "topilmadi" in r.json()["detail"]


def test_two_clients_receive_same_events_and_history_saved(env, ws_dir):
    client, store, llm = env
    llm.script += [call_tool("read_file", {"path": "a.py"}), say("Fayl salom chiqaradi")]
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with client.websocket_connect(f"/ws/{sid}") as a, client.websocket_connect(f"/ws/{sid}") as b:
        assert a.receive_json()["type"] == "history"
        assert b.receive_json()["type"] == "history"
        a.send_json({"type": "user", "text": "a.py ni oʻqi"})
        ea, eb = collect_until(a), collect_until(b)
    assert [m["type"] for m in ea] == [m["type"] for m in eb]
    assert ea[0] == {"type": "user_echo", "text": "a.py ni oʻqi"}
    assert ea[-1]["type"] == "done" and ea[-1]["text"] == "Fayl salom chiqaradi"
    roles = [m["role"] for m in store.messages(sid)]
    assert roles == ["user", "assistant", "tool", "assistant"]
    assert store.get(sid).title == "a.py ni oʻqi"


def test_history_on_reconnect(env, ws_dir):
    client, store, llm = env
    llm.script += [say("birinchi javob")]
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "user", "text": "salom"})
        collect_until(a)
    with client.websocket_connect(f"/ws/{sid}") as a:
        h = a.receive_json()
        assert h["type"] == "history" and [m["content"] for m in h["messages"]] == ["salom", "birinchi javob"]
        assert h["session"]["id"] == sid and h["busy"] is False


def test_approval_comes_after_tool_start(env, ws_dir):
    client, store, llm = env
    llm.script += [call_tool("write_file", {"path": "o.txt", "content": "x"}), say("ok")]
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "user", "text": "yoz"})
        msgs = collect_until(a, end_types=("approval",))
        assert [m["type"] for m in msgs] == ["user_echo", "usage", "tool_start", "approval"]
        a.send_json({"type": "approve", "id": msgs[-1]["id"], "allow": False})
        collect_until(a)


def test_approval_denied(env, ws_dir):
    client, store, llm = env
    llm.script += [call_tool("write_file", {"path": "b.txt", "content": "x"}), say("bekor qilindi")]
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "user", "text": "yoz"})
        msgs = collect_until(a, end_types=("approval",))
        ap = msgs[-1]
        assert ap["tool"] == "write_file" and "b.txt" in ap["summary"]
        a.send_json({"type": "approve", "id": ap["id"], "allow": False})
        rest = collect_until(a)
    end = [m for m in rest if m["type"] == "tool_end"][0]
    assert end["ok"] is False and "rad etildi" in end["output"]
    assert not (ws_dir / "b.txt").exists()


def test_approval_allowed(env, ws_dir):
    client, store, llm = env
    llm.script += [call_tool("write_file", {"path": "b.txt", "content": "x"}), say("yozildi")]
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "user", "text": "yoz"})
        ap = collect_until(a, end_types=("approval",))[-1]
        a.send_json({"type": "approve", "id": ap["id"], "allow": True})
        collect_until(a)
    assert (ws_dir / "b.txt").read_text(encoding="utf-8") == "x"


def test_auto_command_skips_approval(env, ws_dir):
    client, store, llm = env
    llm.script += [call_tool("write_file", {"path": "c.txt", "content": "y"}), say("ok")]
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "command", "name": "avto", "arg": True})
        assert a.receive_json() == {"type": "settings", "auto_approve": True, "model": "qwen3.5:4b"}
        a.send_json({"type": "user", "text": "yoz"})
        msgs = collect_until(a)
    assert "approval" not in [m["type"] for m in msgs]
    assert (ws_dir / "c.txt").exists()


def test_busy_rejects_second_message(env, ws_dir):
    client, store, llm = env
    llm.script += [call_tool("write_file", {"path": "d.txt", "content": "z"}), say("ok")]
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "user", "text": "birinchi"})
        ap = collect_until(a, end_types=("approval",))[-1]
        a.send_json({"type": "user", "text": "ikkinchi"})
        err = a.receive_json()
        assert err["type"] == "error" and "band" in err["message"]
        a.send_json({"type": "approve", "id": ap["id"], "allow": False})
        collect_until(a)


def test_stop_command(env, ws_dir):
    client, store, llm = env
    llm.script += [call_tool("write_file", {"path": "e.txt", "content": "z"})]
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "user", "text": "yoz"})
        collect_until(a, end_types=("approval",))
        a.send_json({"type": "command", "name": "stop"})
        msgs = collect_until(a)
        assert msgs[-1]["type"] == "error" and "toʻxtatildi" in msgs[-1]["message"].lower()
    # tarix saqlangan (user xabari bor)
    assert store.messages(sid)[0]["content"] == "yoz"


def test_rename_and_delete(env, ws_dir):
    client, store, _ = env
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    assert client.patch(f"/api/sessions/{sid}", json={"title": "Yangi nom"}).status_code == 200
    assert store.get(sid).title == "Yangi nom"
    assert client.delete(f"/api/sessions/{sid}").status_code == 200
    assert store.get(sid) is None


def test_unknown_session_ws_closes(env):
    client, _, _ = env
    with client.websocket_connect("/ws/yoq") as a:
        m = a.receive_json()
        assert m["type"] == "error" and "topilmadi" in m["message"]


def test_tools_and_skills_endpoints(env):
    client, _, _ = env
    tools = client.get("/api/tools").json()
    assert {"name": "read_file", "risk": "read", "source": "ichki"}.items() <= tools[[t["name"] for t in tools].index("read_file")].items()
    skills = client.get("/api/skills").json()
    assert any(s["name"] == "excel-tahlil" for s in skills)


def test_mcp_config_roundtrip(env, settings):
    client, _, _ = env
    assert client.get("/api/mcp").json() == {"text": '{\n  "mcpServers": {}\n}'}
    good = json.dumps({"mcpServers": {"b": {"command": "x"}}})
    assert client.put("/api/mcp", json={"text": good}).status_code == 200
    assert json.loads((settings.home / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]["b"]["command"] == "x"
    bad = client.put("/api/mcp", json={"text": "{buzuq"})
    assert bad.status_code == 400


def test_ask_endpoint(env, ws_dir):
    client, store, llm = env
    llm.script += [say("Toshkent poytaxt")]
    r = client.post("/api/ask", json={"text": "Poytaxt?", "workspace": str(ws_dir)})
    assert r.status_code == 200 and r.json()["text"] == "Toshkent poytaxt"
    assert store.get(r.json()["session_id"]).source == "jarvis"


def test_ask_denies_approval_when_no_client(env, ws_dir):
    client, store, llm = env
    llm.script += [call_tool("write_file", {"path": "j.txt", "content": "x"}), say("yozolmadim")]
    r = client.post("/api/ask", json={"text": "yoz", "workspace": str(ws_dir)})
    assert r.json()["text"] == "yozolmadim" and not (ws_dir / "j.txt").exists()


def test_models_endpoint(env, settings):
    import respx

    client, _, _ = env
    with respx.mock(assert_all_mocked=False, assert_all_called=False) as m:
        m.route(host="testserver").pass_through()
        m.route(host="127.0.0.1", port=8765).pass_through()
        m.get(f"{settings.ollama_url}/api/tags").respond(json={"models": [
            {"name": "qwen3.5:4b", "size": 3_300_000_000}, {"name": "nomic-embed-text", "size": 270_000_000}]})
        r = client.get("/api/models")
    assert r.status_code == 200
    data = r.json()
    assert data["current"] == "qwen3.5:4b"
    assert {"name": "qwen3.5:4b", "size_gb": 3.3} in data["models"]


def test_models_endpoint_ollama_down(env, settings):
    import httpx
    import respx

    client, _, _ = env
    with respx.mock(assert_all_mocked=False, assert_all_called=False) as m:
        m.route(host="testserver").pass_through()
        m.route(host="127.0.0.1", port=8765).pass_through()
        m.get(f"{settings.ollama_url}/api/tags").mock(side_effect=httpx.ConnectError("x"))
        r = client.get("/api/models")
    assert r.status_code == 200 and r.json()["models"] == [] and "Ollama" in r.json()["error"]


def test_mcp_status_without_manager(env):
    client, _, _ = env
    assert client.get("/api/mcp/status").json() == {}


def test_mcp_manager_lifecycle_and_status(settings, tmp_path):
    from elnazariy.runtime import default_agent_factory

    calls = []

    class FakeMcp:
        async def start(self, timeout=30):
            calls.append("start")

        async def stop(self):
            calls.append("stop")

        def status(self):
            return {"blender": "ulangan"}

    registry = Registry()
    app = create_app(settings, SessionStore(tmp_path / "m.db"), default_agent_factory(settings, registry),
                     registry=registry, mcp=FakeMcp())
    with LocalClient(app, base_url="http://127.0.0.1:8765") as client:
        assert calls == ["start"]
        assert client.get("/api/mcp/status").json() == {"blender": "ulangan"}
    assert calls == ["start", "stop"]


def test_warmup_runs_in_background_on_startup(settings, tmp_path):
    from elnazariy.runtime import default_agent_factory

    called = []

    async def warmup():
        called.append(1)

    registry = Registry()
    app = create_app(settings, SessionStore(tmp_path / "w.db"), default_agent_factory(settings, registry),
                     registry=registry, warmup=warmup)
    with LocalClient(app, base_url="http://127.0.0.1:8765") as client:
        assert client.get("/health").status_code == 200
    assert called == [1]


def _b64(data: bytes) -> str:
    import base64

    return base64.b64encode(data).decode()


def test_upload_saves_into_workspace_attachments(env, ws_dir):
    client, _, _ = env
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    r = client.post(f"/api/upload/{sid}", json={"name": "chizma.png", "data": _b64(b"PNGDATA")})
    assert r.status_code == 200 and r.json()["path"] == "biriktirmalar/chizma.png"
    assert (ws_dir / "biriktirmalar" / "chizma.png").read_bytes() == b"PNGDATA"
    r2 = client.post(f"/api/upload/{sid}", json={"name": "chizma.png", "data": _b64(b"BOSHQA")})
    assert r2.json()["path"] == "biriktirmalar/chizma (2).png"  # ustidan yozilmaydi


def test_upload_name_traversal_is_neutralized(env, ws_dir):
    client, _, _ = env
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    r = client.post(f"/api/upload/{sid}", json={"name": "..\\..\\yomon.bat", "data": _b64(b"x")})
    assert r.json()["path"] == "biriktirmalar/yomon.bat"
    assert not (ws_dir.parent / "yomon.bat").exists()


def test_upload_too_big_rejected(env, ws_dir, monkeypatch):
    from elnazariy.server import app as appmod

    monkeypatch.setattr(appmod, "MAX_UPLOAD", 10)
    client, _, _ = env
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    r = client.post(f"/api/upload/{sid}", json={"name": "a.txt", "data": _b64(b"x" * 50)})
    assert r.status_code == 413


def test_message_with_attachments(env, ws_dir):
    from PIL import Image

    client, store, llm = env
    (ws_dir / "biriktirmalar").mkdir()
    Image.new("RGB", (8, 8)).save(ws_dir / "biriktirmalar" / "r.png")
    (ws_dir / "biriktirmalar" / "h.pdf").write_bytes(b"%PDF")
    llm.script += [say("Rasm qora kvadrat")]
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "user", "text": "bular nima?", "files": ["biriktirmalar/r.png", "biriktirmalar/h.pdf"]})
        msgs = collect_until(a)
    assert msgs[0] == {"type": "user_echo", "text": "bular nima?", "files": ["biriktirmalar/r.png", "biriktirmalar/h.pdf"]}
    sent = llm.requests[0][0][-1]
    assert sent["images"] == [str((ws_dir / "biriktirmalar" / "r.png").resolve())]
    assert "h.pdf" in sent["content"]  # rasm bo'lmagan fayl matnda eslatiladi
    assert store.messages(sid)[0]["images"]


def test_attachment_outside_workspace_ignored(env, ws_dir, tmp_path):
    client, store, llm = env
    llm.script += [say("ok")]
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "user", "text": "x", "files": [str(tmp_path / "tashqi.png")]})
        collect_until(a)
    assert "images" not in llm.requests[0][0][-1]


def test_health_reports_code_build():
    from elnazariy.server.app import compute_build

    b = compute_build()
    assert isinstance(b, str) and len(b) == 12 and compute_build() == b


def test_health_contains_build(env):
    from elnazariy.server.app import compute_build

    client, _, _ = env
    assert client.get("/health").json()["build"] == compute_build()


def test_shutdown_endpoint_notifies_and_calls_hook(settings, tmp_path):
    from elnazariy.runtime import default_agent_factory

    stopped = []
    registry = Registry()
    app = create_app(settings, SessionStore(tmp_path / "s.db"), default_agent_factory(settings, registry),
                     registry=registry, on_shutdown=lambda: stopped.append(1))
    client = LocalClient(app, base_url="http://127.0.0.1:8765")
    with client.websocket_connect("/ws/events") as ev:
        assert client.post("/api/shutdown").json() == {"ok": True}
        assert ev.receive_json() == {"type": "server_shutdown"}
    assert stopped == [1]


def test_shutdown_from_foreign_site_blocked(env):
    client, _, _ = env
    r = client.post("/api/shutdown", headers={"origin": "http://yomon.uz"})
    assert r.status_code == 403


def test_focus_broadcast(env, ws_dir):
    client, _, _ = env
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "terminal"}).json()["id"]
    with client.websocket_connect("/ws/events") as ev:
        client.post(f"/api/focus/{sid}")
        assert ev.receive_json() == {"type": "focus_session", "id": sid}


# ---------- xavfsizlik ----------

def test_foreign_origin_websocket_rejected(env, ws_dir):
    client, _, _ = env
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with pytest.raises(Exception):
        with client.websocket_connect(f"/ws/{sid}", headers={"origin": "http://yomon-sayt.uz"}) as a:
            a.receive_json()


def test_foreign_origin_post_rejected(env, ws_dir):
    client, _, _ = env
    r = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"},
                    headers={"origin": "http://yomon-sayt.uz"})
    assert r.status_code == 403


def test_dns_rebinding_host_rejected(env):
    client, _, _ = env
    r = client.get("/api/sessions", headers={"host": "yomon-sayt.uz"})
    assert r.status_code == 403


def test_own_origin_allowed(env, ws_dir):
    client, _, _ = env
    r = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"},
                    headers={"origin": "http://127.0.0.1:8765"})
    assert r.status_code == 200


def test_build_registry_has_all_builtin_tools(settings):
    names = set(build_registry(settings).names())
    expected = {"read_file", "list_dir", "glob", "grep", "write_file", "edit_file", "make_dir", "run_command",
                "math_solve", "lint", "security_scan", "deps_audit", "run_tests", "run_python", "data_query",
                "data_profile", "data_export", "excel_read", "excel_write", "word_read", "word_write", "word_edit",
                "uz_convert", "word_convert", "excel_convert", "todo", "delegate", "remember", "load_skill",
                "index_folder", "search_docs", "view_image", "pdf_read", "pdf_page_image",
                "git_status", "git_diff", "git_log", "git_commit", "git_undo_file"}
    assert expected <= names



def test_always_skips_next_approval_same_tool(env, ws_dir):
    client, store, llm = env
    llm.script += [call_tool("write_file", {"path": "a1.txt", "content": "x"}), say("bir"),
                   call_tool("write_file", {"path": "a2.txt", "content": "y"}), say("ikki")]
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "user", "text": "yoz"})
        ap = collect_until(a, end_types=("approval",))[-1]
        assert ap["danger"] is False
        a.send_json({"type": "approve", "id": ap["id"], "allow": True, "always": True})
        collect_until(a)
        a.send_json({"type": "user", "text": "yana"})
        msgs = collect_until(a)
    assert "approval" not in [m["type"] for m in msgs]
    assert (ws_dir / "a2.txt").read_text(encoding="utf-8") == "y"


def test_always_ignored_for_danger(env, ws_dir):
    client, store, llm = env
    (ws_dir / ".git").mkdir()
    llm.script += [call_tool("write_file", {"path": ".git/h1", "content": "x"}), say("bir"),
                   call_tool("write_file", {"path": ".git/h2", "content": "x"}), say("ikki")]
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "user", "text": "yoz"})
        ap = collect_until(a, end_types=("approval",))[-1]
        assert ap["danger"] is True
        a.send_json({"type": "approve", "id": ap["id"], "allow": True, "always": True})
        collect_until(a)
        a.send_json({"type": "user", "text": "yana"})
        msgs = collect_until(a, end_types=("approval", "done"))
        assert msgs[-1]["type"] == "approval" and msgs[-1]["danger"] is True
        a.send_json({"type": "approve", "id": msgs[-1]["id"], "allow": False})
        collect_until(a)


def test_danger_does_not_register_always_for_safe_calls(env, ws_dir):
    client, store, llm = env
    (ws_dir / ".git").mkdir()
    llm.script += [call_tool("write_file", {"path": ".git/h1", "content": "x"}), say("bir"),
                   call_tool("write_file", {"path": "ok.txt", "content": "x"}), say("ikki")]
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "user", "text": "yoz"})
        ap = collect_until(a, end_types=("approval",))[-1]
        a.send_json({"type": "approve", "id": ap["id"], "allow": True, "always": True})
        collect_until(a)
        a.send_json({"type": "user", "text": "yana"})
        msgs = collect_until(a, end_types=("approval", "done"))
        assert msgs[-1]["type"] == "approval" and msgs[-1]["danger"] is False
        a.send_json({"type": "approve", "id": msgs[-1]["id"], "allow": False})
        collect_until(a)


def test_always_is_per_session(env, ws_dir):
    client, store, llm = env
    llm.script += [call_tool("write_file", {"path": "s1.txt", "content": "x"}), say("bir"),
                   call_tool("write_file", {"path": "s2.txt", "content": "y"}), say("ikki")]
    s1 = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    s2 = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with client.websocket_connect(f"/ws/{s1}") as a:
        a.receive_json()
        a.send_json({"type": "user", "text": "yoz"})
        ap = collect_until(a, end_types=("approval",))[-1]
        a.send_json({"type": "approve", "id": ap["id"], "allow": True, "always": True})
        collect_until(a)
    with client.websocket_connect(f"/ws/{s2}") as b:
        b.receive_json()
        b.send_json({"type": "user", "text": "yoz"})
        msgs = collect_until(b, end_types=("approval", "done"))
        assert msgs[-1]["type"] == "approval"
        b.send_json({"type": "approve", "id": msgs[-1]["id"], "allow": False})
        collect_until(b)


def test_reminder_reaches_events_ws_and_toast(settings, tmp_path, ws_dir):
    import time

    toasts = []
    store = SessionStore(tmp_path / "rem.db")
    app = create_app(settings, store, lambda *a: None, registry=Registry(),
                     toast=lambda title, body: toasts.append((title, body)) or True, reminder_interval=0.05)
    with LocalClient(app, base_url="http://127.0.0.1:8765") as client:
        sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "terminal"}).json()["id"]
        with client.websocket_connect("/ws/events") as ev:
            store.add_reminder(sid, time.time() - 1, "dori")
            while True:
                msg = ev.receive_json()
                if msg["type"] == "reminder":
                    break
    assert msg["text"] == "dori" and msg["late"] is False
    assert toasts == [("Elnazariy — eslatma", "dori")]


def test_reminder_without_clients_or_toast_is_not_marked_fired(settings, tmp_path, ws_dir):
    import time

    store = SessionStore(tmp_path / "rem2.db")
    app = create_app(settings, store, lambda *a: None, registry=Registry(), toast=lambda t, b: False,
                     reminder_interval=0.05)
    with LocalClient(app, base_url="http://127.0.0.1:8765") as client:
        sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "terminal"}).json()["id"]
        store.add_reminder(sid, time.time() - 1, "yetkazilmadi")
        time.sleep(0.4)  # bir necha tik — hech kim olmadi
        assert len(store.due_reminders(time.time())) == 1


# ---------- oldindan ko'rish, rasm berish, retry ----------

def _new_sid(client, ws_dir):
    return client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]


def test_preview_table(env, ws_dir):
    import openpyxl

    client, _, _ = env
    sid = _new_sid(client, ws_dir)
    wb = openpyxl.Workbook()
    wb.active.title = "Birinchi"
    wb.active.append(["ism", "yosh"])
    wb.active.append(["Ali", 20])
    wb.create_sheet("Ikkinchi")
    wb.save(ws_dir / "t.xlsx")
    r = client.get(f"/api/preview/{sid}", params={"path": "t.xlsx"})
    assert r.status_code == 200
    j = r.json()
    assert j["kind"] == "table" and j["sheets"] == ["Birinchi", "Ikkinchi"]
    assert j["rows"] == [["ism", "yosh"], ["Ali", 20]]
    # katta jadval cheklanadi: <= 200 qator x 30 ustun
    big = ws_dir / "big.csv"
    big.write_text("\n".join(",".join(str(c) for c in range(40)) for _ in range(500)), encoding="utf-8")
    j = client.get(f"/api/preview/{sid}", params={"path": "big.csv"}).json()
    assert j["kind"] == "table" and len(j["rows"]) == 200 and len(j["rows"][0]) == 30


def test_preview_doc(env, ws_dir):
    from docx import Document

    client, _, _ = env
    sid = _new_sid(client, ws_dir)
    d = Document()
    d.add_heading("Sarlavha", 1)
    d.add_paragraph("Matn qatori")
    d.save(ws_dir / "h.docx")
    j = client.get(f"/api/preview/{sid}", params={"path": "h.docx"}).json()
    assert j["kind"] == "doc" and "# Sarlavha" in j["markdown"] and "Matn qatori" in j["markdown"]


def test_preview_text_and_none(env, ws_dir):
    client, _, _ = env
    sid = _new_sid(client, ws_dir)
    j = client.get(f"/api/preview/{sid}", params={"path": "a.py"}).json()
    assert j["kind"] == "text" and j["text"].strip() == "print('salom')"
    (ws_dir / "b.bin").write_bytes(b"\xff\xfe\x00\x01")
    assert client.get(f"/api/preview/{sid}", params={"path": "b.bin"}).json() == {"kind": "none"}
    (ws_dir / "k.txt").write_bytes(b"x" * (1024 * 1024 + 1))
    assert client.get(f"/api/preview/{sid}", params={"path": "k.txt"}).json() == {"kind": "none"}
    assert client.get(f"/api/preview/{sid}", params={"path": "yoq.txt"}).status_code == 404


def test_preview_image_url_and_file(env, ws_dir):
    client, _, _ = env
    sid = _new_sid(client, ws_dir)
    (ws_dir / "r.png").write_bytes(b"\x89PNG\r\n\x1a\nDATA")
    j = client.get(f"/api/preview/{sid}", params={"path": "r.png"}).json()
    assert j["kind"] == "image" and j["url"] == f"/api/file/{sid}?path=r.png"
    r = client.get(j["url"])
    assert r.status_code == 200 and r.content.startswith(b"\x89PNG")
    assert r.headers["content-type"] == "image/png"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_preview_outside_workspace_403(env, ws_dir, tmp_path):
    client, _, _ = env
    sid = _new_sid(client, ws_dir)
    out = tmp_path / "tashqi.txt"
    out.write_text("sir", encoding="utf-8")
    assert client.get(f"/api/preview/{sid}", params={"path": str(out)}).status_code == 403
    assert client.get(f"/api/preview/{sid}", params={"path": "../tashqi.txt"}).status_code == 403
    assert client.get("/api/preview/yoq", params={"path": "a.py"}).status_code == 404
    # begona sayt (Origin) yoki brauzerning begona-sayt so'rovi o'qiy olmaydi
    assert client.get(f"/api/preview/{sid}", params={"path": "a.py"},
                      headers={"origin": "http://yomon-sayt.uz"}).status_code == 403
    assert client.get(f"/api/preview/{sid}", params={"path": "a.py"},
                      headers={"sec-fetch-site": "cross-site"}).status_code == 403


def test_file_endpoint_rejects_non_image(env, ws_dir):
    client, _, _ = env
    sid = _new_sid(client, ws_dir)
    (ws_dir / "x.svg").write_text("<svg onload=alert(1)/>", encoding="utf-8")
    for name in ("a.py", "x.svg"):
        assert client.get(f"/api/file/{sid}", params={"path": name}).status_code == 403
    assert client.get(f"/api/file/{sid}", params={"path": "yoq.png"}).status_code == 404
    assert client.get("/api/file/yoq", params={"path": "a.py"}).status_code == 404
    assert client.get(f"/api/file/{sid}", params={"path": "../x.png"},
                      headers={"sec-fetch-site": "cross-site"}).status_code == 403


def test_file_endpoint_size_limit(env, ws_dir, monkeypatch):
    from elnazariy.server import app as appmod

    client, _, _ = env
    sid = _new_sid(client, ws_dir)
    monkeypatch.setattr(appmod, "MAX_FILE", 10)
    (ws_dir / "k.png").write_bytes(b"x" * 11)
    assert client.get(f"/api/file/{sid}", params={"path": "k.png"}).status_code == 413


def test_retry_reruns_last_user_message(env, ws_dir):
    client, store, llm = env
    llm.script += [say("birinchi javob"), say("ikkinchi javob"), say("qayta javob")]
    sid = _new_sid(client, ws_dir)
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "user", "text": "bir"})
        collect_until(a)
        a.send_json({"type": "user", "text": "ikki"})
        collect_until(a)
        a.send_json({"type": "command", "name": "retry"})
        msgs = collect_until(a)
        assert msgs[0] == {"type": "user_echo", "text": "ikki"}
        assert msgs[-1]["type"] == "done" and msgs[-1]["text"] == "qayta javob"
    saved = [(m["role"], m["content"]) for m in store.messages(sid)]
    assert saved == [("user", "bir"), ("assistant", "birinchi javob"), ("user", "ikki"),
                     ("assistant", "qayta javob")]
    # modelga "ikkinchi javob" yetmagan: tarix xotiradan ham kesilgan
    sent = [m["content"] for m in llm.requests[-1][0]]
    assert "ikkinchi javob" not in sent and sent.count("ikki") == 1


def test_retry_ignored_when_busy_or_empty(env, ws_dir):
    client, store, llm = env
    llm.script += [call_tool("write_file", {"path": "d.txt", "content": "z"}), say("ok")]
    sid = _new_sid(client, ws_dir)
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "command", "name": "retry"})  # xabar yo'q
        err = a.receive_json()
        assert err["type"] == "error"
        a.send_json({"type": "user", "text": "yoz"})
        ap = collect_until(a, end_types=("approval",))[-1]
        a.send_json({"type": "command", "name": "retry"})  # band
        err = a.receive_json()
        assert err["type"] == "error" and "band" in err["message"]
        a.send_json({"type": "approve", "id": ap["id"], "allow": False})
        collect_until(a)
    assert store.messages(sid)[0]["content"] == "yoz"


def test_store_truncate(tmp_path):
    from pathlib import Path

    s = SessionStore(tmp_path / "t.db")
    sess = s.create(Path(tmp_path), "app")
    for i in range(4):
        s.append(sess.id, {"role": "user", "content": str(i)})
    s.truncate(sess.id, 2)
    assert [m["content"] for m in s.messages(sess.id)] == ["0", "1"]
    s.append(sess.id, {"role": "user", "content": "x"})
    assert [m["content"] for m in s.messages(sess.id)] == ["0", "1", "x"]


def test_retry_resends_raw_text_not_annotated(env, ws_dir):
    client, store, llm = env
    raw = "ish stolida papka yarat"
    llm.script += [say("birinchi"), say("qayta")]
    sid = _new_sid(client, ws_dir)
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "user", "text": raw})
        collect_until(a)
        a.send_json({"type": "command", "name": "retry"})
        msgs = collect_until(a)
    assert msgs[0] == {"type": "user_echo", "text": raw}
    last_user = [m for m in llm.requests[-1][0] if m["role"] == "user"][-1]["content"]
    assert last_user.count("Ish stoli yoʻli") == 1 and "retry" not in last_user
    assert all("retry" not in m for m in llm.requests[-1][0])
    assert [m["role"] for m in store.messages(sid)] == ["user", "assistant"]


def test_retry_skips_nudge_after_restart(env, ws_dir):
    from elnazariy.agent.loop import RETRY_UZ

    client, store, llm = env
    llm.script += [say("yangi javob")]
    sid = _new_sid(client, ws_dir)
    store.append(sid, {"role": "user", "content": "asl savol", "retry": {"text": "asl savol", "files": []}})
    store.append(sid, {"role": "assistant", "content": "english"})
    store.append(sid, {"role": "user", "content": RETRY_UZ})
    store.append(sid, {"role": "assistant", "content": "oʻzbekcha"})
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "command", "name": "retry"})
        msgs = collect_until(a)
    assert msgs[0] == {"type": "user_echo", "text": "asl savol"}
    assert [m["content"] for m in store.messages(sid) if m["role"] == "user"] == ["asl savol"]
    sent = [m["content"] for m in llm.requests[-1][0]]
    assert RETRY_UZ not in sent and "english" not in sent


def test_always_never_granted_for_delete_path(env, ws_dir):
    from elnazariy.tools import trash

    client, store, llm = env
    inner = client.app
    while not hasattr(inner, "state"):  # GuardMiddleware qatlamlarini ochish
        inner = inner.app
    inner.state.registry.add(trash.delete_path)  # mavjud boʻlmagan yoʻl: haqiqiy Savatga tegilmaydi
    llm.script += [call_tool("delete_path", {"paths": ["yoq1.txt"]}), say("bir"),
                   call_tool("delete_path", {"paths": ["yoq2.txt"]}), say("ikki")]
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir), "source": "app"}).json()["id"]
    with client.websocket_connect(f"/ws/{sid}") as a:
        a.receive_json()
        a.send_json({"type": "user", "text": "oʻchir"})
        ap = collect_until(a, end_types=("approval",))[-1]
        assert ap["no_always"] is True
        a.send_json({"type": "approve", "id": ap["id"], "allow": True, "always": True})
        collect_until(a)
        a.send_json({"type": "user", "text": "yana"})
        msgs = collect_until(a, end_types=("approval", "done"))
        assert msgs[-1]["type"] == "approval"  # «doim» eʼtiborga olinmadi
        a.send_json({"type": "approve", "id": msgs[-1]["id"], "allow": False})
        collect_until(a)
