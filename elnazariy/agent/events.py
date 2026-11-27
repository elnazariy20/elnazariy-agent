"""Agent hodisalari: server orqali terminal va ilovaga JSON bo'lib boradi."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import ClassVar


@dataclass
class Event:
    type: ClassVar[str] = "event"

    def to_json(self) -> dict:
        return {"type": self.type, **asdict(self)}


@dataclass
class TextDelta(Event):
    type: ClassVar[str] = "text"
    text: str


@dataclass
class Thinking(Event):
    type: ClassVar[str] = "thinking"
    text: str


@dataclass
class ToolStart(Event):
    type: ClassVar[str] = "tool_start"
    id: str
    name: str
    args: dict


@dataclass
class ToolEnd(Event):
    type: ClassVar[str] = "tool_end"
    id: str
    name: str
    ok: bool
    output: str
    files: list[str] = field(default_factory=list)


@dataclass
class ApprovalRequest(Event):
    type: ClassVar[str] = "approval"
    id: str
    tool: str
    summary: str
    danger: bool = False
    no_always: bool = False  # «shu suhbatda doim» taklif qilinmaydi (qaytarib boʻlmaydigan/halokatli asboblar)


@dataclass
class TodoUpdate(Event):
    type: ClassVar[str] = "todo"
    items: list[dict]


@dataclass
class Usage(Event):
    type: ClassVar[str] = "usage"
    tokens: int
    limit: int


@dataclass
class Done(Event):
    type: ClassVar[str] = "done"
    text: str


@dataclass
class Error(Event):
    type: ClassVar[str] = "error"
    message: str


@dataclass
class Step(Event):
    """Harness bosqichi (tekshiruv, qayta ishga tushirish) — foydalanuvchiga «jarayon» sifatida koʻrsatiladi."""
    type: ClassVar[str] = "step"
    text: str
