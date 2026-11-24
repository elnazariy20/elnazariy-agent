"""Suhbatlar ombori (SQLite, WAL): ilova va terminal bir xil suhbatlarni ko'radi."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

DEFAULT_TITLE = "Yangi suhbat"
TITLE_LEN = 40

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    workspace TEXT NOT NULL,
    source TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (session_id, seq)
);
"""


@dataclass
class Session:
    id: str
    title: str
    workspace: Path
    source: str
    created_at: float
    updated_at: float

    def to_json(self) -> dict:
        return {"id": self.id, "title": self.title, "workspace": str(self.workspace), "source": self.source,
                "created_at": self.created_at, "updated_at": self.updated_at}


def _row(r) -> Session:
    return Session(r[0], r[1], Path(r[2]), r[3], r[4], r[5])


def make_title(text: str) -> str:
    t = " ".join(text.split())
    return t if len(t) <= TITLE_LEN else t[:TITLE_LEN].rstrip() + "…"


class SessionStore:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(_SCHEMA)

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def create(self, workspace: Path, source: Literal["app", "terminal"]) -> Session:
        now = time.time()
        s = Session(uuid.uuid4().hex[:12], DEFAULT_TITLE, Path(workspace), source, now, now)
        with self._conn() as c:
            c.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?)",
                      (s.id, s.title, str(s.workspace), s.source, s.created_at, s.updated_at))
        return s

    def list(self) -> list[Session]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM sessions ORDER BY updated_at DESC").fetchall()
        return [_row(r) for r in rows]

    def get(self, session_id: str) -> Session | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        return _row(r) if r else None

    def append(self, session_id: str, message: dict) -> None:
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            r = c.execute("SELECT title FROM sessions WHERE id=?", (session_id,)).fetchone()
            if r is None:
                raise KeyError(session_id)
            seq = c.execute("SELECT COALESCE(MAX(seq), -1) + 1 FROM messages WHERE session_id=?",
                            (session_id,)).fetchone()[0]
            c.execute("INSERT INTO messages VALUES (?,?,?)",
                      (session_id, seq, json.dumps(message, ensure_ascii=False)))
            title = r[0]
            if title == DEFAULT_TITLE and message.get("role") == "user" and str(message.get("content", "")).strip():
                title = make_title(message["content"])
            c.execute("UPDATE sessions SET updated_at=?, title=? WHERE id=?", (time.time(), title, session_id))

    def messages(self, session_id: str) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT data FROM messages WHERE session_id=? ORDER BY seq", (session_id,)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def rename(self, session_id: str, title: str) -> None:
        with self._conn() as c:
            c.execute("UPDATE sessions SET title=? WHERE id=?", (title.strip() or DEFAULT_TITLE, session_id))

    def set_workspace(self, session_id: str, path: Path) -> None:
        with self._conn() as c:
            c.execute("UPDATE sessions SET workspace=?, updated_at=? WHERE id=?", (str(path), time.time(), session_id))

    def delete(self, session_id: str) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM messages WHERE session_id=?", (session_id,))
            c.execute("DELETE FROM sessions WHERE id=?", (session_id,))
