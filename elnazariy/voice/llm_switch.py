"""Ollama modellarini videokartadan tushirish va qaytarish (mikrofon ishlaganda STT uchun joy bo'shatiladi)."""

from __future__ import annotations

import asyncio

import httpx

from elnazariy.config import Settings


class OllamaSwitch:
    def __init__(self, settings: Settings, warmup=None, wait_seconds: float = 15.0):
        self.settings = settings
        self.warmup = warmup
        self.wait_seconds = wait_seconds

    async def _loaded(self, http: httpx.AsyncClient) -> list[str]:
        r = await http.get(f"{self.settings.ollama_url}/api/ps")
        return [m["name"] for m in r.json().get("models", [])]

    async def unload(self) -> None:
        """Barcha yuklangan modellarni (LLM + embedding) tushiradi va VRAM bo'shashini kutadi."""
        try:
            async with httpx.AsyncClient(timeout=10) as http:
                for name in await self._loaded(http):
                    await http.post(f"{self.settings.ollama_url}/api/generate",
                                    json={"model": name, "keep_alive": 0})
                loop = asyncio.get_running_loop()
                deadline = loop.time() + self.wait_seconds
                while await self._loaded(http) and loop.time() < deadline:
                    await asyncio.sleep(0.2)
        except (httpx.HTTPError, ValueError):
            pass  # Ollama ishlamasa — VRAM baribir bo'sh

    async def reload(self) -> None:
        """LLM ni qaytaradi va prompt keshini isitadi — keyingi savolga tez javob."""
        if self.warmup is not None:
            try:
                await self.warmup()
            except Exception:  # noqa: BLE001, S110 — isitish muvaffaqiyatsiz bo'lsa birinchi so'rov o'zi yuklaydi
                pass
