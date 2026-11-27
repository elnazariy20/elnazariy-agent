"""Ishga tushirish yig'uvchisi: barcha asboblar reestri va sessiya uchun Agent yaratuvchi."""

from __future__ import annotations

import json

from elnazariy.agent import lessons
from elnazariy.agent.context import CHARS_PER_TOKEN, make_trimmer
from elnazariy.agent.loop import Agent
from elnazariy.agent.prompt import build_context, build_static_prompt
from elnazariy.config import Settings
from elnazariy.llm.ollama import OllamaClient
from elnazariy.skills import all_skills
from elnazariy.tools import (
    archive,
    code_check,
    data,
    docs_extra,
    files,
    gittools,
    mathtool,
    memory,
    office,
    pdf,
    planning,
    pyexec,
    rag,
    reminders,
    screen,
    shell,
    skills_tool,
    sysinfo,
    trash,
    undo,
    uzbek,
    vision,
    wiki,
)
from elnazariy.tools.registry import Registry, ToolContext, collect_tools, load_plugins

BUILTIN_MODULES = (files, shell, mathtool, code_check, pyexec, data, office, uzbek, planning, memory, skills_tool, rag,
                   vision, pdf, gittools, trash, undo, sysinfo, wiki, screen, docs_extra, archive, reminders)


def build_registry(settings: Settings, plugins: bool = True) -> Registry:
    registry = Registry()
    for module in BUILTIN_MODULES:
        for fn in collect_tools(module):
            registry.add(fn)
    if plugins:
        load_plugins(settings.home / "tools", registry)
    return registry


def fixed_prompt_tokens(registry: Registry, settings: Settings | None = None) -> int:
    """Har so'rovda bo'ladigan qism: statik prompt + asboblar sxemasi (taxminiy tokenlar)."""
    skills = all_skills(settings) if settings else []
    text = build_static_prompt(skills) + json.dumps(registry.schemas(), ensure_ascii=False)
    return int(len(text) / CHARS_PER_TOKEN) + 50


def default_agent_factory(settings: Settings, registry: Registry):
    """Server uchun: (session, sessiya sozlamalari, approve) -> Agent."""

    def factory(session, sess_settings: Settings, approve) -> Agent:
        fixed = fixed_prompt_tokens(registry, settings)

        def ctx_factory(emit):
            async def approve_in_order(tool, summary):
                return await approve(tool, summary, emit)

            return ToolContext(sess_settings, session.workspace, session.id, approve_in_order, emit)

        return Agent(
            sess_settings,
            OllamaClient(sess_settings),
            registry,
            ctx_factory,
            system_prompt=lambda: build_static_prompt(all_skills(settings)),
            context=lambda: build_context(sess_settings, session.workspace),
            # MCP asboblari keyin qo'shilishi mumkin — har agent yaratilganda qayta hisoblanadi
            trim=make_trimmer(sess_settings.num_ctx, fixed),
            fixed_tokens=fixed,
            lessons=lambda q: lessons.relevant(sess_settings.home, q),
            on_lessons=lambda q, kinds: lessons.record_turn(sess_settings.home, q, kinds),
        )

    return factory


def make_warmup(settings: Settings, registry: Registry):
    """Server ishga tushganda: model + [statik prompt + asboblar] keshini oldindan tayyorlaydi."""

    async def warmup() -> bool:
        messages = [{"role": "system", "content": build_static_prompt(all_skills(settings))}]
        return await OllamaClient(settings).warmup(messages, registry.schemas())

    return warmup
