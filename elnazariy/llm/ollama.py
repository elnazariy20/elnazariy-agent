"""Ollama HTTP mijozi: streaming chat (tool calling bilan) va embedding."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterator

import httpx

from elnazariy.config import Settings


class OllamaUnavailable(Exception):
    """Ollama bilan bog'lanib bo'lmadi yoki model yo'q (xabar o'zbekcha)."""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class ChatChunk:
    text: str = ""
    thinking: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    done: bool = False


IMAGE_MAX = 1024  # px: katta skrinshot ko'rish enkoderida juda ko'p token oladi va sekinlashtiradi


def _encode_image(path: str) -> str | None:
    import base64
    import io

    from PIL import Image

    try:
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((IMAGE_MAX, IMAGE_MAX))
            buf = io.BytesIO()
            im.save(buf, format="PNG")
    except (OSError, ValueError):
        return None
    return base64.b64encode(buf.getvalue()).decode("ascii")


def prepare_messages(messages: list[dict]) -> list[dict]:
    """Tarixdagi rasm yo'llarini Ollama formatiga (base64) o'giradi. Faqat OXIRGI foydalanuvchi xabaridagi
    rasmlar yuboriladi; eskilari izoh bilan almashtiriladi (har so'rovda qayta kodlanib kontekstni to'ldirmasin)."""
    last_user = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
    out = []
    for i, m in enumerate(messages):
        if not m.get("images"):
            out.append(m)
            continue
        m2 = {k: v for k, v in m.items() if k != "images"}
        names = [Path(p).name for p in m["images"]]
        if i == last_user:
            encoded, missing = [], []
            for p, name in zip(m["images"], names):
                data = _encode_image(p)
                (encoded.append(data) if data else missing.append(name))
            if encoded:
                m2["images"] = encoded
            if missing:
                m2["content"] = f"{m2.get('content', '')}\n[Rasm topilmadi yoki ochilmadi: {', '.join(missing)}]"
        else:
            m2["content"] = f"{m2.get('content', '')}\n[Oldin biriktirilgan rasm: {', '.join(names)}]"
        out.append(m2)
    return out


class OllamaNotRunning(OllamaUnavailable):
    """Ollama'ga umuman ulanib bo'lmadi (jarayon yopilgan) — qayta yoqish mumkin."""


def _not_running(settings: Settings) -> OllamaUnavailable:
    return OllamaNotRunning(
        f"Ollama ishlamayapti ({settings.ollama_url}). "
        "Ollama ilovasini oching yoki PowerShell'da `ollama serve` buyrugʻini bering."
    )


def _parse_arguments(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
            return value if isinstance(value, dict) else {"_raw": raw}
        except json.JSONDecodeError:
            return {"_raw": raw}
    return {}


def _parse_tool_calls(items) -> list[ToolCall]:
    calls = []
    for item in items or []:
        fn = item.get("function", {})
        calls.append(
            ToolCall(
                id=item.get("id") or uuid.uuid4().hex[:8],
                name=fn.get("name", ""),
                arguments=_parse_arguments(fn.get("arguments")),
            )
        )
    return calls


class OllamaClient:
    def __init__(self, settings: Settings, timeout: float = 600.0):
        self.settings = settings
        self.timeout = httpx.Timeout(timeout, connect=5.0)
        # VRAM yetmasa True bo'ladi va keyin Ollama o'zi qatlamlarni taqsimlaydi.
        self.gpu_fallback = False
        self._size_cache: dict[str, float] = {}

    async def _model_size_mb(self, model: str) -> float | None:
        """Model fayl hajmi (MB), /api/tags dan; model nomi bo'yicha keshlanadi. Xatoda None (keshlanmaydi)."""
        if model in self._size_cache:
            return self._size_cache[model]
        try:
            async with httpx.AsyncClient(timeout=5.0) as http:
                r = await http.get(f"{self.settings.ollama_url}/api/tags")
            if r.status_code != 200:
                return None
            for m in r.json().get("models", []):
                if model in (m.get("name"), m.get("model")) and m.get("size"):
                    self._size_cache[model] = m["size"] / (1024 * 1024)
                    return self._size_cache[model]
        except Exception:  # noqa: BLE001 — hajm bilib bo'lmasa avvalgi xatti-harakat
            return None
        return None

    async def _options(self) -> dict:
        s = self.settings
        opts = {"num_ctx": s.num_ctx, "temperature": s.temperature, "top_p": s.top_p, "top_k": s.top_k}
        if not self.gpu_fallback:
            size = await self._model_size_mb(s.model)
            # Model VRAM'ga sig'masa num_gpu majburlanmaydi — Ollama qatlamlarni o'zi taqsimlaydi.
            if size is None or size <= s.vram_mb:
                opts["num_gpu"] = s.num_gpu
        return opts

    def _error(self, message: str) -> OllamaUnavailable:
        if "not found" in message and "model" in message:
            return OllamaUnavailable(
                f"Model topilmadi: {message}. Yuklab olish uchun: ollama pull {self.settings.model}"
            )
        return OllamaUnavailable(f"Ollama xatosi: {message}")

    async def chat(self, messages: list[dict], tools: list[dict]) -> AsyncIterator[ChatChunk]:
        try:
            async for chunk in self._chat_revive(messages, tools):
                yield chunk
        except OllamaUnavailable as e:
            if self.gpu_fallback or "memory" not in str(e).lower():
                raise
            self.gpu_fallback = True
            async for chunk in self._chat_once(messages, tools):
                yield chunk

    async def _chat_revive(self, messages: list[dict], tools: list[dict]) -> AsyncIterator[ChatChunk]:
        # Server uzoq ishlaydi, Ollama esa yo'l-yo'lakay yopilib qolishi mumkin (RAM kam, ilova
        # yopildi). Ulanish umuman bo'lmasa — Ollama'ni o'zimiz qayta yoqib, bir marta qayta urinamiz.
        try:
            async for chunk in self._chat_once(messages, tools):
                yield chunk
        except OllamaNotRunning:
            await ensure_ollama(self.settings, wait_seconds=30.0)
            async for chunk in self._chat_once(messages, tools):
                yield chunk

    async def _chat_once(self, messages: list[dict], tools: list[dict]) -> AsyncIterator[ChatChunk]:
        s = self.settings
        body = {
            "model": s.model,
            "messages": prepare_messages(messages),
            "stream": True,
            "think": s.think,
            "keep_alive": s.keep_alive,
            "options": await self._options(),
        }
        if tools:
            body["tools"] = tools
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as http:
                async with http.stream("POST", f"{s.ollama_url}/api/chat", json=body) as resp:
                    if resp.status_code >= 400:
                        raw = await resp.aread()
                        try:
                            msg = json.loads(raw).get("error", raw.decode("utf-8", "replace"))
                        except (json.JSONDecodeError, AttributeError):
                            msg = raw.decode("utf-8", "replace")
                        raise self._error(msg)
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        data = json.loads(line)
                        if "error" in data:
                            raise self._error(data["error"])
                        msg = data.get("message") or {}
                        yield ChatChunk(
                            text=msg.get("content") or "",
                            thinking=msg.get("thinking") or "",
                            tool_calls=_parse_tool_calls(msg.get("tool_calls")),
                            done=bool(data.get("done")),
                        )
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise _not_running(s) from None

    async def warmup(self, messages: list[dict], tools: list[dict]) -> bool:
        """Modelni yuklaydi va prompt keshini to'ldiradi (1 token) — keyingi savolda birinchi so'z tez chiqadi.
        Hech qachon xato ko'tarmaydi."""
        s = self.settings
        body = {
            "model": s.model, "messages": messages, "stream": False, "think": s.think, "keep_alive": s.keep_alive,
            "options": {**await self._options(), "num_predict": 1},
        }
        if tools:
            body["tools"] = tools
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as http:
                r = await http.post(f"{s.ollama_url}/api/chat", json=body)
                return r.status_code == 200
        except httpx.HTTPError:
            return False

    async def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            return await self._embed_once(texts)
        except OllamaNotRunning:
            await ensure_ollama(self.settings, wait_seconds=30.0)
            return await self._embed_once(texts)

    async def _embed_once(self, texts: list[str]) -> list[list[float]]:
        s = self.settings
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as http:
                resp = await http.post(
                    f"{s.ollama_url}/api/embed", json={"model": s.embed_model, "input": texts}
                )
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise _not_running(s) from None
        if resp.status_code >= 400:
            msg = resp.json().get("error", resp.text)
            if "not found" in msg:
                raise OllamaUnavailable(
                    f"Embedding modeli topilmadi. Yuklab olish uchun: ollama pull {s.embed_model}"
                )
            raise self._error(msg)
        return resp.json()["embeddings"]


def _start_ollama_server() -> bool:
    exe = shutil.which("ollama")
    if not exe:
        return False
    # DETACHED_PROCESS EMAS: konsolsiz `ollama serve` har model yuklaganda llama-server.exe uchun YANGI
    # ko'rinadigan terminal oynasi ochilardi. CREATE_NO_WINDOW — yashirin konsol, bolalar uni meros oladi.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(
        [exe, "serve"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    )
    return True


async def _is_up(settings: Settings) -> bool:
    try:
        async with httpx.AsyncClient(timeout=2.0) as http:
            r = await http.get(f"{settings.ollama_url}/api/version")
            return r.status_code == 200
    except httpx.HTTPError:
        return False


async def ensure_ollama(settings: Settings, wait_seconds: float = 10.0) -> None:
    """Ollama ishlayotganini tekshiradi; ishlamasa o'zi ishga tushirishga urinadi."""
    if await _is_up(settings):
        return
    if _start_ollama_server():
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait_seconds
        while loop.time() < deadline:
            await asyncio.sleep(0.1)
            if await _is_up(settings):
                return
    raise _not_running(settings)
