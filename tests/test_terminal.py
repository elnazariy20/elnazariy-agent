import asyncio

from rich.console import Console

from elnazariy.client.terminal import HELP, Renderer, parse_command


def make():
    con = Console(record=True, width=100, force_terminal=False, color_system=None)
    return Renderer(con), con


def text(con):
    return con.export_text()


def test_tool_start_line():
    r, con = make()
    r.handle({"type": "tool_start", "id": "1", "name": "read_file", "args": {"path": "a.py", "offset": 1}})
    assert "⏺ read_file(a.py, 1)" in text(con)


def test_tool_end_shows_three_lines_and_more():
    r, con = make()
    r.handle({"type": "tool_end", "id": "1", "name": "x", "ok": True,
              "output": "q1\nq2\nq3\nq4\nq5", "files": []})
    out = text(con)
    assert "q1" in out and "q3" in out and "q4" not in out and "+2 qator" in out


def test_tool_end_failure_mark_and_files():
    r, con = make()
    r.handle({"type": "tool_end", "id": "1", "name": "x", "ok": False, "output": "Xato: yomon", "files": []})
    r.handle({"type": "tool_end", "id": "2", "name": "y", "ok": True, "output": "ok", "files": ["hisobot/a.xlsx"]})
    out = text(con)
    assert "✗ Xato: yomon" in out and "hisobot/a.xlsx" in out


def test_todo_rendering():
    r, con = make()
    r.handle({"type": "todo", "items": [
        {"text": "oʻqish", "status": "bajarildi"},
        {"text": "tuzatish", "status": "bajarilmoqda"},
        {"text": "tekshirish", "status": "kutilmoqda"},
    ]})
    out = text(con)
    assert "☑ oʻqish" in out and "◐ tuzatish" in out and "☐ tekshirish" in out


def test_streamed_text_then_done_printed_once():
    r, con = make()
    r.handle({"type": "text", "text": "Natija: "})
    r.handle({"type": "text", "text": "**42**"})
    r.handle({"type": "done", "text": "Natija: **42**"})
    out = text(con)
    assert out.count("Natija") == 1 and "42" in out and "**" not in out  # markdown chizilgan


def test_text_before_tool_is_kept():
    r, con = make()
    r.handle({"type": "text", "text": "Avval faylni oʻqiyman."})
    r.handle({"type": "tool_start", "id": "1", "name": "read_file", "args": {"path": "a.py"}})
    r.handle({"type": "text", "text": "Tayyor"})
    r.handle({"type": "done", "text": "Tayyor"})
    out = text(con)
    assert out.index("Avval faylni") < out.index("read_file") < out.index("Tayyor")


def test_error_and_approval():
    r, con = make()
    r.handle({"type": "approval", "id": "a1", "tool": "run_command", "summary": "run_command\n{\"command\": \"dir\"}"})
    r.handle({"type": "error", "message": "Ollama ishlamayapti"})
    out = text(con)
    assert "Ruxsat" in out and "dir" in out and "Ollama ishlamayapti" in out


def test_user_echo_from_other_client_shown_but_own_skipped():
    r, con = make()
    r.sent("oʻzim yozdim")
    r.handle({"type": "user_echo", "text": "oʻzim yozdim"})
    r.handle({"type": "user_echo", "text": "ilovadan yozildi"})
    out = text(con)
    assert "oʻzim yozdim" not in out and "ilovadan yozildi" in out


def test_render_error_is_logged_and_does_not_kill_receiver(tmp_path, monkeypatch):
    from elnazariy.client.terminal import safe_handle

    r, con = make()

    def boom(e):
        raise RuntimeError("chizishda xato")

    monkeypatch.setattr(r, "handle", boom)
    log = tmp_path / "terminal.log"
    safe_handle(r, {"type": "text", "text": "x"}, log)  # xato tashqariga chiqmaydi
    assert "chizishda xato" in log.read_text(encoding="utf-8")
    shown = text(con)  # export_text buferni tozalaydi — bir marta olinadi
    assert "chizishda xato" in shown


def test_spinner_starts_on_own_message_and_stops_on_first_output():
    r, con = make()
    r.sent("salom")
    r.handle({"type": "user_echo", "text": "salom"})
    assert r.spinning
    r.handle({"type": "text", "text": "Salom"})
    assert not r.spinning
    r.handle({"type": "done", "text": "Salom"})
    assert not r.spinning


def test_spinner_resumes_after_tool_and_stops_on_error():
    r, con = make()
    r.handle({"type": "tool_start", "id": "1", "name": "lint", "args": {}})
    r.handle({"type": "tool_end", "id": "1", "name": "lint", "ok": True, "output": "ok", "files": []})
    assert r.spinning  # model keyingi qadamni o'ylayapti
    r.handle({"type": "error", "message": "x"})
    assert not r.spinning


def test_toolbar_shows_model_folder_and_auto():
    from elnazariy.client.terminal import toolbar_text

    t = toolbar_text(False, 0, 1000)
    assert "avto: oʻchiq" in t and "/yordam" in t and "kontekst 0%" in t
    assert "avto: yoqilgan" in toolbar_text(True, 0, 1000)


def test_completer_slash_commands_and_files(tmp_path):
    from prompt_toolkit.document import Document

    from elnazariy.client.terminal import ElnazariyCompleter

    (tmp_path / "calc.py").write_text("x", encoding="utf-8")
    (tmp_path / "rasm.png").write_bytes(b"x")
    comp = ElnazariyCompleter(lambda: tmp_path)
    cmds = [c.text for c in comp.get_completions(Document("/mo"), None)]
    assert "/model" in cmds
    files = [c.text for c in comp.get_completions(Document("bu nima @ca"), None)]
    assert "@calc.py" in files
    assert [c.text for c in comp.get_completions(Document("oddiy matn"), None)] == []


def test_parse_attachments(tmp_path):
    from elnazariy.client.terminal import parse_attachments

    (tmp_path / "rasm.png").write_bytes(b"x")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "h.pdf").write_bytes(b"x")
    text, files = parse_attachments("@rasm.png va @docs/h.pdf ni solishtir, @yoq.txt esa yo'q", tmp_path)
    assert files == ["rasm.png", "docs/h.pdf"]
    assert text == "rasm.png va docs/h.pdf ni solishtir, @yoq.txt esa yo'q"
    assert parse_attachments("email@misol.uz", tmp_path) == ("email@misol.uz", [])


def test_user_echo_with_files_shows_attachments():
    r, con = make()
    r.handle({"type": "user_echo", "text": "bu nima?", "files": ["biriktirmalar/r.png"]})
    out = text(con)
    assert "📎 biriktirmalar/r.png" in out


async def test_empty_session_deleted_on_exit(monkeypatch):
    from elnazariy.client import terminal

    deleted = []

    class Http:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

        async def delete(self, url):
            deleted.append(url)

    monkeypatch.setattr(terminal.httpx, "AsyncClient", lambda **kw: Http())
    await terminal.cleanup_empty_session("http://127.0.0.1:8765", "abc", sent_any=False)
    await terminal.cleanup_empty_session("http://127.0.0.1:8765", "xyz", sent_any=True)
    assert deleted == ["http://127.0.0.1:8765/api/sessions/abc"]


def test_help_is_uzbek_and_lists_commands():
    for cmd in ("/yordam", "/yangi", "/avto", "/model", "/skill", "/xotira", "/chiqish"):
        assert cmd in HELP
    assert "yordam" in HELP.lower()


def test_parse_command():
    assert parse_command("/model qwen3:8b") == ("model", "qwen3:8b")
    assert parse_command("/yangi") == ("yangi", "")
    assert parse_command("oddiy matn") is None
    assert parse_command("/ ") is None


def test_choose_approval_keys():
    from elnazariy.client.terminal import ApprovalMenu

    assert ApprovalMenu(False).options == [("yes", "1. Ha"), ("always", "2. Ha, shu suhbatda doim"),
                                           ("no", "3. Yoʻq")]
    assert ApprovalMenu(False).press("1") == "yes"
    assert ApprovalMenu(False).press("2") == "always"
    assert ApprovalMenu(False).press("3") == "no"
    m = ApprovalMenu(False)
    assert m.press("down") is None and m.press("down") is None
    assert m.press("enter") == "no"
    m = ApprovalMenu(False)
    assert m.press("enter") == "yes"
    m = ApprovalMenu(False)
    m.press("up")  # aylanmaydi: yuqorida qoladi
    assert m.press("enter") == "yes"
    assert ApprovalMenu(False).press("escape") == "no"
    assert ApprovalMenu(False).press("c-c") == "no"
    assert ApprovalMenu(False).press("x") is None


def test_danger_menu_has_no_always():
    from elnazariy.client.terminal import ApprovalMenu

    m = ApprovalMenu(True)
    assert [k for k, _ in m.options] == ["yes", "no"]
    assert m.press("2") is None  # 2 yoʻq
    assert m.press("3") == "no"
    m = ApprovalMenu(True)
    m.press("down")
    assert m.press("enter") == "no"


def test_help_mentions_approval_menu():
    assert "1 — ha, 2 — shu suhbatda doim, 3 — yoʻq" in HELP


def test_reminder_rendering():
    r, con = make()
    r.handle({"type": "reminder", "id": "a", "text": "dori ichish", "late": True})
    out = text(con)
    assert "Eslatma" in out and "dori ichish (kechikdi)" in out


def test_banner_contains_model_and_folder():
    from rich import box

    from elnazariy.client.terminal import render_banner

    p = render_banner("1.2.3", "qwen3.5:4b", "small", r"D:\Projects\hisobot")
    con = Console(record=True, width=100, force_terminal=False, color_system=None)
    con.print(p)
    out = con.export_text()
    assert p.box is box.ROUNDED
    assert "✦ Elnazariy v1.2.3" in out and "qwen3.5:4b" in out and "small" in out and "hisobot" in out


def test_tool_line_format():
    r, con = make()
    r.handle({"type": "tool_start", "id": "1", "name": "read_file", "args": {"path": "a.py"}})
    r.handle({"type": "tool_end", "id": "1", "name": "read_file", "ok": True, "output": "l1\nl2\nl3\nl4",
              "files": []})
    out = text(con)
    assert "⏺ read_file(a.py)" in out
    assert "  ⎿  l1" in out and "l3" in out and "l4" not in out


def test_diff_colors():
    from elnazariy.client.terminal import render_diff

    t = render_diff("a\nb\n", "a\nc\n")
    styles = {t.plain[s.start:s.end].strip(): str(s.style) for s in t.spans}
    assert any("-b" == k and "red" in v for k, v in styles.items())
    assert any("+c" == k and "green" in v for k, v in styles.items())
    big = render_diff("", "\n".join(f"x{i}" for i in range(50)))
    assert "…yana" in big.plain and "qator" in big.plain
    assert len(big.plain.splitlines()) <= 21


def test_edit_file_shows_diff():
    r, con = make()
    r.handle({"type": "tool_start", "id": "1", "name": "edit_file",
              "args": {"path": "a.py", "old": "x = 1", "new": "x = 2"}})
    r.handle({"type": "tool_end", "id": "1", "name": "edit_file", "ok": True, "output": "OK", "files": []})
    out = text(con)
    assert "-x = 1" in out and "+x = 2" in out


def test_toolbar_context_percent():
    from elnazariy.client.terminal import toolbar_fragments

    def joined(a, t, lim):
        return "".join(s for _, s in toolbar_fragments(a, t, lim))

    assert "avto: oʻchiq (Shift+Tab) · kontekst 50% · /yordam" in joined(False, 500, 1000)
    assert "avto: yoqilgan" in joined(True, 0, 1000)

    def style(t):
        return next(st for st, s in toolbar_fragments(False, t, 1000) if "kontekst" in s)

    assert "yellow" not in style(790) and "red" not in style(790)
    assert "yellow" in style(800) and "red" in style(950)


def test_usage_event_updates_renderer():
    r, con = make()
    r.handle({"type": "usage", "tokens": 400, "limit": 1000})
    assert (r.tokens, r.limit) == (400, 1000)
    assert text(con) == ""


def test_shift_tab_sends_avto():
    from prompt_toolkit.keys import Keys

    from elnazariy.client.terminal import make_key_bindings

    calls = []
    kb = make_key_bindings(lambda: calls.append("avto"))
    b = [b for b in kb.bindings if b.keys == (Keys.BackTab,)]
    assert b
    b[0].handler(None)
    assert calls == ["avto"]


def test_spinner_text_format_and_verbs():
    from elnazariy.client.terminal import _Elapsed

    e = _Elapsed(lambda: "Tahlil qilyapti")
    assert e.__rich__().plain == "✻ Tahlil qilyapti… 0s · Esc — toʻxtatish"
    r, _ = make()
    assert r.verb == "Oʻylayapti"
    r.handle({"type": "tool_start", "id": "1", "name": "write_file", "args": {}})
    r.handle({"type": "tool_end", "id": "1", "name": "write_file", "ok": True, "output": "ok", "files": []})
    assert r.verb == "Yozyapti"
    r.handle({"type": "tool_start", "id": "2", "name": "read_file", "args": {}})
    r.handle({"type": "tool_end", "id": "2", "name": "read_file", "ok": True, "output": "ok", "files": []})
    assert r.verb == "Tahlil qilyapti"
    r.spin_stop()


def test_ascii_fallback_on_legacy_console():
    from elnazariy.client.terminal import glyphs_for

    assert glyphs_for("utf-8").tool == "⏺"
    g = glyphs_for("cp1251")
    for v in vars(g).values():
        v.encode("cp1251")  # xato bermasligi kerak
    assert g.tool != "⏺"


def test_ensure_utf8_reconfigures_stream():
    import io

    from elnazariy.client.terminal import ensure_utf8

    s = io.TextIOWrapper(io.BytesIO(), encoding="cp1251")
    ensure_utf8(s)
    assert s.encoding.lower().replace("-", "") == "utf8"
    s.write("⏺ ⎿ ✻ ✦ oʻ")  # UnicodeEncodeError bo'lmasligi kerak


def _watcher(keys):
    from elnazariy.client.terminal import EscWatcher

    keys = list(keys)
    esc = []
    w = EscWatcher(lambda: esc.append(1), kbhit=lambda: bool(keys), getwch=lambda: keys.pop(0))
    return w, esc


def test_esc_watcher_buffers_typed_text_and_calls_esc():
    w, esc = _watcher(["s", "a", "l", "\x08", "o", "\r", "\xe0", "H", "\x1b", "m"])
    while w.step():
        pass
    assert w.buffer == "saom"  # 'l' backspace bilan o'chdi, Enter va strelka e'tiborsiz
    assert esc == [1]


def test_esc_watcher_paused_does_not_consume():
    w, _ = _watcher(["x"])
    w.paused = True
    assert w.step() is False and w.buffer == ""


async def test_send_helpers_send_commands_and_swallow_errors():
    import json

    from elnazariy.client.terminal import send_avto, send_stop

    sent = []

    class WS:
        async def send(self, data):
            sent.append(json.loads(data))
            if len(sent) == 2:
                raise ConnectionError("closed")

    send_avto(WS())
    send_stop(WS())
    await asyncio.sleep(0.05)
    assert [m["name"] for m in sent] == ["avto", "stop"] and all(m["type"] == "command" for m in sent)


def test_terminal_hides_always_option_when_not_allowed():
    from elnazariy.client.terminal import ApprovalMenu

    assert [k for k, _ in ApprovalMenu(True).options] == ["yes", "no"]
