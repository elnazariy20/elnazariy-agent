"""👍/👎 baholar: ombor, API va terminal buyrug'i."""

import pytest

from elnazariy.client.terminal import COMMANDS, HELP
from elnazariy.server.app import create_app
from elnazariy.store import SessionStore
from elnazariy.tools.registry import Registry
from tests.test_server import LocalClient


def _chat(store: SessionStore, ws):
    s = store.create(ws, "app")
    for m in [
        {"role": "user", "content": "salom", "retry": {"text": "salom", "files": []}},
        {"role": "assistant", "content": "Salom!"},
        {"role": "user", "content": "fayl yarat"},
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "write_file", "arguments": {}}}]},
        {"role": "tool", "tool_name": "write_file", "content": "Yozildi"},
        {"role": "assistant", "content": "Fayl tayyor."},
    ]:
        store.append(s.id, m)
    return s


def test_rate_last_answer_saves_question_and_trajectory(tmp_path):
    store = SessionStore(tmp_path / "f.db")
    s = _chat(store, tmp_path)
    res = store.set_feedback(s.id, -1, comment=" papka noto'g'ri ", model="qwen")
    assert res == {"seq": 5, "rating": -1, "comment": "papka noto'g'ri"}
    [f] = store.feedback(s.id)
    assert f["question"] == "fayl yarat" and f["answer"] == "Fayl tayyor." and f["model"] == "qwen"
    assert [m["role"] for m in f["trajectory"]] == ["user", "assistant", "tool", "assistant"]


def test_rate_by_text_and_replace_and_remove(tmp_path):
    store = SessionStore(tmp_path / "f.db")
    s = _chat(store, tmp_path)
    assert store.set_feedback(s.id, 1, text="Salom!")["seq"] == 1
    [f] = store.feedback(s.id)
    assert f["question"] == "salom" and "retry" not in f["trajectory"][0]
    store.set_feedback(s.id, -1, text="Salom!")  # qayta baholash — almashtiradi
    assert [x["rating"] for x in store.feedback(s.id)] == [-1]
    store.set_feedback(s.id, 0, text="Salom!")
    assert store.feedback(s.id) == []


def test_feedback_survives_session_delete(tmp_path):
    store = SessionStore(tmp_path / "f.db")
    s = _chat(store, tmp_path)
    store.set_feedback(s.id, 1)
    store.delete(s.id)
    assert len(store.feedback()) == 1


def test_unknown_answer_and_bad_rating(tmp_path):
    store = SessionStore(tmp_path / "f.db")
    s = _chat(store, tmp_path)
    assert store.set_feedback(s.id, 1, text="bunday javob yo'q") is None
    empty = store.create(tmp_path, "app")
    assert store.set_feedback(empty.id, 1) is None
    with pytest.raises(ValueError):
        store.set_feedback(s.id, 5)


def test_feedback_api(settings, tmp_path):
    store = SessionStore(tmp_path / "api.db")
    s = _chat(store, tmp_path)
    client = LocalClient(create_app(settings, store, lambda *a: None, registry=Registry()),
                         base_url="http://127.0.0.1:8765")
    r = client.post(f"/api/feedback/{s.id}", json={"rating": 1, "text": "Fayl tayyor."})
    assert r.status_code == 200 and r.json()["seq"] == 5
    assert client.get(f"/api/feedback/{s.id}").json() == [
        {"seq": 5, "rating": 1, "comment": "", "answer": "Fayl tayyor."}]
    assert client.get("/api/feedback").json()[0]["question"] == "fayl yarat"
    assert client.post(f"/api/feedback/{s.id}", json={"rating": 3}).status_code == 400
    assert client.post(f"/api/feedback/{s.id}", json={"rating": "x"}).status_code == 400
    assert client.post(f"/api/feedback/{s.id}", json={"rating": 1, "text": "yo'q"}).status_code == 404
    assert client.post("/api/feedback/yoqsessiya", json={"rating": 1}).status_code == 404


def test_terminal_lists_feedback_commands():
    assert "/yaxshi" in COMMANDS and "/yomon" in COMMANDS
    assert "/yaxshi" in HELP and "/yomon" in HELP
