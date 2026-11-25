"""python -m elnazariy.server [--port N] — lokal serverni ishga tushiradi."""

from __future__ import annotations

import argparse
import asyncio
import sys

import uvicorn

from elnazariy.config import load_settings
from elnazariy.llm.ollama import OllamaUnavailable, ensure_ollama
from elnazariy.mcp_client import McpManager
from elnazariy.runtime import build_registry, default_agent_factory, make_warmup
from elnazariy.server.app import create_app
from elnazariy.store import SessionStore


def build(port: int | None = None, on_shutdown=None):
    settings = load_settings()
    if port:
        settings.port = port
    settings.home.mkdir(parents=True, exist_ok=True)
    registry = build_registry(settings)
    store = SessionStore(settings.home / "elnazariy.db")
    mcp = McpManager(settings.home / "mcp.json", registry)
    app = create_app(settings, store, default_agent_factory(settings, registry), registry=registry, mcp=mcp,
                     warmup=make_warmup(settings, registry), on_shutdown=on_shutdown)
    return settings, app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="elnazariy-server")
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args(argv)
    holder: dict = {}

    def stop():
        if "server" in holder:
            holder["server"].should_exit = True

    settings, app = build(args.port, on_shutdown=stop)
    try:
        asyncio.run(ensure_ollama(settings))
    except OllamaUnavailable as e:
        print(f"[elnazariy] Ogohlantirish: {e}", file=sys.stderr)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=settings.port, log_level="warning"))
    holder["server"] = server
    server.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
