"""Lokal server: suhbatlar (REST) + jonli hodisalar (WebSocket). Ilova va terminal shu serverga ulanadi.

Xavfsizlik: faqat 127.0.0.1. Host sarlavhasi tekshiriladi (DNS rebinding), brauzerdan kelgan so'rovlarda
Origin faqat serverning o'zi bo'lishi mumkin (begona sayt WebSocket orqali agentni boshqara olmaydi).
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import uuid
from pathlib import Path

from fastapi import (
    BackgroundTasks,
    FastAPI,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from elnazariy import __version__
from elnazariy.agent.events import ApprovalRequest, Done, Error
from elnazariy.agent.loop import NUDGES
from elnazariy.config import Settings
from elnazariy.runtime import build_registry
from elnazariy.safety.guard import DANGER_PREFIX
from elnazariy.server.scheduler import LATE_MARK, Scheduler
from elnazariy.skills import all_skills, expand_skill_command
from elnazariy.store import SessionStore

STATIC = Path(__file__).parent / "static"
PACKAGE = Path(__file__).resolve().parent.parent


def compute_build() -> str:
    """Kod versiyasi barmoq izi: paket fayllari (yo'l + o'zgartirilgan vaqt). Launcher eski kodli serverni
    aniqlab, avtomatik qayta ishga tushiradi (aks holda yangilanishdan keyin eski server ishlayveradi)."""
    import hashlib

    h = hashlib.sha1()
    for p in sorted(PACKAGE.rglob("*")):
        if p.suffix in (".py", ".html", ".js", ".css", ".md") and "__pycache__" not in p.parts:
            h.update(f"{p.relative_to(PACKAGE).as_posix()}:{p.stat().st_mtime_ns}".encode())
    return h.hexdigest()[:12]
APPROVAL_TIMEOUT = 300
MAX_UPLOAD = 25 * 1024 * 1024
UPLOAD_DIR = "biriktirmalar"
MAX_FILE = 20 * 1024 * 1024  # /api/file: rasm hajmi chegarasi
MAX_TEXT = 1024 * 1024  # matn oldindan ko'rish chegarasi
MAX_DOC = 20 * 1024 * 1024  # xlsx/docx oldindan ko'rish uchun fayl hajmi chegarasi
PREVIEW_ROWS, PREVIEW_COLS = 200, 30
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
               ".gif": "image/gif"}  # SVG ataylab yo'q (skript ishga tushirishi mumkin)


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, (bool, int, float, str)):
        return v
    return str(v)


def _table_preview(p: Path, sheet: str | None) -> dict:
    if p.suffix.lower() == ".xlsx":
        import openpyxl

        wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
        try:
            names = list(wb.sheetnames)
            ws = wb[sheet if sheet in names else names[0]]
            rows = [[_cell(c) for c in r[:PREVIEW_COLS]] for r in ws.iter_rows(max_row=PREVIEW_ROWS, values_only=True)]
            for r in rows:  # read_only rejimi qatorni varaq kengligigacha bo'sh kataklar bilan to'ldiradi
                while r and r[-1] == "":
                    r.pop()
            while rows and not rows[-1]:
                rows.pop()
        finally:
            wb.close()
        return {"kind": "table", "sheets": names, "rows": rows}
    import csv

    with p.open("r", encoding="utf-8-sig", newline="") as f:
        rows = [row[:PREVIEW_COLS] for _, row in zip(range(PREVIEW_ROWS), csv.reader(f))]
    return {"kind": "table", "sheets": [p.stem], "rows": rows}


def build_preview(p: Path, sid: str, raw_path: str, sheet: str | None = None) -> dict:
    """Fayl turiga qarab oldindan ko'rish. O'qib bo'lmasa yoki noma'lum tur — {"kind": "none"}."""
    from urllib.parse import quote

    ext, none = p.suffix.lower(), {"kind": "none"}
    size = p.stat().st_size
    try:
        if ext in IMAGE_TYPES:
            if size > MAX_FILE:
                return none
            return {"kind": "image", "url": f"/api/file/{sid}?path={quote(raw_path, safe='/')}"}
        if ext in (".xlsx", ".csv"):
            return _table_preview(p, sheet) if size <= MAX_DOC or ext == ".csv" else none
        if ext == ".docx":
            from elnazariy.tools.office import _read_docx

            return {"kind": "doc", "markdown": _read_docx(p)[:MAX_TEXT]} if size <= MAX_DOC else none
        if size > MAX_TEXT:
            return none
        data = p.read_bytes()
        if b"\x00" in data:
            return none
        return {"kind": "text", "text": data.decode("utf-8")}
    except Exception:  # noqa: BLE001 — buzuq/shifrlangan/UTF-8 emas fayl: ko'rib bo'lmaydi
        return none


def _is_real_user(m: dict) -> bool:
    """Foydalanuvchi navbati (loop qo'shgan RETRY_* tuzatish so'rovlari emas)."""
    return m.get("role") == "user" and m.get("content") not in NUDGES


def _last_real_user(messages: list[dict]) -> int | None:
    return next((i for i in range(len(messages) - 1, -1, -1) if _is_real_user(messages[i])), None)


def _guard_read(request: Request) -> None:
    """Fayl o'qiydigan GET lar: brauzer begona saytdan (<img>, fetch) so'rov yuborsa rad etiladi.
    Origin/Host tekshiruvi GuardMiddleware da; Origin yubormaydigan <img> uchun Sec-Fetch-Site."""
    if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        raise HTTPException(403, "Ruxsat yoʻq (begona manba)")


def split_attachments(files: list[str] | None, workspace: Path) -> tuple[list[str], list[str], list[str]]:
    """(rasmlar — to'liq yo'l, boshqa fayllar — nisbiy, qabul qilingan barcha nisbiy yo'llar).
    Workspace'dan tashqaridagi yoki mavjud bo'lmagan fayllar e'tiborsiz qoldiriladi."""
    from elnazariy.tools.paths import rel, resolve_path
    from elnazariy.tools.vision import IMAGE_EXT

    images, others, accepted = [], [], []
    for f in files or []:
        try:
            p = resolve_path(str(f), workspace, write=False)
        except PermissionError:
            continue
        if not p.is_file():
            continue
        name = rel(p, workspace)
        accepted.append(name)
        (images.append(str(p)) if p.suffix.lower() in IMAGE_EXT else others.append(name))
    return images, others, accepted
EMPTY_MCP = '{\n  "mcpServers": {}\n}'


class GuardMiddleware:
    """Host va Origin tekshiruvi (HTTP va WebSocket uchun)."""

    def __init__(self, app, settings: Settings):
        self.app = app
        self.settings = settings

    def _allowed(self, scope) -> bool:
        port = self.settings.port
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}", "127.0.0.1", "localhost"}
        if headers.get("host", "") not in hosts:
            return False
        origin = headers.get("origin")
        return origin is None or origin in {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and not self._allowed(scope):
            if scope["type"] == "http":
                body = json.dumps({"detail": "Ruxsat yoʻq (begona manba)"}).encode()
                await send({"type": "http.response.start", "status": 403,
                            "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body", "body": body})
            else:
                await receive()
                await send({"type": "websocket.close", "code": 4003})
            return
        await self.app(scope, receive, send)


class Runtime:
    def __init__(self, session, settings: Settings):
        self.session = session
        self.settings = settings
        self.agent = None
        self.clients: set[WebSocket] = set()
        self.task: asyncio.Task | None = None
        self.busy = False
        self.approvals: dict[str, asyncio.Future] = {}
        self.dangerous: set[str] = set()  # xavfli so'rov id lari — 'doim' ularga berilmaydi
        self.approval_tools: dict[str, str] = {}
        self.always: set[str] = set()  # shu suhbatda doim ruxsat berilgan asboblar

    def settings_json(self) -> dict:
        return {"type": "settings", "auto_approve": self.settings.auto_approve, "model": self.settings.model}


NO_ALWAYS_TOOLS = frozenset({"delete_path", "git_undo_file"})  # har safar alohida ruxsat: «doim» berilmaydi


class Hub:
    def __init__(self, settings: Settings, store: SessionStore, agent_factory):
        self.settings = settings
        self.store = store
        self.agent_factory = agent_factory
        self.runtimes: dict[str, Runtime] = {}
        self.global_clients: set[WebSocket] = set()

    # ---------- yuborish ----------
    async def _send_all(self, clients: set[WebSocket], msg: dict) -> int:
        """Yuborilgan mijozlar soni."""
        sent = 0
        for ws in list(clients):
            try:
                await ws.send_json(msg)
                sent += 1
            except Exception:  # noqa: BLE001 — uzilgan mijoz
                clients.discard(ws)
        return sent

    async def broadcast(self, rt: Runtime, msg: dict) -> int:
        return await self._send_all(rt.clients, msg)

    async def broadcast_global(self, msg: dict) -> int:
        return await self._send_all(self.global_clients, msg)

    # ---------- sessiya ----------
    def runtime(self, session_id: str) -> Runtime | None:
        rt = self.runtimes.get(session_id)
        if rt is not None:
            return rt
        session = self.store.get(session_id)
        if session is None:
            return None
        rt = Runtime(session, dataclasses.replace(self.settings))
        rt.agent = self.agent_factory(session, rt.settings, self._approver(rt))
        rt.agent.load_history([{k: v for k, v in m.items() if k != "retry"} for m in self.store.messages(session_id)])
        self.runtimes[session_id] = rt
        return rt

    def drop(self, session_id: str) -> None:
        rt = self.runtimes.pop(session_id, None)
        if rt and rt.task and not rt.task.done():
            rt.task.cancel()

    def _approver(self, rt: Runtime):
        async def approve(tool: str, summary: str, emit=None) -> bool:
            """emit berilsa so'rov agent hodisalar navbatidan o'tadi — tool_start dan keyin keladi (tartib)."""
            if not rt.clients:  # hech kim ko'rmayapti — xavfli amal rad etiladi
                return False
            danger = summary.startswith(DANGER_PREFIX)
            if tool in rt.always and not danger and tool not in NO_ALWAYS_TOOLS:
                return True
            aid = uuid.uuid4().hex[:10]
            if danger:
                rt.dangerous.add(aid)
            fut = asyncio.get_running_loop().create_future()
            rt.approvals[aid] = fut
            rt.approval_tools[aid] = tool
            try:
                request = ApprovalRequest(aid, tool, summary, danger, tool in NO_ALWAYS_TOOLS)
                if emit is not None:
                    await emit(request)
                else:
                    await self.broadcast(rt, request.to_json())
                return await asyncio.wait_for(fut, APPROVAL_TIMEOUT)
            except TimeoutError:
                return False
            finally:
                rt.approvals.pop(aid, None)
                rt.dangerous.discard(aid)
                rt.approval_tools.pop(aid, None)

        return approve

    async def run_turn(self, rt: Runtime, text: str, files: list[str] | None = None) -> tuple[bool, str]:
        rt.busy = True
        start = len(rt.agent.history)
        result: tuple[bool, str] = (False, "Javob yoʻq")
        images, others, accepted = split_attachments(files, Path(rt.session.workspace))
        echo = {"type": "user_echo", "text": text}
        if accepted:
            echo["files"] = accepted
        await self.broadcast(rt, echo)
        model_text = expand_skill_command(text, self.settings) or text
        if others:
            model_text += f"\n\n[Biriktirilgan fayllar (ish papkasida): {', '.join(others)}]"
        try:
            async for event in rt.agent.run(model_text, images=images or None):
                await self.broadcast(rt, event.to_json())
                if isinstance(event, Done):
                    result = (True, event.text)
                elif isinstance(event, Error):
                    result = (False, event.message)
        except asyncio.CancelledError:
            result = (False, "Toʻxtatildi (foydalanuvchi soʻrovi bilan)")
            await self.broadcast(rt, Error(result[1]).to_json())
        finally:
            for i, m in enumerate(rt.agent.history[start:]):
                if i == 0 and m.get("role") == "user":  # asl matn+fayllar: retry shuni qayta yuboradi (annotate qilinmagan)
                    m = {**m, "retry": {"text": text, "files": files or []}}
                self.store.append(rt.session.id, m)
            rt.busy = False
            s = self.store.get(rt.session.id)
            if s:
                await self.broadcast_global({"type": "session_updated", "session": s.to_json()})
        return result

    async def command(self, rt: Runtime, name: str, arg) -> None:
        if name == "avto":
            rt.settings.auto_approve = (not rt.settings.auto_approve) if arg is None else bool(arg)
            await self.broadcast(rt, rt.settings_json())
        elif name == "model" and arg:
            rt.settings.model = str(arg).strip()
            await self.broadcast(rt, rt.settings_json())
        elif name == "stop":
            if rt.task and not rt.task.done():
                rt.task.cancel()
        elif name == "retry":
            await self.retry(rt)

    async def retry(self, rt: Runtime) -> None:
        """Oxirgi user xabarini (va undan keyingilarni) tarixdan olib tashlab, o'sha matn bilan qayta ishlaydi."""
        if rt.busy:
            await self.broadcast(rt, Error("Agent band, kuting yoki toʻxtating").to_json())
            return
        hist = rt.agent.history
        h_idx = _last_real_user(hist)
        saved = self.store.messages(rt.session.id)
        s_idx = _last_real_user(saved)
        if h_idx is None or s_idx is None:
            await self.broadcast(rt, Error("Qayta soʻraydigan xabar yoʻq").to_json())
            return
        raw = saved[s_idx].get("retry") or {}
        text = str(raw.get("text") or saved[s_idx].get("content", ""))
        files = raw.get("files") or None
        del hist[h_idx:]
        self.store.truncate(rt.session.id, s_idx)  # seq 0 dan uzluksiz — indeks = seq
        rt.busy = True
        rt.task = asyncio.create_task(self.run_turn(rt, text, files))


def _validate_workspace(path: str) -> Path:
    p = Path(path).expanduser()
    if not p.is_dir():
        raise HTTPException(400, f"Papka topilmadi: {path}")
    return p.resolve()


def _tool_source(spec) -> str:
    if spec.external:
        return "mcp"
    module = getattr(spec.handler, "__module__", "") or ""
    return "plagin" if module.startswith("elnazariy_plugin_") else "ichki"


_BENIGN_WINERRORS = (10053, 10054)


def quiet_connection_reset(loop, context: dict) -> None:
    """Brauzer/mijoz ulanishni uzganda Windows Proactor `_call_connection_lost` da ConnectionResetError
    (WinError 10054/10053) tashlaydi — zararsiz shovqin. Boshqa istisnolar default handlerga uzatiladi."""
    exc = context.get("exception")
    if isinstance(exc, ConnectionError) and (
        getattr(exc, "winerror", None) in _BENIGN_WINERRORS or isinstance(exc, ConnectionResetError)
    ):
        return
    loop.default_exception_handler(context)


def create_app(settings: Settings, store: SessionStore, agent_factory, registry=None, mcp=None,
               warmup=None, on_shutdown=None, voice=None, tts=None, toast=None, reminder_interval=15) -> FastAPI:
    """toast(title, body) -> bool: Windows bildirishnomasi yuboruvchi (None — yuborilmaydi; testlarda shunday)."""
    build = compute_build()
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(_app):
        asyncio.get_running_loop().set_exception_handler(quiet_connection_reset)
        if mcp is not None:
            await mcp.start()  # MCP asboblari ro'yxatga tushgach isitamiz (asboblar sxemasi keshda bo'lsin)
        warm = asyncio.create_task(warmup()) if warmup is not None else None
        remind_task = asyncio.create_task(scheduler.run())
        try:
            yield
        finally:
            remind_task.cancel()
            if warm is not None and not warm.done():
                warm.cancel()
            if mcp is not None:
                await mcp.stop()

    app = FastAPI(title="Elnazariy", version=__version__, lifespan=lifespan)
    hub = Hub(settings, store, agent_factory)
    registry = registry or build_registry(settings)

    async def notify_reminder(event: dict) -> bool:
        """Hamma ilova oynalariga (global) va ochiq suhbatlarga (terminal) + Windows bildirishnomasi.
        Yetkazilgan boʻlsa True: kamida bitta mijoz oldi yoki bildirishnoma koʻrsatildi."""
        sent = await hub.broadcast_global(event)
        for rt in list(hub.runtimes.values()):
            sent += await hub.broadcast(rt, event)
        shown = False
        if toast is not None:
            text = event["text"] + (LATE_MARK if event.get("late") else "")
            shown = bool(await asyncio.to_thread(toast, "Elnazariy — eslatma", text))
        return sent > 0 or shown

    scheduler = Scheduler(store, notify_reminder, reminder_interval)
    app.state.hub = hub
    app.state.registry = registry

    # ---------- REST ----------
    @app.get("/health")
    def health():
        return {"ok": True, "model": settings.model, "version": __version__, "port": settings.port,
                "home": str(settings.home), "build": build}

    @app.post("/api/shutdown")
    async def shutdown(background: BackgroundTasks):
        """Serverni to'xtatish (ilovadagi "O'chirish" tugmasi, `elnazariy stop`). Ilova oynalari ham yopiladi."""
        await hub.broadcast_global({"type": "server_shutdown"})
        for rt in list(hub.runtimes.values()):
            if rt.task and not rt.task.done():
                rt.task.cancel()
        if on_shutdown is not None:
            async def later():
                await asyncio.sleep(0.2)  # javob mijozga yetib borsin
                on_shutdown()

            background.add_task(later)
        return {"ok": True}

    @app.get("/api/models")
    async def models():
        import httpx

        try:
            async with httpx.AsyncClient(timeout=3) as http:
                r = await http.get(f"{settings.ollama_url}/api/tags")
                items = r.json().get("models", [])
        except (httpx.HTTPError, ValueError):
            return {"current": settings.model, "models": [], "error": "Ollama ishlamayapti — modellar roʻyxati yoʻq"}
        return {"current": settings.model,
                "models": [{"name": m["name"], "size_gb": round(m.get("size", 0) / 1e9, 1)} for m in items]}

    @app.get("/api/sessions")
    def list_sessions():
        return [s.to_json() for s in store.list()]

    @app.post("/api/sessions")
    async def create_session(body: dict):
        ws = _validate_workspace(str(body.get("workspace") or Path.home()))
        source = body.get("source") if body.get("source") in ("app", "terminal", "jarvis") else "app"
        s = store.create(ws, source)
        await hub.broadcast_global({"type": "session_created", "session": s.to_json()})
        return s.to_json()

    @app.get("/api/sessions/{sid}")
    def get_session(sid: str):
        s = store.get(sid)
        if s is None:
            raise HTTPException(404, "Suhbat topilmadi")
        return {**s.to_json(), "messages": store.messages(sid)}

    @app.patch("/api/sessions/{sid}")
    async def patch_session(sid: str, body: dict):
        if store.get(sid) is None:
            raise HTTPException(404, "Suhbat topilmadi")
        if "title" in body:
            store.rename(sid, str(body["title"]))
        if "workspace" in body:
            rt = hub.runtimes.get(sid)
            if rt and rt.busy:
                raise HTTPException(409, "Agent band — papkani keyin almashtiring")
            store.set_workspace(sid, _validate_workspace(str(body["workspace"])))
            hub.drop(sid)
        s = store.get(sid)
        await hub.broadcast_global({"type": "session_updated", "session": s.to_json()})
        return s.to_json()

    @app.delete("/api/sessions/{sid}")
    async def delete_session(sid: str):
        hub.drop(sid)
        store.delete(sid)
        await hub.broadcast_global({"type": "session_deleted", "id": sid})
        return {"ok": True}

    @app.post("/api/upload/{sid}")
    def upload(sid: str, body: dict):
        """Ilovaga tashlangan faylni ish papkasidagi biriktirmalar/ ga saqlaydi (ustidan yozmaydi)."""
        import base64
        import binascii

        s = store.get(sid)
        if s is None:
            raise HTTPException(404, "Suhbat topilmadi")
        name = Path(str(body.get("name", "")).replace("\\", "/")).name.strip() or "fayl"
        try:
            data = base64.b64decode(str(body.get("data", "")), validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(400, "Fayl maʼlumoti notoʻgʻri") from None
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, f"Fayl juda katta (maks {MAX_UPLOAD // (1024 * 1024)} MB)")
        folder = Path(s.workspace) / UPLOAD_DIR
        folder.mkdir(parents=True, exist_ok=True)
        stem, suffix = Path(name).stem, Path(name).suffix
        dest, n = folder / name, 2
        while dest.exists():
            dest, n = folder / f"{stem} ({n}){suffix}", n + 1
        dest.write_bytes(data)
        return {"path": f"{UPLOAD_DIR}/{dest.name}"}

    def _safe_file(sid: str, path: str) -> Path:
        s = store.get(sid)
        if s is None:
            raise HTTPException(404, "Suhbat topilmadi")
        from elnazariy.tools.paths import resolve_path

        try:
            p = resolve_path(path, Path(s.workspace), write=False)
        except (PermissionError, OSError, ValueError) as e:
            raise HTTPException(403, str(e) if isinstance(e, PermissionError) else "Yoʻl notoʻgʻri") from None
        if not p.is_file():
            raise HTTPException(404, "Fayl topilmadi")
        return p

    @app.get("/api/preview/{sid}")
    def preview(sid: str, path: str, request: Request, sheet: str | None = None):
        _guard_read(request)
        return build_preview(_safe_file(sid, path), sid, path, sheet)

    @app.get("/api/file/{sid}")
    def serve_file(sid: str, path: str, request: Request):
        _guard_read(request)
        p = _safe_file(sid, path)
        media = IMAGE_TYPES.get(p.suffix.lower())
        if media is None:
            raise HTTPException(403, "Faqat rasm fayllari beriladi")
        if p.stat().st_size > MAX_FILE:
            raise HTTPException(413, f"Fayl juda katta (maks {MAX_FILE // (1024 * 1024)} MB)")
        return FileResponse(p, media_type=media, headers={"X-Content-Type-Options": "nosniff"})

    @app.post("/api/focus/{sid}")
    async def focus(sid: str):
        await hub.broadcast_global({"type": "focus_session", "id": sid})
        return {"ok": True}

    @app.get("/api/tools")
    def tools():
        return [
            {"name": n, "description": registry.spec(n).description, "risk": registry.spec(n).risk,
             "source": _tool_source(registry.spec(n))}
            for n in registry.names()
        ]

    @app.get("/api/skills")
    def skills():
        return [{"name": s.name, "description": s.description, "path": str(s.path)} for s in all_skills(settings)]

    @app.get("/api/mcp")
    def get_mcp():
        f = settings.home / "mcp.json"
        return {"text": f.read_text(encoding="utf-8") if f.is_file() else EMPTY_MCP}

    @app.get("/api/mcp/status")
    def mcp_status():
        return mcp.status() if mcp is not None else {}

    @app.put("/api/mcp")
    def put_mcp(body: dict):
        text = str(body.get("text", ""))
        try:
            data = json.loads(text)
            if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
                raise ValueError("mcpServers obyekt boʻlishi kerak")
        except ValueError as e:
            raise HTTPException(400, f"JSON xatosi: {e}") from None
        settings.home.mkdir(parents=True, exist_ok=True)
        (settings.home / "mcp.json").write_text(text, encoding="utf-8")
        return {"ok": True, "eslatma": "Oʻzgarish server qayta ishga tushganda kuchga kiradi"}

    @app.post("/api/ask")
    async def ask(body: dict):
        text = str(body.get("text", "")).strip()
        if not text:
            raise HTTPException(400, "text boʻsh")
        ws = _validate_workspace(str(body.get("workspace") or Path.home()))
        s = store.create(ws, "jarvis")
        await hub.broadcast_global({"type": "session_created", "session": s.to_json()})
        rt = hub.runtime(s.id)
        ok, answer = await hub.run_turn(rt, text)
        return {"ok": ok, "text": answer, "session_id": s.id}

    # ---------- 👍/👎 baholar (eval va o'qitish uchun ma'lumot) ----------
    @app.post("/api/feedback/{sid}")
    def set_feedback(sid: str, body: dict):
        if store.get(sid) is None:
            raise HTTPException(404, "Suhbat topilmadi")
        try:
            rating = int(body.get("rating", 0))
        except (TypeError, ValueError):
            raise HTTPException(400, "rating son boʻlishi kerak") from None
        text = body.get("text")
        rt = hub.runtimes.get(sid)
        model = (rt.settings.model if rt is not None else settings.model) or ""
        try:
            res = store.set_feedback(sid, rating, None if text is None else str(text),
                                     str(body.get("comment") or ""), model)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        if res is None:
            raise HTTPException(404, "Baholanadigan javob topilmadi")
        return res

    @app.get("/api/feedback/{sid}")
    def get_feedback(sid: str):
        return [{"seq": f["seq"], "rating": f["rating"], "comment": f["comment"], "answer": f["answer"]}
                for f in store.feedback(sid)]

    @app.get("/api/feedback")
    def all_feedback():
        return store.feedback()

    # ---------- ovoz: mikrofon (STT) va ovozli javob (TTS) ----------
    @app.get("/api/voice/status")
    def voice_status():
        st = voice.status() if voice is not None else {
            "state": "idle", "available": False, "problem": "Ovoz moduli ulanmagan", "level": 0.0, "seconds": 0.0,
            "error": ""}
        problem = tts.available() if tts is not None else "Ovozli javob moduli ulanmagan"
        return {**st, "tts_available": problem is None, "tts_problem": problem or ""}

    @app.post("/api/voice/start")
    async def voice_start():
        from elnazariy.voice.manager import VoiceBusy, VoiceUnavailable

        if voice is None:
            raise HTTPException(503, "Ovoz moduli ulanmagan")
        if any(rt.busy for rt in hub.runtimes.values()):
            raise HTTPException(409, "Agent javob yozyapti — tugashini kuting yoki toʻxtating")
        try:
            await voice.start()
        except VoiceBusy as e:
            raise HTTPException(409, str(e)) from None
        except VoiceUnavailable as e:
            raise HTTPException(503, str(e)) from None
        return voice.status()

    @app.post("/api/voice/stop")
    async def voice_stop():
        if voice is None:
            raise HTTPException(503, "Ovoz moduli ulanmagan")
        text = await voice.stop()
        return {"text": text, "error": voice.status()["error"]}

    @app.post("/api/voice/cancel")
    async def voice_cancel():
        if voice is not None:
            await voice.cancel()
        return {"ok": True}

    @app.post("/api/tts")
    async def speak(body: dict):
        from fastapi.responses import Response

        text = str(body.get("text", ""))
        if not text.strip():
            raise HTTPException(400, "Matn boʻsh")
        problem = tts.available() if tts is not None else "Ovozli javob moduli ulanmagan"
        if problem:
            raise HTTPException(503, problem)
        try:
            wav = await asyncio.to_thread(tts.synthesize, text)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(500, f"Ovoz yaratib boʻlmadi: {e}") from None
        if not wav:
            raise HTTPException(400, "Oʻqiladigan matn yoʻq (faqat kod yoki formula)")
        return Response(wav, media_type="audio/wav")

    # ---------- WebSocket ----------
    @app.websocket("/ws/events")
    async def ws_events(ws: WebSocket):
        await ws.accept()
        hub.global_clients.add(ws)
        try:
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            hub.global_clients.discard(ws)

    @app.websocket("/ws/{sid}")
    async def ws_session(ws: WebSocket, sid: str):
        await ws.accept()
        rt = hub.runtime(sid)
        if rt is None:
            await ws.send_json(Error(f"Suhbat topilmadi: {sid}").to_json())
            await ws.close()
            return
        rt.clients.add(ws)
        try:
            await ws.send_json({
                "type": "history", "messages": store.messages(sid), "session": store.get(sid).to_json(),
                "busy": rt.busy, "auto_approve": rt.settings.auto_approve, "model": rt.settings.model,
                "stt_model": rt.settings.stt_model,
            })
            while True:
                msg = await ws.receive_json()
                kind = msg.get("type")
                if kind == "user":
                    text = str(msg.get("text", "")).strip()
                    if not text:
                        continue
                    if rt.busy:
                        await ws.send_json(Error("Agent band, kuting yoki toʻxtating").to_json())
                        continue
                    if voice is not None and voice.state != "idle":
                        await ws.send_json(Error("Mikrofon yoqilgan — avval uni oʻchiring").to_json())
                        continue
                    rt.busy = True
                    files = msg.get("files") if isinstance(msg.get("files"), list) else None
                    rt.task = asyncio.create_task(hub.run_turn(rt, text, files))
                elif kind == "approve":
                    aid = str(msg.get("id"))
                    fut = rt.approvals.get(aid)
                    if fut and not fut.done():
                        allow = bool(msg.get("allow"))
                        tool = rt.approval_tools.get(aid)
                        if allow and msg.get("always") is True and aid not in rt.dangerous and tool and tool not in NO_ALWAYS_TOOLS:
                            rt.always.add(tool)
                        fut.set_result(allow)
                elif kind == "command":
                    if msg.get("name") == "retry" and voice is not None and voice.state != "idle":
                        await ws.send_json(Error("Mikrofon yoqilgan — avval uni oʻchiring").to_json())
                        continue
                    await hub.command(rt, str(msg.get("name")), msg.get("arg"))
        except (WebSocketDisconnect, json.JSONDecodeError):
            pass
        finally:
            rt.clients.discard(ws)

    # ---------- ilova sahifasi ----------
    if STATIC.is_dir():
        app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index():
        page = STATIC / "index.html"
        if page.is_file():
            return FileResponse(page)
        return HTMLResponse("<h1>Elnazariy server ishlayapti</h1>")

    return GuardMiddleware(app, settings)
