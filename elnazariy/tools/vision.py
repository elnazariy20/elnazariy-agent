"""Rasm ko'rish: model papkadagi istalgan rasmni (skrinshot, chizma, jadval rasmi, PDF sahifasi) ochib tahlil qiladi.
qwen3.5:4b o'zi rasm ko'ra oladi (vision) — alohida model kerak emas."""

from __future__ import annotations

from elnazariy.tools.paths import resolve_path
from elnazariy.tools.registry import ToolResult, tool

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
VISION_SYSTEM = ("Sen rasmni diqqat bilan tahlil qilasan. Oʻzbek tilida (lotin) aniq javob ber. "
                 "Rasmdagi matn, raqam va jadvallarni aynan koʻchir. Koʻrinmaydigan narsani uydirma.")


@tool(
    "view_image",
    "Rasmni koʻrib tahlil qiladi: skrinshot, chizma, jadval rasmi, xato oynasi, hujjat rasmi (matnini ham oʻqiydi). "
    "PDF sahifasini koʻrish uchun avval pdf_page_image bilan rasmga aylantir.",
    risk="read",
    params={"path": "rasm fayli (png/jpg/webp…)", "question": "rasm haqida nima bilish kerak"},
)
async def view_image(ctx, path: str, question: str = "Rasmda nima bor? Batafsil tasvirla.") -> ToolResult:
    p = resolve_path(path, ctx.workspace, write=False)
    if not p.is_file():
        return ToolResult(False, f"Rasm topilmadi: {path}")
    if p.suffix.lower() not in IMAGE_EXT:
        return ToolResult(False, f"{p.name} rasm emas (qoʻllanadi: {', '.join(sorted(IMAGE_EXT))})")
    if ctx.agent is None:
        return ToolResult(False, "view_image faqat agent ichida ishlaydi")
    messages = [{"role": "system", "content": VISION_SYSTEM},
                {"role": "user", "content": question, "images": [str(p)]}]
    text = ""
    async for chunk in ctx.agent.llm.chat(messages, []):
        text += chunk.text
    return ToolResult(True, text.strip() or "Model rasm haqida javob bermadi.")
