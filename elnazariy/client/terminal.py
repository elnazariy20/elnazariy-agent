"""Terminal mijozi: serverdagi suhbatga ulanadi, javobni jonli Markdown bilan chizadi, ruxsat so'raydi."""

from __future__ import annotations

import asyncio
import difflib
import json
import os
import re
import shutil
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx
from prompt_toolkit.completion import Completer
from rich import box
from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown
from rich.padding import Padding
from rich.panel import Panel
from rich.text import Text

from elnazariy import __version__

HELP = """\
Elnazariy — yordam
  /yordam          shu yordam
  /yangi           yangi suhbat (joriy papkada)
  /avto            ruxsat soʻrashni oʻchirish/yoqish (shu suhbatda)
  /model NOM       modelni almashtirish, masalan /model qwen3.5:4b
  /skill NOM       keyingi xabarda shu skilldan foydalanish
  /xotira          doimiy xotirani koʻrsatish
  /yaxshi          oxirgi javobga 👍 (yaxshi javoblar oʻqitish uchun yigʻiladi)
  /yomon [IZOH]    oxirgi javobga 👎, masalan /yomon fayl ish stoliga emas, boshqa joyga yozildi
  /papka           joriy ish papkasi
  /chiqish         chiqish (yoki Ctrl+D)
@fayl — faylni biriktirish (rasm boʻlsa model koʻradi): masalan  @skrinshot.png bu xato nima?
Tab — buyruq va fayl nomini toʻldirish. Alt+Enter — yangi qator, Enter — yuborish.
Esc yoki Ctrl+C — joriy javobni toʻxtatish. Shift+Tab — avto-ruxsatni almashtirish.
Ruxsat soʻralganda: 1 — ha, 2 — shu suhbatda doim, 3 — yoʻq; ↑↓ Enter."""

MARK = {"kutilmoqda": "☐", "bajarilmoqda": "◐", "bajarildi": "☑"}
COMMANDS = ["/yordam", "/yangi", "/avto", "/model", "/skill", "/xotira", "/yaxshi", "/yomon", "/papka", "/chiqish"]
_STOP_SPIN = {"text", "tool_start", "approval", "todo", "step", "done", "error", "settings"}
_WRITES = re.compile(r"write|edit|append|create|save|export|pptx|pdf", re.IGNORECASE)


@dataclass(frozen=True)
class Glyphs:
    tool: str = "⏺"
    result: str = "⎿"
    spin: str = "✻"
    star: str = "✦"
    rule: str = "─"


ASCII_GLYPHS = Glyphs(tool="*", result="`-", spin="*", star="*", rule="-")


def glyphs_for(encoding: str | None) -> Glyphs:
    """Konsol kodirovkasi belgilarni (⏺ ⎿ ✻ ✦ ─) ko'tarmasa — ASCII almashtirgichlar."""
    try:
        for v in vars(Glyphs()).values():
            v.encode(encoding or "ascii")
    except (UnicodeEncodeError, LookupError):
        return ASCII_GLYPHS
    return Glyphs()


def ensure_utf8(stream) -> None:
    """Windows cp1251/cp866 konsolida ʻ va ⏺ yozganda UnicodeEncodeError bo'lmasin."""
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError, OSError):
        pass


def render_banner(version: str, model: str, stt_model: str, workspace: str, g: Glyphs = Glyphs()) -> Panel:
    head = f"{g.star} Elnazariy v{version} · {model}" + (f" · stt: {stt_model}" if stt_model else "")
    body = Text(head, style="bold")
    body.append(f"\n  {workspace}", style="dim")
    return Panel(body, box=box.ROUNDED, border_style="magenta", expand=False)


def render_diff(old: str, new: str, limit: int = 20) -> Text:
    """edit_file natijasi: unified diff, `+` yashil, `-` qizil, ko'pi bilan `limit` qator."""
    lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=1))[2:]
    out = Text()
    for i, ln in enumerate(lines[:limit]):
        style = "green" if ln.startswith("+") else "red" if ln.startswith("-") else "dim"
        out.append(ln, style=style)
        if i < min(len(lines), limit) - 1:
            out.append("\n")
    if len(lines) > limit:
        out.append(f"\n…yana {len(lines) - limit} qator", style="dim")
    return out


def toolbar_fragments(auto: bool, tokens: int, limit: int) -> list[tuple[str, str]]:
    # kontekst foizi olib tashlandi (2026-11-27, foydalanuvchi: keraksiz) — tarix avtomatik qisqartiriladi
    return [("", f"  avto: {'yoqilgan' if auto else 'oʻchiq'} (Shift+Tab) · /yordam")]


def toolbar_text(auto: bool, tokens: int, limit: int) -> str:
    return "".join(t for _, t in toolbar_fragments(auto, tokens, limit))


def make_key_bindings(toggle_auto):
    """Kiritish tugmalari: Alt+Enter — yangi qator, Shift+Tab — avto rejimi (server `command avto`)."""
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.keys import Keys

    kb = KeyBindings()

    @kb.add("escape", "enter")
    def _newline(event):
        event.current_buffer.insert_text("\n")

    @kb.add(Keys.BackTab)
    def _auto(event):
        toggle_auto()

    return kb


_BG_TASKS: set = set()


def _send_command(ws, name: str) -> None:
    """Buyruqni fon vazifasi sifatida yuboradi; vazifa havolasi saqlanadi, uzilgan ulanish xatosi yutiladi."""
    task = asyncio.get_running_loop().create_task(ws.send(json.dumps({"type": "command", "name": name, "arg": None})))
    _BG_TASKS.add(task)

    def _done(t):
        _BG_TASKS.discard(t)
        if not t.cancelled():
            t.exception()  # ConnectionClosed va h.k. — "never retrieved" ogohlantirishisiz

    task.add_done_callback(_done)


def send_avto(ws) -> None:
    _send_command(ws, "avto")


def send_stop(ws) -> None:
    _send_command(ws, "stop")


class EscWatcher:
    """Navbat davomida Esc ni kuzatadi (faqat Windows konsoli); bosilsa `on_esc` chaqiriladi.

    Esc dan boshqa bosilgan harflar `buffer` da saqlanadi — keyingi kiritish qatoriga `default=` bo'ladi."""

    def __init__(self, on_esc, kbhit=None, getwch=None):
        self.on_esc = on_esc
        self.paused = False
        self.buffer = ""
        self._kbhit, self._getwch = kbhit, getwch
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._kbhit is None:
            if os.name != "nt" or not sys.stdin.isatty():
                return
            import msvcrt

            self._kbhit, self._getwch = msvcrt.kbhit, msvcrt.getwch
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def join(self, timeout: float = 0.2) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def step(self) -> bool:
        """Bitta tugmani qayta ishlaydi; tugma bo'lmasa False."""
        if self.paused or not self._kbhit():
            return False
        ch = self._getwch()
        if ch == "\x1b":
            self.on_esc()
        elif ch in ("\x00", "\xe0"):
            self._getwch()  # maxsus tugma (strelka, F-tugmalar) ikkinchi kodi
        elif ch == "\x08":
            self.buffer = self.buffer[:-1]
        elif ch.isprintable():
            self.buffer += ch
        return True

    def _run(self) -> None:
        while not self._stop.is_set():
            if not self.step():
                time.sleep(0.05)


class ApprovalMenu:
    """Ruxsat menyusining sof holati (chizishsiz): variantlar, tanlov, tugma bosish."""

    def __init__(self, danger: bool):
        self.options: list[tuple[str, str]] = [("yes", "1. Ha")]
        if not danger:
            self.options.append(("always", "2. Ha, shu suhbatda doim"))
        self.options.append(("no", "3. Yoʻq"))
        self.index = 0

    def press(self, key: str) -> str | None:
        """Natija ("yes"/"always"/"no") yoki None (menyu ochiq qoladi)."""
        if key in ("escape", "c-c"):
            return "no"
        if key == "up":
            self.index = max(0, self.index - 1)
        elif key == "down":
            self.index = min(len(self.options) - 1, self.index + 1)
        elif key == "enter":
            return self.options[self.index][0]
        elif key in ("1", "2", "3"):
            for kind, label in self.options:
                if label.startswith(key + "."):
                    return kind
        return None

    def render(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for i, (_, label) in enumerate(self.options):
            sel = i == self.index
            out.append(("reverse bold" if sel else "", ("› " if sel else "  ") + label + "\n"))
        return out


async def choose_approval(danger: bool) -> Literal["yes", "always", "no"]:
    """Inline menyu: ↑/↓ + Enter, 1/2/3 raqamlar; Esc/Ctrl+C — rad etish."""
    from prompt_toolkit import Application
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.layout import Layout, Window
    from prompt_toolkit.layout.controls import FormattedTextControl

    menu = ApprovalMenu(danger)
    kb = KeyBindings()
    for key in ("up", "down", "enter", "1", "2", "3", "escape", "c-c"):
        @kb.add(key, eager=True)
        def _(event, key=key):
            res = menu.press(key)
            if res is not None:
                event.app.exit(result=res)

    header = "Ruxsat berasizmi?\n"
    control = FormattedTextControl(lambda: [("bold", header)] + menu.render())
    app = Application(layout=Layout(Window(control, height=len(menu.options) + 1)),
                      key_bindings=kb, full_screen=False, erase_when_done=True)
    from prompt_toolkit.patch_stdout import patch_stdout

    with patch_stdout():
        return await app.run_async()


class _Elapsed:
    """Kutish ko'rsatkichi matni: har yangilanishda o'tgan soniyalarni qayta hisoblaydi."""

    def __init__(self, verb=lambda: "Oʻylayapti", glyph: str = "✻"):
        self._time = time.monotonic
        self.t0 = self._time()
        self.verb, self.glyph = verb, glyph

    def __rich__(self):
        return Text(f"{self.glyph} {self.verb()}… {int(self._time() - self.t0)}s · Esc — toʻxtatish",
                    style="magenta")


class ElnazariyCompleter(Completer):
    """Tab bilan to'ldirish: / — buyruqlar, @ — ish papkasidagi fayllar."""

    def __init__(self, get_workspace):
        self.get_workspace = get_workspace

    def get_completions(self, document, complete_event):
        from prompt_toolkit.completion import Completion

        text = document.text_before_cursor
        if text.startswith("/") and " " not in text:
            for cmd in COMMANDS:
                if cmd.startswith(text):
                    yield Completion(cmd, start_position=-len(text))
            return
        word = text.split()[-1] if text and not text[-1].isspace() else ""
        if not word.startswith("@"):
            return
        typed = word[1:].replace("\\", "/")
        folder, _, prefix = typed.rpartition("/")
        base = Path(self.get_workspace()) / folder
        try:
            entries = sorted(base.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return
        for p in entries:
            if p.name.startswith(".") or not p.name.lower().startswith(prefix.lower()):
                continue
            rel = (f"{folder}/" if folder else "") + p.name + ("/" if p.is_dir() else "")
            yield Completion("@" + rel, start_position=-len(word))

    async def get_completions_async(self, document, complete_event):
        for c in self.get_completions(document, complete_event):
            yield c


def parse_attachments(text: str, workspace) -> tuple[str, list[str]]:
    """'@fayl' — ish papkasida mavjud bo'lsa biriktiriladi ('@' olib tashlanadi). Email kabi so'zlarga tegmaydi."""
    import re

    files: list[str] = []

    def repl(m):
        rel_path = m.group(2).replace("\\", "/")
        if (Path(workspace) / rel_path).is_file():
            files.append(rel_path)
            return m.group(1) + rel_path
        return m.group(0)

    return re.sub(r"(^|\s)@([^\s]+)", repl, text), files


def parse_command(line: str) -> tuple[str, str] | None:
    s = line.strip()
    if not s.startswith("/") or len(s) < 2:
        return None
    name, _, arg = s[1:].partition(" ")
    return name.strip().lower(), arg.strip()


def _args_summary(args: dict) -> str:
    parts = []
    for v in (args or {}).values():
        s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
        s = " ".join(str(s).split())
        parts.append(s if len(s) <= 60 else s[:57] + "…")
    out = ", ".join(parts)
    return out if len(out) <= 140 else out[:137] + "…"


class Renderer:
    def __init__(self, console: Console):
        self.c = console
        self.buf = ""
        self.live: Live | None = None
        self._own: list[str] = []
        self.status = None
        self.g = glyphs_for(console.encoding)
        self.verb = "Oʻylayapti"
        self._tool_args: dict[str, dict] = {}
        # pastki panel uchun holat
        self.model = ""
        self.workspace = ""
        self.auto = False
        self.tokens = 0
        self.limit = 0

    @property
    def spinning(self) -> bool:
        return self.status is not None

    def spin_start(self) -> None:
        if self.status is None:
            self.status = self.c.status(_Elapsed(lambda: self.verb, self.g.spin), spinner="dots", spinner_style="magenta")
            self.status.start()

    def spin_stop(self) -> None:
        if self.status is not None:
            self.status.stop()
            self.status = None

    def sent(self, text: str) -> None:
        self._own.append(text)

    def _flush(self, final: str | None = None) -> None:
        if self.live is not None:
            if final is not None:
                self.live.update(Markdown(final))
            self.live.stop()
            self.live = None
        elif final:
            self.c.print(Markdown(final))
        self.buf = ""

    def handle(self, e: dict) -> None:
        t = e.get("type")
        if t in _STOP_SPIN:
            self.spin_stop()
        if t == "text":
            self.buf += e["text"]
            if self.live is None:
                self.live = Live(Markdown(self.buf), console=self.c, refresh_per_second=10,
                                 vertical_overflow="visible")
                self.live.start()
            else:
                self.live.update(Markdown(self.buf))
        elif t == "tool_start":
            self._flush(self.buf or None)
            self._tool_args[e.get("id", "")] = e.get("args") or {}
            self.c.print(Text(f"{self.g.tool} {e['name']}({_args_summary(e.get('args', {}))})", style="cyan"))
        elif t == "tool_end":
            lines = (e.get("output") or "").splitlines() or [""]
            first = ("" if e.get("ok") else "✗ ") + lines[0][:120]
            out = [f"  {self.g.result}  {first}"] + [f"     {ln[:120]}" for ln in lines[1:3]]
            if len(lines) > 3:
                out.append(f"     … (+{len(lines) - 3} qator)")
            self.c.print(Text("\n".join(out), style="dim" if e.get("ok") else "red"))
            args = self._tool_args.pop(e.get("id", ""), {})
            if e.get("name") == "edit_file" and e.get("ok") and "old" in args and "new" in args:
                self.c.print(Padding(render_diff(str(args["old"]), str(args["new"])), (0, 0, 0, 5)))
            self.verb = "Yozyapti" if _WRITES.search(e.get("name", "")) else "Tahlil qilyapti"
            for f in e.get("files") or []:
                self.c.print(Text(f"    📄 {f}", style="green"))
            self.spin_start()  # model keyingi qadamni o'ylayapti
        elif t == "usage":
            self.tokens, self.limit = int(e.get("tokens", 0)), int(e.get("limit", 0))
        elif t == "step":
            self._flush(self.buf or None)
            self.c.print(Text(f"⏺ {e.get('text', '')}", style="yellow dim"))
            self.spin_start()
        elif t == "todo":
            self._flush(self.buf or None)
            body = "\n".join(f"{MARK.get(i['status'], '•')} {i['text']}" for i in e.get("items", []))
            self.c.print(Panel(body, title="Reja", border_style="blue", expand=False))
        elif t == "approval":
            self._flush(self.buf or None)
            self.c.print(Panel(e.get("summary", ""), title=f"Ruxsat soʻralmoqda: {e.get('tool')}",
                               border_style="yellow", expand=False))
        elif t == "done":
            self._flush(e.get("text") or self.buf or None)
            self.c.print()  # prompt yangi qatordan boshlansin
        elif t == "error":
            self._flush(self.buf or None)
            self.c.print(Text(f"✗ {e.get('message')}", style="bold red"))
        elif t == "user_echo":
            text = e.get("text", "")
            if text in self._own:
                self._own.remove(text)
            else:
                self.c.print(Text(f"› {text}", style="bold"))
            for f in e.get("files") or []:
                self.c.print(Text(f"  📎 {f}", style="cyan"))
            self.verb = "Oʻylayapti"
            self.spin_start()
        elif t == "reminder":
            self._flush(self.buf or None)
            late = " (kechikdi)" if e.get("late") else ""
            self.c.print(Panel(f"{e.get('text', '')}{late}", title="⏰ Eslatma", border_style="yellow", expand=False))
        elif t == "settings":
            self.auto, self.model = bool(e.get("auto_approve")), e.get("model") or self.model
            self.c.print(Text(f"(avto-ruxsat: {'yoqilgan' if self.auto else 'oʻchiq'}, "
                              f"model: {self.model})", style="dim"))


def safe_handle(renderer: Renderer, msg: dict, log: Path) -> None:
    """Chizishdagi xato qabul qiluvchini o'ldirmasin (aks holda terminal javob kutib osilib qoladi)."""
    import traceback

    try:
        renderer.handle(msg)
    except Exception as e:  # noqa: BLE001
        try:
            log.parent.mkdir(parents=True, exist_ok=True)
            with open(log, "a", encoding="utf-8") as f:
                f.write(f"--- {msg.get('type')}\n{traceback.format_exc()}\n")
        except OSError:
            pass
        renderer.live = None
        renderer.buf = ""
        renderer.c.print(Text(f"[chizishda xato: {e} — tafsilot: {log}]", style="red"))


# ======================= interaktiv sikl =======================

class _Input:
    def __init__(self, home: Path, renderer: Renderer | None = None, toggle_auto=lambda: None):
        self.tty = sys.stdin.isatty()
        self.session = None
        self.renderer = renderer
        if self.tty:
            from prompt_toolkit import PromptSession
            from prompt_toolkit.history import FileHistory
            home.mkdir(parents=True, exist_ok=True)
            r = renderer
            self.session = PromptSession(
                history=FileHistory(str(home / "history.txt")),
                key_bindings=make_key_bindings(toggle_auto),
                completer=ElnazariyCompleter(lambda: r.workspace if r and r.workspace else "."),
                complete_while_typing=True,
                bottom_toolbar=(lambda: [("", self._rule() + "\n")] + toolbar_fragments(r.auto, r.tokens, r.limit))
                if r else None,
            )

    def _rule(self) -> str:
        g = self.renderer.g if self.renderer else Glyphs()
        return g.rule * max(shutil.get_terminal_size((80, 24)).columns - 1, 10)

    async def choose_approval(self, danger: bool) -> str:
        if self.session is not None:
            return await choose_approval(danger)
        menu = ApprovalMenu(danger)
        print("Ruxsat berasizmi?\n" + "\n".join(label for _, label in menu.options) + "\n> ", end="", flush=True)
        line = await asyncio.to_thread(sys.stdin.readline)
        if line == "":
            raise EOFError
        return menu.press(line.strip()) or "no"

    async def ask(self, prompt: str, default: str = "") -> str:
        if self.session is not None:
            from prompt_toolkit.patch_stdout import patch_stdout

            with patch_stdout():
                print(self._rule())  # kiritish ramkasining yuqori chizig'i (pastki — toolbar tepasida)
                return await self.session.prompt_async(prompt, default=default)
        print(prompt, end="", flush=True)
        line = await asyncio.to_thread(sys.stdin.readline)
        if line == "":
            raise EOFError
        return line.rstrip("\n")


async def _create_session(base: str, workspace: Path) -> str:
    async with httpx.AsyncClient(timeout=10) as http:
        r = await http.post(f"{base}/api/sessions", json={"workspace": str(workspace), "source": "terminal"})
        r.raise_for_status()
        sid = r.json()["id"]
        await http.post(f"{base}/api/focus/{sid}")
        return sid


async def send_feedback(base: str, session_id: str, rating: int, comment: str = "") -> str:
    """Oxirgi javobni baholaydi; foydalanuvchiga ko'rsatiladigan xabar qaytaradi."""
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            r = await http.post(f"{base}/api/feedback/{session_id}", json={"rating": rating, "comment": comment})
    except httpx.HTTPError as e:
        return f"Baho yuborilmadi: {e}"
    if r.status_code == 404:
        return "Hali baholanadigan javob yoʻq."
    if r.status_code != 200:
        return f"Baho yuborilmadi (xato {r.status_code})."
    return "👍 Rahmat, yaxshi javob sifatida saqlandi." if rating > 0 else "👎 Rahmat, xato sifatida saqlandi."


async def cleanup_empty_session(base: str, session_id: str, sent_any: bool) -> None:
    """Hech narsa yozilmagan terminal suhbati ro'yxatni ifloslantirmasin."""
    if sent_any:
        return
    try:
        async with httpx.AsyncClient(timeout=5) as http:
            await http.delete(f"{base}/api/sessions/{session_id}")
    except httpx.HTTPError:
        pass


async def run_terminal(base: str, session_id: str, home: Path) -> None:
    import websockets

    ensure_utf8(sys.stdout)
    ensure_utf8(sys.stderr)
    console = Console()
    renderer = Renderer(console)
    pending_skill = ""
    typed = [""]  # navbat davomida yozib qo'yilgan matn (keyingi qatorga default)
    ws_ref: list = []  # joriy ulanish: Shift+Tab tugmasi unga `avto` yuboradi

    def toggle_auto() -> None:
        if ws_ref:
            send_avto(ws_ref[0])

    inp = _Input(home, renderer, toggle_auto)
    try:
        from elnazariy.config import load_settings

        ui = load_settings()
    except Exception:  # noqa: BLE001 — buzuq config bannerni to'xtatmasin
        from elnazariy.config import Settings

        ui = Settings()
    first_connect = True  # banner va tovush faqat birinchi ulanishda

    while True:  # har aylanish — bitta suhbat (/yangi yangisiga o'tkazadi)
        control: asyncio.Queue[dict] = asyncio.Queue()
        uri = base.replace("http://", "ws://") + f"/ws/{session_id}"
        async with websockets.connect(uri, max_size=None) as ws:
            first = json.loads(await ws.recv())
            if first.get("type") == "error":
                console.print(Text(f"✗ {first.get('message')}", style="bold red"))
                return
            sess = first["session"]
            renderer.model, renderer.workspace = first.get("model", ""), sess["workspace"]
            renderer.auto = bool(first.get("auto_approve"))
            ws_ref[:] = [ws]
            if first_connect and ui.banner:
                from elnazariy.client.banner import print_banner

                print_banner(console, __version__, first.get("model") or "", first.get("stt_model") or "",
                             sess["workspace"], ascii_mode=renderer.g is ASCII_GLYPHS)
            else:
                console.print(render_banner(__version__, first.get("model") or "", first.get("stt_model") or "",
                                            sess["workspace"], renderer.g))
                console.print(Text("  /yordam — buyruqlar · Esc — toʻxtatish · Ctrl+D — chiqish", style="dim"))
            if first_connect:
                from elnazariy.client.sound import play_startup_sound

                play_startup_sound(ui.startup_sound)
            first_connect = False
            if first.get("messages"):
                console.print(Text(f"(davom etilmoqda: {len(first['messages'])} ta oldingi xabar)", style="dim"))

            log = home / "terminal.log"

            async def receiver():
                try:
                    async for raw in ws:
                        msg = json.loads(raw)
                        safe_handle(renderer, msg, log)
                        if msg.get("type") in ("approval", "done", "error"):
                            await control.put(msg)
                finally:  # ulanish uzilsa ham kutayotgan navbat ozod bo'lsin
                    await control.put({"type": "error", "message": "Server bilan aloqa uzildi"})

            recv_task = asyncio.create_task(receiver())

            async def wait_turn():
                loop = asyncio.get_running_loop()
                watcher = EscWatcher(lambda: loop.call_soon_threadsafe(send_stop, ws))
                watcher.start()
                try:
                    await _wait_turn_inner(watcher)
                finally:
                    watcher.stop()
                    await asyncio.to_thread(watcher.join, 0.2)
                    typed[0] = watcher.buffer

            async def _wait_turn_inner(watcher):
                while True:
                    try:
                        msg = await control.get()
                    except asyncio.CancelledError:
                        asyncio.current_task().uncancel()
                        console.print(Text("⏹ toʻxtatilmoqda…", style="yellow"))
                        await ws.send(json.dumps({"type": "command", "name": "stop"}))
                        continue
                    if msg["type"] == "approval":
                        watcher.paused = True  # menyu o'z tugmalarini o'qiydi
                        try:
                            res = await inp.choose_approval(bool(msg.get("danger") or msg.get("no_always")))
                        except (EOFError, KeyboardInterrupt):
                            res = "no"
                        finally:
                            watcher.paused = False
                        await ws.send(json.dumps({"type": "approve", "id": msg["id"],
                                                  "allow": res != "no", "always": res == "always"}))
                    else:
                        return

            switch = False
            sent_any = False
            try:
                while True:
                    try:
                        line = await inp.ask("› ", typed[0])
                        typed[0] = ""
                    except KeyboardInterrupt:
                        continue
                    except EOFError:
                        return
                    if not line.strip():
                        continue
                    cmd = parse_command(line)
                    if cmd:
                        name, arg = cmd
                        if name in ("chiqish", "exit", "quit"):
                            return
                        if name == "yordam":
                            console.print(HELP)
                        elif name == "yangi":
                            session_id = await _create_session(base, Path(sess["workspace"]))
                            switch = True
                            break
                        elif name == "avto":
                            await ws.send(json.dumps({"type": "command", "name": "avto", "arg": None}))
                        elif name == "model":
                            if arg:
                                await ws.send(json.dumps({"type": "command", "name": "model", "arg": arg}))
                            else:
                                console.print("Foydalanish: /model NOM")
                        elif name == "skill":
                            pending_skill = arg
                            console.print(Text(f"Keyingi xabarda '{arg}' skilli ishlatiladi.", style="dim"))
                        elif name == "xotira":
                            f = home / "memory.md"
                            console.print(f.read_text(encoding="utf-8") if f.is_file() else "(xotira boʻsh)")
                        elif name in ("yaxshi", "yomon"):
                            note = await send_feedback(base, sess["id"], 1 if name == "yaxshi" else -1,
                                                       arg if name == "yomon" else "")
                            console.print(Text(note, style="dim"))
                        elif name == "papka":
                            console.print(f"📁 {sess['workspace']}")
                        else:
                            console.print(f"Nomaʼlum buyruq: /{name}. /yordam ni koʻring.")
                        continue
                    text = line
                    if pending_skill:
                        text = f"Avval load_skill bilan '{pending_skill}' skillini yukla va unga amal qil. Vazifa: {line}"
                        pending_skill = ""
                    while not control.empty():  # eskirgan signallar
                        control.get_nowait()
                    text, files = parse_attachments(text, sess["workspace"])
                    renderer.sent(text)
                    sent_any = True
                    await ws.send(json.dumps({"type": "user", "text": text, "files": files}))
                    await wait_turn()
            finally:
                recv_task.cancel()
                renderer.spin_stop()
                old_id = sess["id"]
                await cleanup_empty_session(base, old_id, sent_any or bool(first.get("messages")))
            if not switch:
                return
