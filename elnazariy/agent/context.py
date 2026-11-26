"""Kontekst cheklovi: tarixni model oynasiga sig'diradi (avval eski asbob natijalari, keyin eski xabarlar)."""

from __future__ import annotations

import json

CHARS_PER_TOKEN = 3.0  # o'zbek matni inglizchadan ko'proq token oladi — ehtiyotkor baho
PLACEHOLDER = "[eski natija olib tashlandi]"


def _msg_tokens(m: dict) -> int:
    n = len(m.get("content") or "")
    if m.get("tool_calls"):
        n += len(json.dumps(m["tool_calls"], ensure_ascii=False))
    return int(n / CHARS_PER_TOKEN) + 4


def estimate_tokens(messages: list[dict]) -> int:
    return sum(_msg_tokens(m) for m in messages)


def _last_user_index(history: list[dict]) -> int:
    for i in range(len(history) - 1, -1, -1):
        if history[i].get("role") == "user":
            return i
    return 0


TRUNC_NOTE = "\n[…natija kesildi]"
MIN_KEEP_CHARS = 1500


def _placeholder_tools(out: list[dict], indices: list[int], total: int, budget: int) -> int:
    """Berilgan indekslardagi asbob natijalarini (eskisidan boshlab) almashtiradi; yangi jami tokenni qaytaradi."""
    for i in indices:
        if total <= budget:
            break
        m = out[i]
        if m.get("role") == "tool" and m.get("content") != PLACEHOLDER:
            before = _msg_tokens(m)
            m["content"] = PLACEHOLDER
            total -= before - _msg_tokens(m)
    return total


def _tool_indices(out: list[dict], lo: int, hi: int) -> list[int]:
    return [i for i in range(lo, hi) if out[i].get("role") == "tool"]


def trim_history(history: list[dict], budget: int) -> list[dict]:
    if estimate_tokens(history) <= budget:
        return list(history)
    out = [dict(m) for m in history]
    current = _last_user_index(out)  # joriy navbat (oxirgi savol va undan keyingilar) himoyalangan
    cur_tools = _tool_indices(out, current + 1, len(out))

    # 1) eski navbatlardagi asbob natijalarini eng eskisidan boshlab almashtirish
    total = _placeholder_tools(out, list(range(current)), estimate_tokens(out), budget)
    # 2) joriy navbatdagi eski natijalar (eng yangi 2 tasi saqlanadi)
    if total > budget:
        total = _placeholder_tools(out, cur_tools[:-2], total, budget)
    if total <= budget:
        return out

    # 3) eski xabarlarni o'chirish; qolgan tarix doim user xabari bilan boshlanadi
    start = 0
    while total > budget and start < current:
        total -= _msg_tokens(out[start])
        start += 1
    while start < current and out[start].get("role") != "user":
        total -= _msg_tokens(out[start])
        start += 1
    out = out[start:]
    if total <= budget:
        return out

    # 4) hali sig'masa: joriy navbatda faqat eng yangi natija butun qoladi, u ham kerak bo'lsa kesiladi
    cur_tools = _tool_indices(out, _last_user_index(out) + 1, len(out))
    total = _placeholder_tools(out, cur_tools[:-1], total, budget)
    if total > budget and cur_tools:
        m = out[cur_tools[-1]]
        content = m.get("content") or ""
        keep = max(MIN_KEEP_CHARS, len(content) - int((total - budget) * CHARS_PER_TOKEN) - len(TRUNC_NOTE))
        if keep < len(content):
            m["content"] = content[:keep] + TRUNC_NOTE
    return out


OUTPUT_RESERVE = 2048  # javob uchun joy
MIN_HISTORY = 1000


def make_trimmer(num_ctx: int, fixed_tokens: int = 1500):
    """fixed_tokens: statik prompt + asboblar sxemasi (har so'rovda bor). extra: har qadamda yuboriladigan
    o'zgaruvchan kontekst (sana, xotira, loyiha yo'riqnomasi) tokenlari. Qolgan joy — tarix uchun.
    Avval 0.75*num_ctx - 1500 edi: 35 asbob (~6300 token) hisobga olinmagani uchun uzun suhbat oynadan
    oshib, Ollama prompt boshini (qoidalarni) kesib tashlardi."""

    def trim(history: list[dict], extra: int = 0) -> list[dict]:
        budget = max(MIN_HISTORY, num_ctx - fixed_tokens - OUTPUT_RESERVE - extra)
        return trim_history(history, budget)

    return trim
