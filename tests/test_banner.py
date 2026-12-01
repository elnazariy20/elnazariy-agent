import builtins
import struct
import sys
import wave
from datetime import datetime

from rich.console import Console

from elnazariy.client import banner, sound
from elnazariy.config import load_settings

NOW = datetime(2026, 1, 2, 3, 4)


def _render(width=120, ascii_mode=False):
    con = Console(record=True, width=width, force_terminal=True, color_system="truecolor")
    con.print(banner.render_kali_banner("1.2.3", "qwen3.5:4b", "stt-uz", r"D:\ish", ascii_mode, width, NOW))
    return con


def test_banner_has_info_lines_and_gradient():
    con = _render()
    out = con.export_text(clear=False)
    for s in ("[+] Versiya: v1.2.3", "[+] Model: qwen3.5:4b", "[+] Ovoz (STT): stt-uz", r"[+] Papka: D:\ish",
              "[+] Sana/vaqt: 2026-01-02 03:04", "/yordam"):
        assert s in out
    assert "█" in out or "/" in out
    ansi = con.export_text(styles=True)
    assert len(set(__import__("re").findall(r"38;2;\d+;\d+;\d+", ansi))) >= 4


def test_banner_narrow_console_falls_back_to_plain_title():
    out = _render(width=20).export_text()
    assert "ELNAZARIY v1.2.3" in out and "[+] Versiya" in out


def test_banner_without_pyfiglet(monkeypatch):
    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "pyfiglet":
            raise ImportError
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake)
    out = _render().export_text()
    assert "ELNAZARIY v1.2.3" in out and "[+] Model: qwen3.5:4b" in out


def test_banner_ascii_mode_is_pure_ascii_hint():
    out = _render(ascii_mode=True).export_text()
    assert "Ctrl+D - chiqish" in out
    assert all(ord(c) < 128 for ln in banner.figlet_lines(120, ascii_only=True) for c in ln)
    assert banner.figlet_lines(120, ascii_only=True)


def test_boot_effect_silent_without_tty():
    con = Console(record=True, force_terminal=False)
    calls = []
    banner.boot_effect(con, sleep=calls.append)
    assert calls == [] and con.export_text() == ""


def test_boot_effect_on_tty_is_short():
    con = Console(record=True, force_terminal=True, width=80)
    calls = []
    banner.boot_effect(con, sleep=calls.append)
    assert 3 <= len(calls) <= 4 and sum(calls) <= 0.6
    assert "[ OK ]" in con.export_text()


def test_sound_disabled_or_missing_winsound(monkeypatch):
    assert sound.play_startup_sound(False) is False
    monkeypatch.setitem(sys.modules, "winsound", None)  # import -> ImportError
    assert sound.play_startup_sound(True) is False


def test_sound_plays_async_and_swallows_errors(monkeypatch):
    import types

    calls = []
    fake = types.SimpleNamespace(SND_FILENAME=1, SND_ASYNC=2, PlaySound=lambda p, f: calls.append((p, f)))
    monkeypatch.setitem(sys.modules, "winsound", fake)
    monkeypatch.setattr(sys, "platform", "win32")
    assert sound.play_startup_sound(True) is True
    assert calls[0][1] == 3 and calls[0][0].endswith("startup.wav")

    def boom(p, f):
        raise RuntimeError("yoq")

    fake.PlaySound = boom
    assert sound.play_startup_sound(True) is False


def test_startup_wav_properties():
    assert sound.STARTUP_WAV.is_file()
    with wave.open(str(sound.STARTUP_WAV)) as w:
        n, sr = w.getnframes(), w.getframerate()
        assert (w.getnchannels(), w.getsampwidth(), sr) == (1, 2, 44100)
        data = struct.unpack(f"<{n}h", w.readframes(n))
    assert 0.8 <= n / sr <= 2.0
    assert max(abs(x) for x in data) / 32768 <= 0.65


def test_config_defaults_and_env(tmp_path):
    s = load_settings(env={}, home=tmp_path)
    assert s.banner is True and s.startup_sound is True
    s = load_settings(env={"ELNAZARIY_STARTUP_SOUND": "0"}, home=tmp_path)
    assert s.startup_sound is False
