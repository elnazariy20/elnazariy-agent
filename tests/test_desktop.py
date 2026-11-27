import os
import re
from pathlib import Path

import pytest

from elnazariy import desktop
from elnazariy.desktop import DesktopApi, acquire_lock, release_lock

STATIC = Path(desktop.__file__).parent / "server" / "static"


UI_SRC = Path(desktop.__file__).parent.parent / "ui" / "src"


def _bundle(ext):
    return list((STATIC / "assets").glob(f"*.{ext}"))


def test_static_files_exist():
    # React + TypeScript build (ui/ → npm run build)
    assert (STATIC / "index.html").is_file()
    assert _bundle("js") and _bundle("css")


def test_html_has_no_external_urls():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    refs = re.findall(r"""(?:src|href)\s*=\s*["']([^"']+)["']""", html)
    assert refs, "havolalar topilmadi"
    assert not [r for r in refs if r.startswith(("http:", "https:", "//"))]


def test_css_has_no_external_urls():
    for css in STATIC.rglob("*.css"):
        urls = re.findall(r"url\(\s*['\"]?([^'\")]+)", css.read_text(encoding="utf-8"))
        assert not [u for u in urls if u.startswith(("http:", "https:", "//"))], css


def test_katex_fonts_bundled_locally():
    css = "".join(p.read_text(encoding="utf-8") for p in _bundle("css"))
    fonts = set(re.findall(r"/static/assets/(KaTeX_[\w-]+\.woff2)", css))
    assert fonts
    for f in fonts:
        assert (STATIC / "assets" / f).is_file(), f


def test_bundle_uses_same_origin_websocket():
    js = "".join(p.read_text(encoding="utf-8") for p in _bundle("js"))
    assert "location.host" in js and "ws://" in js


class FakeWindow:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def create_file_dialog(self, kind, **kw):
        self.calls.append(kind)
        return self.result


def test_pick_folder(monkeypatch):
    import webview

    win = FakeWindow(("D:\\Projects\\test",))
    monkeypatch.setattr(webview, "windows", [win])
    assert DesktopApi().pick_folder() == "D:\\Projects\\test"
    assert win.calls == [webview.FileDialog.FOLDER]


def test_pick_folder_cancelled(monkeypatch):
    import webview

    monkeypatch.setattr(webview, "windows", [FakeWindow(None)])
    assert DesktopApi().pick_folder() is None


def test_window_uses_own_icon_and_app_id(monkeypatch, tmp_path):
    import webview

    seen = {}
    monkeypatch.setattr(webview, "create_window", lambda title, url, **kw: seen.update(title=title, url=url))
    monkeypatch.setattr(webview, "start", lambda *a, **kw: seen.update(start=kw))
    monkeypatch.setattr(desktop, "_set_app_id", lambda: seen.update(app_id=True))
    assert desktop.run_desktop("http://127.0.0.1:8765", "s1", tmp_path) is True
    assert seen["title"] == "Elnazariy" and seen["url"].endswith("/?s=s1")
    assert seen["app_id"] is True
    icon = Path(seen["start"]["icon"])
    assert icon.name == "elnazariy.ico" and icon.is_file()


def test_quit_destroys_window(monkeypatch):
    import webview

    class W:
        destroyed = False

        def destroy(self):
            W.destroyed = True

    monkeypatch.setattr(webview, "windows", [W()])
    DesktopApi().quit()
    assert W.destroyed


def test_open_path(monkeypatch, tmp_path):
    opened = []
    monkeypatch.setattr(desktop, "_startfile", lambda p: opened.append(p))
    f = tmp_path / "a.xlsx"
    f.write_text("x")
    assert DesktopApi().open_path(str(f)) is True
    assert opened == [str(f)]
    assert DesktopApi().open_path(str(tmp_path / "yoq.txt")) is False


@pytest.mark.parametrize("name", ["yomon.bat", "x.exe", "s.ps1", "a.vbs", "l.lnk", "p.py", "h.hta"])
def test_open_path_never_runs_executables(monkeypatch, tmp_path, name):
    opened, selected = [], []
    monkeypatch.setattr(desktop, "_startfile", lambda p: opened.append(p))
    monkeypatch.setattr(desktop, "_select_in_explorer", lambda p: selected.append(p))
    f = tmp_path / name
    f.write_text("x")
    assert DesktopApi().open_path(str(f)) is True
    assert opened == [] and selected == [str(f)]


def test_markdown_sanitizer_and_its_tests_exist():
    # xavfsizlik vitest bilan tekshiriladi (ui/src/markdown.test.ts); bu yerda faqat mavjudligi
    src = (UI_SRC / "markdown.ts").read_text(encoding="utf-8")
    assert "renderer.html" in src and "renderer.link" in src and "renderer.image" in src
    assert "<script" in (UI_SRC / "markdown.test.ts").read_text(encoding="utf-8")


def test_api_has_no_public_window_attribute():
    # pywebview js_api public atributlarni JS ga eksport qiladi — oyna obyekti bo'lsa rekursiya bo'ladi
    api = DesktopApi()
    assert all(k.startswith("_") for k in vars(api))


def test_single_instance_lock(tmp_path):
    lock = tmp_path / "desktop.lock"
    assert acquire_lock(lock) is True
    assert acquire_lock(lock) is False  # shu jarayon tirik — ikkinchi nusxa yo'q
    release_lock(lock)
    assert acquire_lock(lock) is True
    release_lock(lock)


def test_stale_lock_is_taken_over(tmp_path):
    lock = tmp_path / "desktop.lock"
    lock.write_text("999999999")  # mavjud bo'lmagan PID
    assert acquire_lock(lock) is True
    assert lock.read_text() == str(os.getpid())
