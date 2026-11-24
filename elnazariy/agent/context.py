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


def trim_history(history: list[dict], budget: int) -> list[dict]:
    if estimate_tokens(history) <= budget:
        return list(history)
    out = [dict(m) for m in history]
    current = _last_user_index(out)  # joriy navbat (oxirgi savol va undan keyingilar) himoyalangan

    # 1) eski asbob natijalarini eng eskisidan boshlab almashtirish
    total = estimate_tokens(out)
    for i in range(current):
        if total <= budget:
            return out
        m = out[i]
        if m.get("role") == "tool" and m.get("content") != PLACEHOLDER:
            before = _msg_tokens(m)
            m["content"] = PLACEHOLDER
            total -= before - _msg_tokens(m)
    if total <= budget:
        return out

    # 2) eski xabarlarni o'chirish; qolgan tarix doim user xabari bilan boshlanadi
    start = 0
    while total > budget and start < current:
        total -= _msg_tokens(out[start])
        start += 1
    while start < current and out[start].get("role") != "user":
        total -= _msg_tokens(out[start])
        start += 1
    return out[start:]


OUTPUT_RESERVE = 2048  # javob va o'zgaruvchan kontekst (sana, papka, xotira) uchun joy
MIN_HISTORY = 1000


def make_trimmer(num_ctx: int, fixed_tokens: int = 1500):
    """fixed_tokens: statik prompt + asboblar sxemasi (har so'rovda bor). Qolgan joy — tarix uchun.
    Avval 0.75*num_ctx - 1500 edi: 35 asbob (~6300 token) hisobga olinmagani uchun uzun suhbat oynadan
    oshib, Ollama prompt boshini (qoidalarni) kesib tashlardi."""
    budget = max(MIN_HISTORY, num_ctx - fixed_tokens - OUTPUT_RESERVE)
    return lambda history: trim_history(history, budget)
