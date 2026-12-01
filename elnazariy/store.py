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
CREATE TABLE IF NOT EXISTS reminders (
    id TEXT PRIMARY KEY,
    session_id TEXT,
    due REAL NOT NULL,
    text TEXT NOT NULL,
    created REAL NOT NULL,
    fired REAL,
    cancelled INTEGER DEFAULT 0
);
-- 👍/👎 baholar: keyinchalik eval va o'qitish (fine-tuning) uchun ma'lumotlar to'plami.
-- Suhbatga FK yo'q: suhbat o'chirilsa ham baholangan namuna saqlanib qoladi (savol/javob nusxasi shu yerda).
CREATE TABLE IF NOT EXISTS feedback (
    session_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    rating INTEGER NOT NULL,
    comment TEXT NOT NULL DEFAULT '',
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    trajectory TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL,
    PRIMARY KEY (session_id, seq)
);
"""
_REMINDER_COLS = "id, session_id, due, text, created, fired, cancelled"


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

    def truncate(self, session_id: str, seq: int) -> None:
        """seq va undan keyingi xabarlarni o'chiradi (retry: oxirgi savoldan boshlab)."""
        with self._conn() as c:
            c.execute("DELETE FROM messages WHERE session_id=? AND seq>=?", (session_id, seq))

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

    # ---------- 👍/👎 baholar ----------
    def set_feedback(self, session_id: str, rating: int, text: str | None = None, comment: str = "",
                     model: str = "") -> dict | None:
        """Javobni baholaydi (1 = 👍, -1 = 👎, 0 = bahoni olib tashlash).

        text berilsa — shu matnli oxirgi javob, aks holda suhbatdagi oxirgi javob. Topilmasa None."""
        if rating not in (-1, 0, 1):
            raise ValueError("rating -1, 0 yoki 1 boʻlishi kerak")
        msgs = self.messages(session_id)
        want = text.strip() if text is not None else None
        idx = next((i for i in range(len(msgs) - 1, -1, -1)
                    if msgs[i].get("role") == "assistant" and str(msgs[i].get("content") or "").strip()
                    and (want is None or str(msgs[i]["content"]).strip() == want)), None)
        if idx is None:
            return None
        with self._conn() as c:
            if rating == 0:
                c.execute("DELETE FROM feedback WHERE session_id=? AND seq=?", (session_id, idx))
                return {"seq": idx, "rating": 0}
            q = next((i for i in range(idx, -1, -1) if msgs[i].get("role") == "user"), 0)
            traj = [{k: v for k, v in m.items() if k != "retry"} for m in msgs[q:idx + 1]]
            row = (session_id, idx, rating, comment.strip()[:2000], str(msgs[q].get("content", "")),
                   str(msgs[idx]["content"]), json.dumps(traj, ensure_ascii=False), model, time.time())
            c.execute("INSERT OR REPLACE INTO feedback VALUES (?,?,?,?,?,?,?,?,?)", row)
        return {"seq": idx, "rating": rating, "comment": row[3]}

    def feedback(self, session_id: str | None = None) -> list[dict]:
        """Baholar (session_id berilmasa — hammasi, eskisi birinchi)."""
        sql = "SELECT session_id, seq, rating, comment, question, answer, trajectory, model, created FROM feedback"
        args: tuple = ()
        if session_id is not None:
            sql += " WHERE session_id=?"
            args = (session_id,)
        with self._conn() as c:
            rows = c.execute(sql + " ORDER BY created", args).fetchall()
        return [{"session_id": r[0], "seq": r[1], "rating": r[2], "comment": r[3], "question": r[4], "answer": r[5],
                 "trajectory": json.loads(r[6]), "model": r[7], "created": r[8]} for r in rows]

    # ---------- eslatmalar ----------
    @staticmethod
    def _reminder(r) -> dict:
        return {"id": r[0], "session_id": r[1], "due": r[2], "text": r[3], "created": r[4], "fired": r[5],
                "cancelled": bool(r[6])}

    def add_reminder(self, session_id: str, due: float, text: str) -> str:
        rid = uuid.uuid4().hex[:8]
        with self._conn() as c:
            c.execute("INSERT INTO reminders (id, session_id, due, text, created) VALUES (?,?,?,?,?)",
                      (rid, session_id, due, text, time.time()))
        return rid

    def due_reminders(self, now: float) -> list[dict]:
        """Muddati yetgan, hali yuborilmagan va bekor qilinmagan eslatmalar (eskisi birinchi)."""
        with self._conn() as c:
            rows = c.execute(f"SELECT {_REMINDER_COLS} FROM reminders "
                             "WHERE fired IS NULL AND cancelled=0 AND due<=? ORDER BY due", (now,)).fetchall()
        return [self._reminder(r) for r in rows]

    def mark_fired(self, reminder_id: str, at: float) -> None:
        with self._conn() as c:
            c.execute("UPDATE reminders SET fired=? WHERE id=?", (at, reminder_id))

    def list_reminders(self) -> list[dict]:
        """Kutilayotgan (yuborilmagan, bekor qilinmagan) eslatmalar."""
        with self._conn() as c:
            rows = c.execute(f"SELECT {_REMINDER_COLS} FROM reminders "
                             "WHERE fired IS NULL AND cancelled=0 ORDER BY due").fetchall()
        return [self._reminder(r) for r in rows]

    def cancel_reminder(self, reminder_id: str) -> bool:
        with self._conn() as c:
            cur = c.execute("UPDATE reminders SET cancelled=1 WHERE id=? AND fired IS NULL AND cancelled=0",
                            (reminder_id,))
            return cur.rowcount > 0
