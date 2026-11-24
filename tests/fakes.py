"""Test uchun soxta LLM: oldindan yozilgan javoblarni ketma-ket qaytaradi."""

from elnazariy.llm.ollama import ChatChunk, OllamaUnavailable, ToolCall


def say(text):
    return [ChatChunk(text=text), ChatChunk(done=True)]


def call_tool(name, args, cid="c1", text=""):
    return [ChatChunk(text=text, tool_calls=[ToolCall(cid, name, args)]), ChatChunk(done=True)]


class FakeLLM:
    def __init__(self, script, repeat_last=False):
        self.script = list(script)
        self.repeat_last = repeat_last
        self.requests = []  # (messages, tools)

    async def chat(self, messages, tools):
        self.requests.append(([dict(m) for m in messages], tools))
        if not self.script:
            raise AssertionError("FakeLLM: javoblar tugadi")
        item = self.script[0] if (self.repeat_last and len(self.script) == 1) else self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        for chunk in item:
            yield chunk


class DownLLM:
    async def chat(self, messages, tools):
        raise OllamaUnavailable("Ollama ishlamayapti (test)")
        yield  # pragma: no cover
