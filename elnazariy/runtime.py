"""Ishga tushirish yig'uvchisi: barcha asboblar reestri va sessiya uchun Agent yaratuvchi."""

from __future__ import annotations

from elnazariy.agent.context import make_trimmer
from elnazariy.agent.loop import Agent
from elnazariy.agent.prompt import build_system_prompt
from elnazariy.config import Settings
from elnazariy.llm.ollama import OllamaClient
from elnazariy.skills import all_skills
from elnazariy.tools import (
    code_check,
    data,
    files,
    mathtool,
    memory,
    office,
    planning,
    pyexec,
    rag,
    shell,
    skills_tool,
    uzbek,
)
from elnazariy.tools.registry import Registry, ToolContext, collect_tools, load_plugins

BUILTIN_MODULES = (files, shell, mathtool, code_check, pyexec, data, office, uzbek, planning, memory, skills_tool, rag)


def build_registry(settings: Settings, plugins: bool = True) -> Registry:
    registry = Registry()
    for module in BUILTIN_MODULES:
        for fn in collect_tools(module):
            registry.add(fn)
    if plugins:
        load_plugins(settings.home / "tools", registry)
    return registry


def default_agent_factory(settings: Settings, registry: Registry):
    """Server uchun: (session, sessiya sozlamalari, approve) -> Agent."""

    def factory(session, sess_settings: Settings, approve) -> Agent:
        def ctx_factory(emit):
            async def approve_in_order(tool, summary):
                return await approve(tool, summary, emit)

            return ToolContext(sess_settings, session.workspace, session.id, approve_in_order, emit)

        return Agent(
            sess_settings,
            OllamaClient(sess_settings),
            registry,
            ctx_factory,
            system_prompt=lambda: build_system_prompt(
                sess_settings, session.workspace, registry.names(), all_skills(settings)
            ),
            trim=make_trimmer(sess_settings.num_ctx),
        )

    return factory
