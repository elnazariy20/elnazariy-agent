"""Terminal mijozi: serverdagi suhbatga ulanadi, javobni jonli Markdown bilan chizadi, ruxsat so'raydi."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import httpx
from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown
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
  /papka           joriy ish papkasi
  /chiqish         chiqish (yoki Ctrl+D)
Alt+Enter — yangi qator, Enter — yuborish, ishlayotganda Ctrl+C — toʻxtatish.
Ruxsat soʻralganda: h = ha, y = yoʻq."""

MARK = {"kutilmoqda": "☐", "bajarilmoqda": "◐", "bajarildi": "☑"}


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
            self.c.print(Text(f"⏺ {e['name']}({_args_summary(e.get('args', {}))})", style="cyan"))
        elif t == "tool_end":
            lines = (e.get("output") or "").splitlines() or [""]
            first = ("" if e.get("ok") else "✗ ") + lines[0][:120]
            out = [f"  ⎿ {first}"] + [f"    {ln[:120]}" for ln in lines[1:3]]
            if len(lines) > 3:
                out.append(f"    … (+{len(lines) - 3} qator)")
            self.c.print(Text("\n".join(out), style="dim" if e.get("ok") else "red"))
            for f in e.get("files") or []:
                self.c.print(Text(f"    📄 {f}", style="green"))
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
        elif t == "settings":
            self.c.print(Text(f"(avto-ruxsat: {'yoqilgan' if e.get('auto_approve') else 'oʻchiq'}, "
                              f"model: {e.get('model')})", style="dim"))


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
    def __init__(self, home: Path):
        self.tty = sys.stdin.isatty()
        self.session = None
        if self.tty:
            from prompt_toolkit import PromptSession
            from prompt_toolkit.history import FileHistory
            from prompt_toolkit.key_binding import KeyBindings

            kb = KeyBindings()

            @kb.add("escape", "enter")
            def _(event):
                event.current_buffer.insert_text("\n")

            home.mkdir(parents=True, exist_ok=True)
            self.session = PromptSession(history=FileHistory(str(home / "history.txt")), key_bindings=kb)

    async def ask(self, prompt: str) -> str:
        if self.session is not None:
            from prompt_toolkit.patch_stdout import patch_stdout

            with patch_stdout():
                return await self.session.prompt_async(prompt)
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


async def run_terminal(base: str, session_id: str, home: Path) -> None:
    import websockets

    console = Console()
    renderer = Renderer(console)
    inp = _Input(home)
    pending_skill = ""

    while True:  # har aylanish — bitta suhbat (/yangi yangisiga o'tkazadi)
        control: asyncio.Queue[dict] = asyncio.Queue()
        uri = base.replace("http://", "ws://") + f"/ws/{session_id}"
        async with websockets.connect(uri, max_size=None) as ws:
            first = json.loads(await ws.recv())
            if first.get("type") == "error":
                console.print(Text(f"✗ {first.get('message')}", style="bold red"))
                return
            sess = first["session"]
            console.print(Panel(
                f"[bold]Elnazariy[/bold] v{__version__} · {first.get('model')}\n📁 {sess['workspace']}\n"
                f"[dim]/yordam — buyruqlar · Ctrl+D — chiqish[/dim]",
                border_style="magenta", expand=False))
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
                while True:
                    try:
                        msg = await control.get()
                    except asyncio.CancelledError:
                        asyncio.current_task().uncancel()
                        console.print(Text("⏹ toʻxtatilmoqda…", style="yellow"))
                        await ws.send(json.dumps({"type": "command", "name": "stop"}))
                        continue
                    if msg["type"] == "approval":
                        try:
                            ans = await inp.ask("Ruxsat berasizmi? [h/y]: ")
                        except (EOFError, KeyboardInterrupt):
                            ans = "y"
                        allow = ans.strip().lower() in ("h", "ha")
                        await ws.send(json.dumps({"type": "approve", "id": msg["id"], "allow": allow}))
                    else:
                        return

            switch = False
            try:
                while True:
                    try:
                        line = await inp.ask("› ")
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
                    renderer.sent(text)
                    await ws.send(json.dumps({"type": "user", "text": text}))
                    await wait_turn()
            finally:
                recv_task.cancel()
            if not switch:
                return
