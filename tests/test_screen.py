"""Ekran tasviri va OCR (Otsu)."""

import numpy as np
import pytest
from PIL import Image

from elnazariy.tools import screen
from elnazariy.tools.registry import ToolContext


@pytest.fixture
def ctx(settings, tmp_path):
    async def approve(name, summary):
        return True

    return ToolContext(settings=settings, workspace=tmp_path, session_id="s", approve=approve, emit=None)


def test_otsu_bimodal():
    gray = np.concatenate([np.full(500, 40), np.full(500, 200)]).astype(np.uint8)
    t = screen.otsu_threshold(gray)
    assert abs(t - 120) <= 2
    noisy = np.concatenate([np.random.default_rng(1).normal(60, 5, 2000), np.random.default_rng(2).normal(180, 5, 2000)])
    t2 = screen.otsu_threshold(np.clip(noisy, 0, 255).astype(np.uint8))
    assert abs(t2 - 120) <= 2


def test_capture_saves_png(ctx, monkeypatch):
    monkeypatch.setattr(screen.ImageGrab, "grab", lambda all_screens=True: Image.new("RGB", (4000, 1000), "white"))
    res = screen.screen_capture(ctx)
    assert res.ok and "view_image" in res.output
    pngs = list((ctx.workspace / ".elnazariy_cache" / "ekran").glob("ekran_*.png"))
    assert len(pngs) == 1
    assert max(Image.open(pngs[0]).size) <= 2560


def test_ocr_missing_tesseract_message(ctx, monkeypatch):
    Image.new("RGB", (50, 50), "white").save(ctx.workspace / "a.png")
    monkeypatch.setattr(screen, "find_tesseract", lambda: None)
    res = screen.ocr_image(ctx, "a.png")
    assert not res.ok and "winget install" in res.output and "Tesseract" in res.output


def test_protect_cache_does_not_follow_dangling_gitignore_symlink(tmp_path, tmp_path_factory):
    import os

    from elnazariy.tools.paths import protect_cache

    root = tmp_path / ".elnazariy_cache"
    root.mkdir()
    outside = tmp_path_factory.mktemp("tashqi") / "yozilmasin.txt"
    try:
        os.symlink(outside, root / ".gitignore")
    except OSError:
        pytest.skip("symlink yaratishga ruxsat yoʻq")
    protect_cache(tmp_path)
    assert not outside.exists()
