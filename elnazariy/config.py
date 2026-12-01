"""Sozlamalar: standart qiymat < ~/.elnazariy/config.toml < muhit o'zgaruvchilari."""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from pathlib import Path


@dataclass
class Settings:
    model: str = "qwen3.5:4b"
    embed_model: str = "nomic-embed-text"
    ollama_url: str = "http://127.0.0.1:11434"
    port: int = 8765
    # O'lchangan (RTX 2050): qwen3.5 gibrid attention — 16k ham 100% GPU, 31.5 tok/s, VRAM 3.93/4 GB.
    # Asboblar sxemasi + statik prompt ~6300 token oladi, shuning uchun 8k tarixga deyarli joy qoldirmasdi.
    num_ctx: int = 16384
    # O'lchangan (RTX 2050 4 GB): num_gpu=99 → 100% GPU, ~31 tok/s; standart 50/50 → ~10 tok/s.
    num_gpu: int = 99
    vram_mb: int = 4096
    # Model va uning prompt keshi xotirada qancha turadi (qayta yuklash ~3 s + kesh ~4 s)
    keep_alive: str = "2h"
    # Agent uchun aniqroq: temp 1.0 o'zbekchani buzadi va tool chaqirishni kamaytiradi.
    temperature: float = 0.6
    top_p: float = 0.8
    top_k: int = 20
    # Fikrlash rejimi: aniqroq, lekin sekinroq. /oyla buyrug'i bilan yoqiladi.
    think: bool = False
    max_steps: int = 40
    shell_timeout: int = 120
    python_timeout: int = 300
    home: Path = field(default_factory=lambda: Path.home() / ".elnazariy")
    auto_approve: bool = False
    # Ovoz: modellar papkasi (bo'sh → <home>/models). Mikrofon bosilganda LLM videokartadan tushadi.
    voice_models: str = ""
    stt_model: str = "stt-uz"            # faster-whisper (CTranslate2) papkasi
    stt_device: str = "auto"             # auto | cpu
    tts_model: str = "silero/v5_cis_base.pt"
    tts_speaker: str = "uzb_saida"
    # Oflayn Vikipediya (Kiwix ZIM) papkasi; boʻsh = oʻrnatilmagan
    wiki_dir: str = ""
    # Terminal mijoz: Kali uslubidagi banner va ishga tushish tovushi
    banner: bool = True
    startup_sound: bool = True


def voice_dir(settings: Settings) -> Path:
    return Path(settings.voice_models) if settings.voice_models else settings.home / "models"


# Muhit o'zgaruvchisi -> maydon nomi
_ENV = {
    "ELNAZARIY_MODEL": "model",
    "ELNAZARIY_EMBED_MODEL": "embed_model",
    "ELNAZARIY_OLLAMA_URL": "ollama_url",
    "ELNAZARIY_PORT": "port",
    "ELNAZARIY_NUM_CTX": "num_ctx",
    "ELNAZARIY_STARTUP_SOUND": "startup_sound",
    "ELNAZARIY_BANNER": "banner",
}


def _coerce(name: str, value):
    try:
        return _coerce_raw(name, value)
    except (TypeError, ValueError):
        raise ValueError(f"Notoʻgʻri sozlama: {name} = {value!r}") from None


def _coerce_raw(name: str, value):
    kind = {f.name: f.type for f in fields(Settings)}[name]
    if kind in ("int", int):
        return int(value)
    if kind in ("bool", bool):
        return value if isinstance(value, bool) else str(value).lower() in ("1", "true", "ha", "yes")
    if kind in ("float", float):
        return float(value)
    if kind in ("Path", Path):
        return Path(value)
    return str(value)


def load_settings(env: Mapping[str, str] | None = None, home: Path | None = None) -> Settings:
    env = os.environ if env is None else env
    if home is None and env.get("ELNAZARIY_HOME"):
        home = Path(env["ELNAZARIY_HOME"])
    home = Path(home) if home is not None else Path.home() / ".elnazariy"
    values: dict = {}

    cfg = home / "config.toml"
    if cfg.is_file():
        try:
            data = tomllib.loads(cfg.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as e:
            raise ValueError(f"{cfg} (config.toml) faylida xato: {e}") from None
        known = {f.name for f in fields(Settings)} - {"home"}
        values.update({k: _coerce(k, v) for k, v in data.items() if k in known})

    for var, name in _ENV.items():
        if env.get(var):
            values[name] = _coerce(name, env[var])

    return Settings(home=home, **values)
