import threading
import time
from pathlib import Path

import pytest

from elnazariy.store import Session, SessionStore


@pytest.fixture
def store(tmp_path):
    return SessionStore(tmp_path / "e.db")


def test_create_and_list_newest_first(store, tmp_path):
    a = store.create(tmp_path, "app")
    time.sleep(0.01)
    b = store.create(tmp_path / "x", "terminal")
    assert isinstance(a, Session) and a.id != b.id
    assert [s.id for s in store.list()] == [b.id, a.id]
    assert store.get(b.id).source == "terminal"
    assert store.get(b.id).workspace == tmp_path / "x"


def test_append_and_messages_keep_order_and_types(store, tmp_path):
    s = store.create(tmp_path, "app")
    msgs = [
        {"role": "user", "content": "salom"},
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "read_file", "arguments": {"path": "a"}}}]},
        {"role": "tool", "tool_name": "read_file", "content": "oʻzbek ш"},
        {"role": "assistant", "content": "tayyor"},
    ]
    for m in msgs:
        store.append(s.id, m)
    assert store.messages(s.id) == msgs


def test_title_from_first_user_message(store, tmp_path):
    s = store.create(tmp_path, "app")
    assert store.get(s.id).title == "Yangi suhbat"
    store.append(s.id, {"role": "user", "content": "Sotuv\nfaylini tahlil qilib, viloyatlar boʻyicha hisobot tuz iltimos"})
    store.append(s.id, {"role": "user", "content": "ikkinchi"})
    title = store.get(s.id).title
    assert title.startswith("Sotuv faylini tahlil") and len(title) <= 41 and title.endswith("…")


def test_append_updates_order(store, tmp_path):
    a = store.create(tmp_path, "app")
    b = store.create(tmp_path, "app")
    time.sleep(0.01)
    store.append(a.id, {"role": "user", "content": "x"})
    assert store.list()[0].id == a.id


def test_rename_workspace_delete(store, tmp_path):
    s = store.create(tmp_path, "app")
    store.append(s.id, {"role": "user", "content": "x"})
    store.rename(s.id, "Ўзбекча номи")
    store.set_workspace(s.id, tmp_path / "yangi")
    got = store.get(s.id)
    assert got.title == "Ўзбекча номи" and got.workspace == tmp_path / "yangi"
    store.delete(s.id)
    assert store.get(s.id) is None and store.messages(s.id) == []


def test_persists_across_instances(tmp_path):
    s1 = SessionStore(tmp_path / "e.db")
    s = s1.create(tmp_path, "app")
    s1.append(s.id, {"role": "user", "content": "qoladi"})
    s2 = SessionStore(tmp_path / "e.db")
    assert s2.messages(s.id)[0]["content"] == "qoladi"


def test_concurrent_writers(tmp_path):
    st = SessionStore(tmp_path / "e.db")
    s = st.create(tmp_path, "app")
    errors = []

    def worker(n):
        try:
            other = SessionStore(tmp_path / "e.db")
            for i in range(30):
                other.append(s.id, {"role": "user", "content": f"{n}-{i}"})
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and len(st.messages(s.id)) == 120


def test_unknown_session(store):
    assert store.get("yoq") is None
    with pytest.raises(KeyError):
        store.append("yoq", {"role": "user", "content": "x"})
