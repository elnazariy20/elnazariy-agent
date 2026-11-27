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
from elnazariy.server.scheduler import send_toast
from elnazariy.store import SessionStore


def build(port: int | None = None, on_shutdown=None):
    settings = load_settings()
    if port:
        settings.port = port
    settings.home.mkdir(parents=True, exist_ok=True)
    registry = build_registry(settings)
    store = SessionStore(settings.home / "elnazariy.db")
    mcp = McpManager(settings.home / "mcp.json", registry)
    warmup = make_warmup(settings, registry)
    voice, tts = build_voice(settings, warmup)
    app = create_app(settings, store, default_agent_factory(settings, registry), registry=registry, mcp=mcp,
                     warmup=warmup, on_shutdown=on_shutdown, voice=voice, tts=tts, toast=send_toast)
    return settings, app


def build_voice(settings, warmup):
    """Mikrofon (STT) va ovozli javob (TTS). Og'ir kutubxonalar faqat ishlatilganda yuklanadi."""
    from elnazariy.config import voice_dir
    from elnazariy.voice.llm_switch import OllamaSwitch
    from elnazariy.voice.manager import VoiceManager
    from elnazariy.voice.recorder import MicRecorder
    from elnazariy.voice.stt import WhisperSTT
    from elnazariy.voice.tts import SileroTTS

    base = voice_dir(settings)
    stt = WhisperSTT(base / settings.stt_model, settings.stt_device)
    voice = VoiceManager(OllamaSwitch(settings, warmup), stt, MicRecorder())
    tts = SileroTTS(base / settings.tts_model, settings.tts_speaker)
    return voice, tts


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
