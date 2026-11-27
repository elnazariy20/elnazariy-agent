import asyncio

import numpy as np
import pytest

from elnazariy.voice.manager import VoiceBusy, VoiceManager, VoiceUnavailable
from elnazariy.voice.text import number_words, prepare_for_speech


class FakeLLM:
    def __init__(self):
        self.calls = []

    async def unload(self):
        self.calls.append("unload")

    async def reload(self):
        self.calls.append("reload")


class FakeSTT:
    def __init__(self, text="salom dunyo", fail_load=False):
        self.text, self.fail_load = text, fail_load
        self.loaded = False
        self.calls = []

    def available(self):
        return None

    def load(self):
        if self.fail_load:
            raise RuntimeError("model topilmadi")
        self.loaded = True
        self.calls.append("load")

    def transcribe(self, audio):
        self.calls.append(("transcribe", len(audio)))
        return self.text

    def unload(self):
        self.loaded = False
        self.calls.append("unload")


class FakeMic:
    def __init__(self, seconds=1.0):
        self.seconds = seconds
        self.on = False

    def start(self):
        self.on = True

    def stop(self):
        self.on = False
        return np.zeros(int(16000 * self.seconds), dtype=np.float32)

    def level(self):
        return 0.3 if self.on else 0.0

    def elapsed(self):
        return 1.0


def run(coro):
    return asyncio.run(coro)


def make(**kw):
    llm, stt, mic = FakeLLM(), kw.get("stt") or FakeSTT(), kw.get("mic") or FakeMic()
    return VoiceManager(llm=llm, stt=stt, mic=mic), llm, stt, mic


def test_start_records_immediately_and_swaps_models_in_background():
    """Tugma bosilishi bilan yozuv boshlanadi (gapirishni kutmasdan); LLM tushirish + STT yuklash fonda."""
    vm, llm, stt, mic = make()

    async def go():
        await vm.start()
        assert mic.on and vm.status()["state"] == "listening"
        await vm.prepared()

    run(go())
    assert llm.calls == ["unload"]
    assert stt.calls == ["load"]


def test_stop_transcribes_frees_stt_and_brings_llm_back():
    vm, llm, stt, mic = make()

    async def go():
        await vm.start()
        text = await vm.stop()
        await vm.wait_idle()
        return text

    assert run(go()) == "salom dunyo"
    assert not mic.on
    assert stt.calls[-1] == "unload" and not stt.loaded
    assert llm.calls == ["unload", "reload"]
    assert vm.status()["state"] == "idle"


def test_cancel_discards_audio_and_restores_llm():
    vm, llm, stt, _mic = make()

    async def go():
        await vm.start()
        await vm.cancel()
        await vm.wait_idle()

    run(go())
    assert not any(isinstance(c, tuple) for c in stt.calls)  # transcribe chaqirilmadi
    assert llm.calls == ["unload", "reload"] and not stt.loaded


def test_second_start_while_listening_is_rejected():
    vm, *_ = make()

    async def go():
        await vm.start()
        with pytest.raises(VoiceBusy):
            await vm.start()

    run(go())


def test_failed_stt_load_restores_llm_and_reports_on_stop():
    vm, llm, _stt, mic = make(stt=FakeSTT(fail_load=True))

    async def go():
        await vm.start()
        await vm.prepared()
        assert "model topilmadi" in vm.status()["error"]
        text = await vm.stop()
        await vm.wait_idle()
        return text

    assert run(go()) == ""
    assert llm.calls == ["unload", "reload"]
    assert not mic.on and vm.status()["state"] == "idle"
    assert "model topilmadi" in vm.status()["error"]


def test_unavailable_module_refuses_start_without_touching_llm():
    vm, llm, stt, mic = make()
    stt.available = lambda: "faster-whisper yoʻq"
    with pytest.raises(VoiceUnavailable):
        run(vm.start())
    assert llm.calls == [] and not mic.on


def test_mic_open_failure_reports_and_keeps_llm():
    class BadMic(FakeMic):
        def start(self):
            raise RuntimeError("Mikrofon ochilmadi")

    vm, llm, _stt, _mic = make(mic=BadMic())
    with pytest.raises(VoiceUnavailable):
        run(vm.start())
    assert llm.calls == [] and vm.status()["state"] == "idle"


def test_very_short_recording_returns_empty_without_model_call():
    vm, _llm, stt, _mic = make(mic=FakeMic(seconds=0.1))

    async def go():
        await vm.start()
        return await vm.stop()

    assert run(go()) == ""
    assert not any(isinstance(c, tuple) for c in stt.calls)


def test_stop_without_start_returns_empty():
    vm, *_ = make()
    assert run(vm.stop()) == ""


# ---------- TTS uchun matn tayyorlash ----------

def test_number_words():
    assert number_words(0) == "nol"
    assert number_words(7) == "yetti"
    assert number_words(21) == "yigirma bir"
    assert number_words(105) == "bir yuz besh"
    assert number_words(2026) == "ikki ming yigirma olti"
    assert number_words(1_500_000) == "bir million besh yuz ming"


def test_prepare_removes_markdown_and_code_and_reads_numbers():
    md = "## Natija\n**Muhim:** 3 ta fayl topildi.\n```python\nprint(1)\n```\n- `a.py` tayyor\n[havola](http://x)"
    out = prepare_for_speech(md)
    assert "print" not in out and "```" not in out and "**" not in out and "#" not in out
    assert "uch ta fayl" in out
    assert "havola" in out and "http" not in out


def test_prepare_converts_cyrillic_and_decimals():
    out = prepare_for_speech("Салом, нарх 2,5 сўм")
    assert out.startswith("Salom")
    assert "ikki butun besh" in out


def test_prepare_empty_after_cleanup():
    assert prepare_for_speech("```\ncode\n```") == ""


# ---------- server: /api/voice/*, /api/tts, /skill ----------

from fastapi.testclient import TestClient

from elnazariy.server.app import create_app
from elnazariy.store import SessionStore
from elnazariy.tools import files as files_mod
from elnazariy.tools.registry import Registry, collect_tools


class FakeTTS:
    def __init__(self, problem=None):
        self.problem, self.calls = problem, []

    def available(self):
        return self.problem

    def synthesize(self, text):
        self.calls.append(text)
        return b"RIFFfake" if text.strip() else None


def make_app(settings, tmp_path, tts=None):
    from elnazariy.runtime import default_agent_factory
    from tests.fakes import FakeLLM

    store = SessionStore(tmp_path / "v.db")
    registry = Registry()
    for fn in collect_tools(files_mod):
        registry.add(fn)
    llm = FakeLLM([])
    real = default_agent_factory(settings, registry)

    def factory(session, s, approve):
        agent = real(session, s, approve)
        agent.llm = llm
        agent.system_prompt = lambda: "SYS"
        return agent

    vm, fllm, stt, _mic = make()
    app = create_app(settings, store, factory, registry=registry, voice=vm, tts=tts or FakeTTS())
    return TestClient(app, base_url="http://127.0.0.1:8765"), vm, fllm, stt, store, llm


def test_voice_endpoints_full_cycle(settings, tmp_path):
    client, _vm, fllm, _stt, *_ = make_app(settings, tmp_path)
    assert client.get("/api/voice/status").json()["state"] == "idle"
    assert client.post("/api/voice/start").status_code == 200
    st = client.get("/api/voice/status").json()
    assert st["state"] == "listening" and st["level"] > 0
    assert client.post("/api/voice/start").status_code == 409
    r = client.post("/api/voice/stop").json()
    assert r["text"] == "salom dunyo"
    assert "unload" in fllm.calls


def test_voice_start_refused_when_unavailable(settings, tmp_path):
    client, _vm, fllm, stt, *_ = make_app(settings, tmp_path)
    stt.available = lambda: "model yoʻq"
    r = client.post("/api/voice/start")
    assert r.status_code == 503 and "model" in r.json()["detail"]
    assert fllm.calls == []  # LLM tushirilmadi


def test_tts_endpoint_returns_wav_and_handles_empty(settings, tmp_path):
    tts = FakeTTS()
    client, *_ = make_app(settings, tmp_path, tts=tts)
    r = client.post("/api/tts", json={"text": "Salom"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav" and r.content == b"RIFFfake"
    assert client.post("/api/tts", json={"text": "   "}).status_code == 400


def test_tts_unavailable(settings, tmp_path):
    client, *_ = make_app(settings, tmp_path, tts=FakeTTS(problem="torch yoʻq"))
    r = client.post("/api/tts", json={"text": "Salom"})
    assert r.status_code == 503
    assert client.get("/api/voice/status").json()["tts_available"] is False


def test_skill_command_is_expanded_for_model_but_echo_is_original(settings, tmp_path):
    from elnazariy.skills import expand_skill_command
    from tests.fakes import say

    skill_dir = settings.home / "skills" / "salomlash"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("---\nname: salomlash\ndescription: salom berish\n---\nSalom de.", encoding="utf-8")

    assert expand_skill_command("oddiy savol", settings) is None
    assert expand_skill_command("/nomalum ish", settings) is None
    out = expand_skill_command("/salomlash Alini tabrikla", settings)
    assert "load_skill" in out and "salomlash" in out and "Alini tabrikla" in out
    assert "salomlash" in expand_skill_command("/salomlash", settings)

    client, _vm, _fllm, _stt, store, llm = make_app(settings, tmp_path)
    llm.script = [say("Bajarildi")]
    ws_dir = tmp_path / "ish"
    ws_dir.mkdir()
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir)}).json()["id"]
    with client.websocket_connect(f"/ws/{sid}", headers={"host": "127.0.0.1:8765"}) as ws:
        ws.receive_json()  # history
        ws.send_json({"type": "user", "text": "/salomlash Alini tabrikla"})
        echo = ws.receive_json()
        assert echo == {"type": "user_echo", "text": "/salomlash Alini tabrikla"}
        while ws.receive_json()["type"] not in ("done", "error"):
            pass
    msgs = store.messages(sid)
    assert any(m["role"] == "user" and "load_skill" in m["content"] for m in msgs)


def test_user_message_rejected_while_mic_listening(settings, tmp_path):
    client, _vm, *_ = make_app(settings, tmp_path)
    ws_dir = tmp_path / "ish2"
    ws_dir.mkdir()
    sid = client.post("/api/sessions", json={"workspace": str(ws_dir)}).json()["id"]
    client.post("/api/voice/start")
    with client.websocket_connect(f"/ws/{sid}", headers={"host": "127.0.0.1:8765"}) as ws:
        ws.receive_json()
        ws.send_json({"type": "user", "text": "salom"})
        m = ws.receive_json()
        assert m["type"] == "error" and "Mikrofon" in m["message"]


def test_silero_receives_cyrillic_split_sentences(tmp_path):
    """Silero faqat kirill harflarini taniydi: lotin javob kirillga o'girilib, gaplarga bo'linib yuboriladi."""
    import torch

    from elnazariy.voice.tts import SileroTTS

    class FakeModel:
        def __init__(self):
            self.texts = []

        def apply_tts(self, text, speaker, sample_rate):
            self.texts.append(text)
            return torch.zeros(4800)

    t = SileroTTS(tmp_path / "x.pt")
    t.model = FakeModel()
    wav = t.synthesize("**Natija:** 3 ta fayl tayyor. Qishloq goʻzal!")
    assert wav[:4] == b"RIFF"
    assert t.model.texts == ["Натижа: уч та файл тайёр. Қишлоқ гўзал!"]  # qisqa gaplar bitta bo'lakda
    assert t.synthesize("```\nkod\n```") is None


def test_quiet_audio_is_amplified_but_silence_and_loud_untouched():
    from elnazariy.voice.stt import normalize_gain

    quiet = np.full(16000, 0.05, dtype=np.float32)
    assert abs(float(np.abs(normalize_gain(quiet)).max()) - 0.9) < 1e-3
    loud = np.full(16000, 0.95, dtype=np.float32)
    assert np.array_equal(normalize_gain(loud), loud)
    silence = np.full(16000, 0.0005, dtype=np.float32)  # shovqin — 20x dan oshiq kuchaytirilmaydi
    assert float(np.abs(normalize_gain(silence)).max()) <= 0.0005 * 20 + 1e-6
    assert normalize_gain(np.zeros(0, dtype=np.float32)).size == 0
