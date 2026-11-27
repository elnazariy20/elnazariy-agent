"""O'zbekcha STT modellarini FLEURS uz_uz yozuvlarida solishtirish: WER, CER, tezlik (RTF).
Elnazariy'ning o'zi ishlatadigan WhisperSTT orqali o'lchanadi.

Ishlatish: python scripts/voice_eval.py <fleurs_papka> <N> <model_papka> [<model_papka> ...]
"""

import csv
import re
import sys
import time
from pathlib import Path

import numpy as np

from elnazariy.voice.stt import WhisperSTT


def norm(s: str) -> list[str]:
    s = s.lower()
    s = re.sub(r"[ʻʼ‘’`']", "'", s)
    s = re.sub(r"[^\w' ]+", " ", s)
    return s.split()


def edit(a, b) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def read_wav(p: Path) -> np.ndarray:
    """RIFF WAV: 16 kHz mono, PCM16 yoki float32 (FLEURS float32)."""
    b = p.read_bytes()
    pos, fmt, data = 12, None, None
    while pos + 8 <= len(b):
        cid, size = b[pos:pos + 4], int.from_bytes(b[pos + 4:pos + 8], "little")
        body = b[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            fmt = (int.from_bytes(body[0:2], "little"), int.from_bytes(body[2:4], "little"),
                   int.from_bytes(body[4:8], "little"), int.from_bytes(body[14:16], "little"))
        elif cid == b"data":
            data = body
        pos += 8 + size + (size & 1)
    tag, ch, rate, _bits = fmt
    assert rate == 16000 and ch == 1, (p, fmt)
    if tag == 3:
        return np.frombuffer(data, "<f4").astype(np.float32)
    return np.frombuffer(data, "<i2").astype(np.float32) / 32768


def samples(root: Path, n: int):
    seen, out = set(), []
    with open(root / "dev.tsv", encoding="utf-8") as f:
        for row in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            if row[0] in seen or not (root / "dev" / row[1]).is_file():
                continue  # har gapdan bitta yozuv
            seen.add(row[0])
            out.append((root / "dev" / row[1], row[2]))
            if len(out) >= n:
                break
    return out


def main(root, n, *models):
    data = samples(Path(root), int(n))
    audio = [(read_wav(p), ref) for p, ref in data]
    total_sec = sum(len(a) for a, _ in audio) / 16000
    print(f"{len(audio)} ta yozuv, {total_sec / 60:.1f} daqiqa")
    for m in models:
        stt = WhisperSTT(Path(m))
        t = time.perf_counter()
        stt.load()
        load_s = time.perf_counter() - t
        we = wn = ce = cn = 0
        t = time.perf_counter()
        examples = []
        for a, ref in audio:
            hyp = stt.transcribe(a)
            r, h = norm(ref), norm(hyp)
            we += edit(r, h); wn += len(r)
            rc, hc = list(" ".join(r)), list(" ".join(h))
            ce += edit(rc, hc); cn += len(rc)
            if len(examples) < 2:
                examples.append((ref, hyp))
        dt = time.perf_counter() - t
        print(f"\n== {Path(m).name} [{stt.device}] yuklash {load_s:.1f} s")
        print(f"   WER {100 * we / wn:.1f}%  CER {100 * ce / cn:.1f}%  RTF {dt / total_sec:.3f} ({dt:.0f} s)")
        for ref, hyp in examples:
            print(f"   asl : {ref}\n   model: {hyp}")
        stt.unload()


if __name__ == "__main__":
    main(*sys.argv[1:])
