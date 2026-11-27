"""Mikrofon tugmasi holat mashinasi. Videokarta (4 GB) bir vaqtda faqat BITTA modelni sig'diradi:

    idle --start--> listening   (yozuv DARHOL boshlanadi; fonda: LLM videokartadan tushadi -> STT yuklanadi)
    listening --stop--> transcribing (fon tayyorgarligi kutiladi) -> [STT tushadi] -> idle (fon: LLM qaytadi)
    listening --cancel--> [STT tushadi] -> idle (fon: LLM qaytadi)

Modellarni almashtirish ~5-9 s oladi; foydalanuvchi shu vaqtda allaqachon gapirayotgan bo'ladi.
"""

from __future__ import annotations

import asyncio

MIN_SECONDS = 0.3  # bundan qisqa yozuv — tasodifiy bosish, modelga yuborilmaydi
SR = 16000


class VoiceBusy(Exception):
    """Mikrofon allaqachon ishlayapti yoki matnga aylantirish ketyapti."""


class VoiceUnavailable(Exception):
    """Ovoz moduli o'rnatilmagan, model topilmadi yoki mikrofon ochilmadi (xabar o'zbekcha)."""


class VoiceManager:
    def __init__(self, llm, stt, mic):
        self.llm, self.stt, self.mic = llm, stt, mic
        self.state = "idle"
        self.error = ""
        self._lock = asyncio.Lock()
        self._prep: asyncio.Task | None = None
        self._restore: asyncio.Task | None = None

    def status(self) -> dict:
        problem = self.stt.available()
        return {
            "state": self.state,
            "available": problem is None,
            "problem": problem or "",
            "ready": bool(self._prep and self._prep.done() and not self.error),
            "level": round(float(self.mic.level()), 3) if self.state == "listening" else 0.0,
            "seconds": round(float(self.mic.elapsed()), 1) if self.state == "listening" else 0.0,
            "error": self.error,
        }

    async def start(self) -> None:
        if self.state != "idle":
            raise VoiceBusy("Mikrofon allaqachon ishlayapti")
        async with self._lock:
            problem = self.stt.available()
            if problem:
                raise VoiceUnavailable(problem)
            self.error = ""
            try:
                self.mic.start()
            except Exception as e:  # noqa: BLE001
                self.error = str(e)
                raise VoiceUnavailable(str(e)) from None
            self.state = "listening"
            self._prep = asyncio.create_task(self._prepare())

    async def _prepare(self) -> None:
        """Fonda: oldingi LLM qaytishi tugasin → LLM tushadi → STT yuklanadi. Xato self.error ga yoziladi."""
        try:
            if self._restore and not self._restore.done():
                await self._restore
            await self.llm.unload()
            await asyncio.to_thread(self.stt.load)
        except Exception as e:  # noqa: BLE001
            self.error = f"Nutq modelini yuklab boʻlmadi: {e}"

    async def prepared(self) -> None:
        if self._prep:
            await self._prep

    async def stop(self) -> str:
        if self.state != "listening":
            return ""
        async with self._lock:
            audio = self.mic.stop()
            self.state = "transcribing"
            text = ""
            try:
                await self.prepared()
                if not self.error and len(audio) >= MIN_SECONDS * SR:
                    text = await asyncio.to_thread(self.stt.transcribe, audio)
            except Exception as e:  # noqa: BLE001
                self.error = f"Matnga aylantirishda xato: {e}"
            finally:
                await self._release()
            return text.strip()

    async def cancel(self) -> None:
        if self.state != "listening":
            return
        async with self._lock:
            self.mic.stop()
            self.state = "transcribing"
            await self.prepared()
            await self._release()

    async def _release(self) -> None:
        await asyncio.to_thread(self.stt.unload)
        self.state = "idle"
        self._restore = asyncio.create_task(self.llm.reload())

    async def wait_idle(self) -> None:
        if self._restore:
            await self._restore
