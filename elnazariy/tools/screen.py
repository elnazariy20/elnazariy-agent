"""Ekran tasviri (screen_capture) va rasmdan matn oʻqish (ocr_image, Tesseract + Otsu)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageGrab

from elnazariy.tools.paths import protect_cache, resolve_path
from elnazariy.tools.registry import ToolResult, tool

MAX_SIDE = 2560
CREATE_NO_WINDOW = 0x08000000
OCR_TIMEOUT = 120
TESSERACT_EXE = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
INSTALL_HINT = (
    "Tesseract oʻrnatilmagan. Oʻrnatish: PowerShell'da `winget install -e --id UB-Mannheim.TesseractOCR --silent` "
    "(administrator ruxsati kerak boʻlishi mumkin), soʻng oʻzbek tili uchun uzb.traineddata va uzb_cyrl.traineddata "
    "fayllarini https://github.com/tesseract-ocr/tessdata_fast dan C:\\Program Files\\Tesseract-OCR\\tessdata ga qoʻying."
)


def otsu_threshold(gray: np.ndarray) -> int:
    """Otsu: sinflararo dispersiya maksimumi boʻyicha chegara (0..255)."""
    hist = np.bincount(np.asarray(gray, dtype=np.uint8).ravel(), minlength=256).astype(np.float64)
    total = hist.sum()
    if total == 0:
        return 0
    levels = np.arange(256, dtype=np.float64)
    w0 = np.cumsum(hist)
    w1 = total - w0
    m0 = np.cumsum(hist * levels)
    mt = m0[-1]
    valid = (w0 > 0) & (w1 > 0)
    mean0 = np.where(valid, m0 / np.where(w0 > 0, w0, 1), 0.0)
    mean1 = np.where(valid, (mt - m0) / np.where(w1 > 0, w1, 1), 0.0)
    between = np.where(valid, w0 * w1 * (mean0 - mean1) ** 2, -1.0)
    best = np.flatnonzero(between == between.max())  # plato boʻlsa — oʻrtasi
    return int((best[0] + best[-1]) // 2)


def find_tesseract() -> str | None:
    return shutil.which("tesseract") or (TESSERACT_EXE if os.path.isfile(TESSERACT_EXE) else None)


@tool("screen_capture", "Ekran skrinshoti (keyin view_image).",
      risk="read")
def screen_capture(ctx) -> ToolResult:
    try:
        img = ImageGrab.grab(all_screens=True)
    except Exception as e:  # noqa: BLE001 — grab turli OS xatolarini beradi
        return ToolResult(False, f"Ekranni olib boʻlmadi: {e}")
    if max(img.size) > MAX_SIDE:
        k = MAX_SIDE / max(img.size)
        img = img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS)
    out_dir = Path(ctx.workspace) / ".elnazariy_cache" / "ekran"
    out_dir.mkdir(parents=True, exist_ok=True)
    protect_cache(ctx.workspace)
    out = out_dir / f"ekran_{time.strftime('%Y%m%d_%H%M%S')}.png"
    img.convert("RGB").save(out)
    return ToolResult(True, f"Ekran saqlandi: {out} ({img.width}x{img.height}). view_image bilan koʻr.")


def _preprocess(path: Path) -> Image.Image:
    img = Image.open(path).convert("L")
    if img.height < 1000:
        img = img.resize((img.width * 2, img.height * 2), Image.LANCZOS)
    arr = np.asarray(img)
    t = otsu_threshold(arr)
    return Image.fromarray(((arr > t) * 255).astype(np.uint8))


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, check=False, capture_output=True, text=True, timeout=OCR_TIMEOUT, encoding="utf-8",
                          errors="replace", creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0)


def _installed_langs(exe: str) -> set[str]:
    try:
        p = _run([exe, "--list-langs"])
    except (OSError, subprocess.SubprocessError):
        return set()
    return {ln.strip() for ln in p.stdout.splitlines()[1:] if ln.strip()}


@tool("ocr_image", "Rasm matnini oʻqiydi (OCR).",
      risk="read")
def ocr_image(ctx, path: str, til: str = "uzb+uzb_cyrl+rus+eng") -> ToolResult:
    p = resolve_path(path, ctx.workspace, write=False)
    if not p.is_file():
        return ToolResult(False, f"Rasm topilmadi: {path}")
    exe = find_tesseract()
    if not exe:
        return ToolResult(False, INSTALL_HINT)
    have = _installed_langs(exe)
    langs = [x for x in til.split("+") if x in have] if have else til.split("+")
    if not langs:
        return ToolResult(False, f"Tesseract tillari ({til}) oʻrnatilmagan. Mavjud: {', '.join(sorted(have))}. {INSTALL_HINT}")
    try:
        pre = _preprocess(p)
    except (OSError, Image.DecompressionBombError) as e:
        return ToolResult(False, f"Rasmni ochib boʻlmadi: {e}")
    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        pre.save(tmp)
        r = _run([exe, tmp, "stdout", "-l", "+".join(langs), "--psm", "3"])
    except subprocess.TimeoutExpired:
        return ToolResult(False, f"OCR {OCR_TIMEOUT} soniyada tugamadi")
    except (OSError, subprocess.SubprocessError) as e:
        return ToolResult(False, f"Tesseract ishga tushmadi: {e}")
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    if r.returncode != 0:
        return ToolResult(False, f"Tesseract xatosi: {r.stderr.strip()[:300]}")
    text = r.stdout.strip()
    return ToolResult(True, text or "Rasmda oʻqiladigan matn topilmadi.")
