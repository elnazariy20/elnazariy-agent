"""Ishga tushish tovushini sintez qiladi: elnazariy/assets/startup.wav (original, stdlib bilan).

Ishlatish: python scripts/make_startup_sound.py
"""
from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

SR = 44100
DUR = 1.25
OUT = Path(__file__).resolve().parent.parent / "elnazariy" / "assets" / "startup.wav"
# A minor 9 arpedjio: A3 C4 E4 B4 + yuqori E5 (soniya bilan kechikib kiradi)
NOTES = [(220.00, 0.00), (261.63, 0.09), (329.63, 0.18), (493.88, 0.27), (659.26, 0.36)]


def tone(freq: float, t: float, length: float) -> float:
    if t < 0 or t > length:
        return 0.0
    att, rel = 0.012, length * 0.7
    env = min(t / att, 1.0) * math.exp(-t * 3.2) * (1.0 if t < length - 0.05 else (length - t) / 0.05)
    del rel
    s = math.sin(2 * math.pi * freq * t)
    s += 0.35 * math.sin(2 * math.pi * freq * 2 * t)
    s += 0.15 * math.sin(2 * math.pi * freq * 3 * t)
    s += 0.25 * math.sin(2 * math.pi * freq * 1.004 * t)  # yengil xorus
    return s * env


def render() -> list[float]:
    n = int(SR * DUR)
    dry = [0.0] * n
    for freq, start in NOTES:
        for i in range(int(start * SR), n):
            dry[i] += tone(freq, i / SR - start, 1.0) * 0.5
    # yumshoq exo: 3 ta kechikish
    wet = dry[:]
    for delay, gain in ((0.11, 0.30), (0.23, 0.18), (0.37, 0.10)):
        d = int(delay * SR)
        for i in range(d, n):
            wet[i] += dry[i - d] * gain
    fade = int(0.15 * SR)
    for i in range(fade):
        wet[n - 1 - i] *= i / fade
    peak = max(abs(x) for x in wet) or 1.0
    return [x / peak * 0.55 for x in wet]


def main() -> None:
    samples = render()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(OUT), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(b"".join(struct.pack("<h", int(x * 32767)) for x in samples))
    print(f"{OUT} ({len(samples) / SR:.2f} s)")


if __name__ == "__main__":
    main()
