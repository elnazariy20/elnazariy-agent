"""Agent sikli: model → asbob chaqiruvlari → natijalar → model ... → yakuniy javob.

Sikl alohida asyncio vazifasida ishlaydi va hodisalarni navbatga qo'yadi: shuning uchun asbob ishlab
turganda ham ruxsat so'rovi / todo yangilanishi darhol mijozga yetadi.
"""

from __future__ import annotations

import asyncio
import traceback
from typing import AsyncIterator, Awaitable, Callable

from elnazariy.agent.events import Done, Error, Event, TextDelta, Thinking, ToolEnd, ToolStart
from elnazariy.config import Settings
from elnazariy.llm.ollama import OllamaUnavailable
from elnazariy.tools.registry import Registry, ToolContext
from elnazariy.tools.uzbek import looks_uzbek, normalize_uz

Emit = Callable[[Event], Awaitable[None]]
RETRY_UZ = ("Javobing oʻzbek tilida emas. Xuddi shu javobni faqat oʻzbek tilida (lotin yozuvida) qayta yoz. "
            "Bilmagan narsangni uydirma.")


class Agent:
    def __init__(
        self,
        settings: Settings,
        llm,
        registry: Registry,
        ctx_factory: Callable[[Emit], ToolContext],
        system_prompt: Callable[[], str] | None = None,
        trim: Callable[[list[dict]], list[dict]] | None = None,
    ):
        self.settings = settings
        self.llm = llm
        self.registry = registry
        self.ctx_factory = ctx_factory
        self.system_prompt = system_prompt or (lambda: "")
        self.trim = trim or (lambda h: h)
        self.history: list[dict] = []

    def reset(self) -> None:
        self.history = []

    def load_history(self, messages: list[dict]) -> None:
        self.history = list(messages)

    async def run(self, user_text: str) -> AsyncIterator[Event]:
        queue: asyncio.Queue[Event] = asyncio.Queue()

        async def emit(event: Event) -> None:
            await queue.put(event)

        ctx = self.ctx_factory(emit)
        ctx.agent = self
        task = asyncio.create_task(self._guarded_loop(user_text, ctx, emit))
        try:
            while True:
                event = await queue.get()
                yield event
                if isinstance(event, (Done, Error)):
                    break
            await task
        finally:
            if not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):  # noqa: BLE001
                    pass

    async def _guarded_loop(self, user_text: str, ctx: ToolContext, emit: Emit) -> None:
        try:
            await self._loop(user_text, ctx, emit)
        except asyncio.CancelledError:
            raise
        except OllamaUnavailable as e:
            await emit(Error(str(e)))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            await emit(Error(f"Ichki xato ({type(e).__name__}): {e}"))

    async def _loop(self, user_text: str, ctx: ToolContext, emit: Emit) -> None:
        self.history.append({"role": "user", "content": user_text})
        max_steps = self.settings.max_steps
        retry_at: int | None = None  # til tuzatish so'rovi qo'shilgan joy (bir martalik)
        for _ in range(max_steps):
            messages = [{"role": "system", "content": self.system_prompt()}, *self.trim(self.history)]
            text, calls = "", []
            async for chunk in self.llm.chat(messages, self.registry.schemas()):
                if chunk.thinking:
                    await emit(Thinking(chunk.thinking))
                if chunk.text:
                    text += chunk.text
                    await emit(TextDelta(chunk.text))
                calls.extend(chunk.tool_calls)

            if not calls:
                final = normalize_uz(text.strip())
                if retry_at is None and not looks_uzbek(final):
                    # eval: kichik model ba'zan turkcha/inglizcha uydiradi — bir marta o'zbekcha qayta yozdiramiz
                    retry_at = len(self.history)
                    self.history += [{"role": "assistant", "content": final}, {"role": "user", "content": RETRY_UZ}]
                    continue
                if retry_at is not None:
                    del self.history[retry_at:retry_at + 2]  # rad etilgan javob va tuzatish so'rovi tarixda qolmaydi
                self.history.append({"role": "assistant", "content": final})
                await emit(Done(final))
                return

            self.history.append({
                "role": "assistant",
                "content": text,
                "tool_calls": [{"function": {"name": c.name, "arguments": c.arguments}} for c in calls],
            })

            for call in calls:
                await emit(ToolStart(call.id, call.name, call.arguments))
                result = await self.registry.call(call.name, call.arguments, ctx)
                await emit(ToolEnd(call.id, call.name, result.ok, result.output, result.files))
                self.history.append({"role": "tool", "tool_name": call.name, "content": result.output})

        await emit(Error(
            f"{max_steps} qadam chegarasiga yetildi, vazifa tugallanmadi. "
            "Vazifani kichikroq qismlarga boʻlib qayta soʻrang."
        ))
