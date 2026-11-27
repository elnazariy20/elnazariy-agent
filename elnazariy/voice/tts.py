"""Matn → ovoz: Silero v5 CIS base (MIT litsenziya), o'zbekcha ovoz uzb_saida. Protsessorda ishlaydi —
videokartadagi LLM bilan to'qnashmaydi."""

from __future__ import annotations

import importlib.util
import io
import re
import threading
import wave
from pathlib import Path

import numpy as np

from elnazariy.tools.uzbek import to_cyrillic
from elnazariy.voice.text import prepare_for_speech

SAMPLE_RATE = 48000
MAX_CHARS = 800  # Silero bir chaqiruvda uzun matnni qabul qilmaydi — gaplarga bo'linadi


def split_sentences(text: str, limit: int = 300) -> list[str]:
    parts, cur = [], ""
    for s in re.split(r"(?<=[.!?…])\s+", text):
        if not s:
            continue
        while len(s) > limit:  # juda uzun gap — vergul/bo'shliqdan bo'linadi
            cut = max(s.rfind(",", 0, limit), s.rfind(" ", 0, limit))
            cut = cut if cut > 0 else limit
            parts.append(s[:cut].strip(" ,"))
            s = s[cut:].strip(" ,")
        if cur and len(cur) + len(s) + 1 > limit:
            parts.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}".strip()
    if cur:
        parts.append(cur)
    return [p for p in parts if re.search(r"\w", p)]


def to_wav(samples: np.ndarray, rate: int = SAMPLE_RATE) -> bytes:
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


class SileroTTS:
    def __init__(self, model_file: Path, speaker: str = "uzb_saida", threads: int = 4):
        self.model_file = Path(model_file)
        self.speaker = speaker
        self.threads = threads
        self.model = None
        self._lock = threading.Lock()

    def available(self) -> str | None:
        if importlib.util.find_spec("torch") is None:
            return "Ovozli javob moduli oʻrnatilmagan (torch yoʻq). Oʻrnatish: scripts\\voice_setup.ps1"
        if not self.model_file.is_file():
            return f"Ovoz modeli topilmadi: {self.model_file}. Oʻrnatish: scripts\\voice_setup.ps1"
        return None

    def _load(self):
        import torch

        torch.set_num_threads(self.threads)
        model = torch.package.PackageImporter(str(self.model_file)).load_pickle("tts_models", "model")
        model.to(torch.device("cpu"))
        self.model = model

    def synthesize(self, markdown: str, max_chars: int = 4000) -> bytes | None:
        """Javob matnidan WAV yasaydi. O'qiladigan narsa qolmasa None."""
        text = prepare_for_speech(markdown)[:max_chars]
        # Silero modeli faqat kirill harflarini taniydi (lotin matnda "chiqamiz" → "xilman" bo'lib ketadi)
        pieces = [to_cyrillic(p) for p in split_sentences(text)]
        if not pieces:
            return None
        silence = np.zeros(int(SAMPLE_RATE * 0.18), dtype=np.float32)
        out = []
        with self._lock:  # Silero bir vaqtda bitta so'rov
            if self.model is None:
                self._load()
            import torch

            with torch.inference_mode():
                for p in pieces:
                    audio = self.model.apply_tts(text=p, speaker=self.speaker, sample_rate=SAMPLE_RATE)
                    out += [audio.numpy().astype(np.float32), silence]
        return to_wav(np.concatenate(out))
