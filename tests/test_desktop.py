import os
import re
from pathlib import Path

import pytest

from elnazariy import desktop
from elnazariy.desktop import DesktopApi, acquire_lock, release_lock

STATIC = Path(desktop.__file__).parent / "server" / "static"


def test_static_files_exist():
    for f in ("index.html", "app.js", "app.css"):
        assert (STATIC / f).is_file(), f


def test_html_has_no_external_urls():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    refs = re.findall(r"""(?:src|href)\s*=\s*["']([^"']+)["']""", html)
    assert refs, "havolalar topilmadi"
    assert not [r for r in refs if r.startswith(("http:", "https:", "//"))]


def test_css_has_no_external_urls():
    for css in STATIC.rglob("*.css"):
        urls = re.findall(r"url\(\s*['\"]?([^'\")]+)", css.read_text(encoding="utf-8"))
        assert not [u for u in urls if u.startswith(("http:", "https:", "//"))], css


def test_katex_fonts_present():
    css = (STATIC / "vendor" / "katex" / "katex.min.css").read_text(encoding="utf-8")
    for f in set(re.findall(r"fonts/[\w-]+\.woff2", css)):
        assert (STATIC / "vendor" / "katex" / f).is_file(), f


def test_app_js_uses_same_origin_websocket():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "location.host" in js and "ws://" in js
    assert "https://" not in js and "http://" not in js.replace("http://127.0.0.1", "")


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
    assert win.calls == [webview.FOLDER_DIALOG]


def test_pick_folder_cancelled(monkeypatch):
    import webview

    monkeypatch.setattr(webview, "windows", [FakeWindow(None)])
    assert DesktopApi().pick_folder() is None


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


def test_js_escapes_raw_html_from_model():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "renderer.html" in js and "escapeHtml" in js
    assert "renderer.link" in js and "renderer.image" in js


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
