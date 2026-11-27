"""Mikrofon yozuvi: 16 kHz mono float32 (Whisper formati). Server jarayonida ishlaydi — ilova oynasidagi
brauzer mikrofon ruxsatiga bog'liq emas."""

from __future__ import annotations

import threading
import time

import numpy as np

SR = 16000
MAX_SECONDS = 180  # unutilgan mikrofon xotirani to'ldirmasin


class MicRecorder:
    def __init__(self, device=None):
        self.device = device
        self._stream = None
        self._chunks: list[np.ndarray] = []
        self._level = 0.0
        self._t0 = 0.0
        self._n = 0
        self._lock = threading.Lock()

    def _callback(self, indata, frames, _time, _status):
        block = indata[:, 0].copy()
        self._level = min(1.0, float(np.sqrt(np.mean(block ** 2))) * 12)
        with self._lock:
            if self._n < MAX_SECONDS * SR:
                self._chunks.append(block)
                self._n += len(block)

    def start(self) -> None:
        import sounddevice as sd

        with self._lock:
            self._chunks, self._n = [], 0
        self._level = 0.0
        try:
            self._stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=SR // 10,
                                          device=self.device, callback=self._callback)
            self._stream.start()
        except Exception as e:  # noqa: BLE001
            self._stream = None
            raise RuntimeError(f"Mikrofon ochilmadi (ulanganini va Windows ruxsatini tekshiring): {e}") from None
        self._t0 = time.monotonic()

    def stop(self) -> np.ndarray:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            finally:
                self._stream = None
        self._level = 0.0
        with self._lock:
            audio = np.concatenate(self._chunks) if self._chunks else np.zeros(0, dtype=np.float32)
            self._chunks, self._n = [], 0
        return audio

    def level(self) -> float:
        return self._level

    def elapsed(self) -> float:
        return time.monotonic() - self._t0 if self._stream is not None else 0.0
