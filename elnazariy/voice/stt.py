"""Nutq → matn: o'zbekcha Whisper (faster-whisper / CTranslate2). Videokartada int8_float16 (~1 GB VRAM),
CUDA bo'lmasa protsessorda int8."""

from __future__ import annotations

import gc
import importlib.util
import os
import sys
from pathlib import Path

from elnazariy.tools.uzbek import normalize_uz, to_latin

_dll_done = False


def add_cuda_dlls() -> None:
    """pip'dagi nvidia-cublas/cudnn kutubxonalarini Windows DLL qidiruviga qo'shadi (CUDA o'rnatilmagan bo'lsa ham)."""
    global _dll_done
    if _dll_done or sys.platform != "win32":
        return
    _dll_done = True
    for base in map(Path, sys.path):
        nv = base / "nvidia"
        if not nv.is_dir():
            continue
        for bin_dir in nv.glob("*/bin"):
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


def normalize_gain(audio, target: float = 0.9, max_gain: float = 20.0):
    """Sust mikrofon (noutbuk mikrofonlari ko'pincha 0.01-0.05 cho'qqi beradi) — cho'qqini target ga ko'taradi.
    Shovqin haddan tashqari kuchaytirilmasin: max_gain chegarasi."""
    import numpy as np

    if audio.size == 0:
        return audio
    peak = float(np.abs(audio).max())
    if peak <= 0 or peak >= target:
        return audio
    return (audio * min(max_gain, target / peak)).astype(np.float32)


class WhisperSTT:
    def __init__(self, model_dir: Path, device: str = "auto"):
        self.model_dir = Path(model_dir)
        self.device_pref = device
        self.model = None
        self.device = ""

    def available(self) -> str | None:
        if importlib.util.find_spec("faster_whisper") is None:
            return "Ovoz moduli oʻrnatilmagan (faster-whisper yoʻq). Oʻrnatish: scripts\\voice_setup.ps1"
        if not (self.model_dir / "model.bin").is_file():
            return f"Nutq modeli topilmadi: {self.model_dir}. Oʻrnatish: scripts\\voice_setup.ps1"
        return None

    def load(self) -> None:
        if self.model is not None:
            return
        add_cuda_dlls()
        from faster_whisper import WhisperModel

        tries = [("cuda", "int8_float16"), ("cpu", "int8")]
        if self.device_pref == "cpu":
            tries = tries[1:]
        last = None
        for device, compute in tries:
            try:
                self.model = WhisperModel(str(self.model_dir), device=device, compute_type=compute)
                self.device = device
                return
            except Exception as e:  # noqa: BLE001 — CUDA yo'q/yetmaydi → protsessor
                last = e
        raise RuntimeError(f"Nutq modelini yuklab boʻlmadi: {last}")

    def transcribe(self, audio) -> str:
        if self.model is None:
            self.load()
        segments, _info = self.model.transcribe(
            normalize_gain(audio), language="uz", task="transcribe", beam_size=5, vad_filter=True,
            condition_on_previous_text=False, without_timestamps=True,
        )
        text = " ".join(s.text.strip() for s in segments).strip()
        return normalize_uz(to_latin(text))

    def unload(self) -> None:
        self.model = None
        gc.collect()
