"""Checkpointlar: har yozish asbobidan OLDIN nusxa; undo bilan oxirgi navbat(lar)ni qaytarish.

Joylashuv: <root>/<session>/turns.json (navbatlar tartibi) va <root>/<session>/<turn>/manifest.json + files/<n>.
Manifest yozuvi: {"path", "backup", "created", "skipped", "kind"}. Hech narsa doimiy oʻchirilmaydi —
yaratilgan/ortiqcha fayllar Savatga yuboriladi, iloji boʻlmasa hisobotda aytiladi.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path

MAX_SNAPSHOT_BYTES = 200 * 1024 * 1024
MAX_BYTES = 1_073_741_824
MAX_TURNS = 50

_LOCK = threading.RLock()


def _key(path: Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _tree_size(path: Path, limit: int) -> int | None:
    """Papkadagi oddiy fayllar hajmi; limitdan oshsa None (toʻliq sanamasdan toʻxtaydi)."""
    total = 0
    for dirpath, _dirs, names in os.walk(path):
        for name in names:
            try:
                st = os.lstat(os.path.join(dirpath, name))
            except OSError:
                continue
            total += st.st_size
            if total > limit:
                return None
    return total


def _send_to_bin(paths: list[Path]) -> None:
    from elnazariy.tools import (
        trash,  # kech import: sinovlarda monkeypatch ishlashi uchun
    )

    trash.send_to_recycle_bin(paths)


class CheckpointStore:
    def __init__(self, root: Path, max_snapshot_bytes: int = MAX_SNAPSHOT_BYTES,
                 max_bytes: int = MAX_BYTES, max_turns: int = MAX_TURNS):
        self.root = Path(root)
        self.max_snapshot_bytes = max_snapshot_bytes
        self.max_bytes = max_bytes
        self.max_turns = max_turns

    # ---------- ichki yordamchilar ----------

    def _session(self, session_id: str) -> Path:
        return self.root / session_id

    @staticmethod
    def _read_json(path: Path, default):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return default

    @staticmethod
    def _write_json(path: Path, data) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)

    def _turns(self, session_id: str) -> list[dict]:
        turns = self._read_json(self._session(session_id) / "turns.json", [])
        # diskda yoʻq navbatlar (qoʻlda oʻchirilgan) tashlab yuboriladi
        return [t for t in turns if (self._session(session_id) / t["turn"]).is_dir()]

    def _save_turns(self, session_id: str, turns: list[dict]) -> None:
        self._write_json(self._session(session_id) / "turns.json", turns)

    def _manifest(self, turn_dir: Path) -> list[dict]:
        return self._read_json(turn_dir / "manifest.json", [])

    # ---------- snapshot ----------

    def snapshot(self, session_id: str, turn_id: str, path: Path) -> None:
        """Yoʻlning shu navbatdagi BIRINCHI holatini saqlaydi (keyingilari eʼtiborsiz)."""
        path = Path(path)
        with _LOCK:
            turn_dir = self._session(session_id) / turn_id
            manifest = self._manifest(turn_dir)
            if any(_key(Path(e["path"])) == _key(path) for e in manifest):
                return
            new_turn = not turn_dir.is_dir()
            (turn_dir / "files").mkdir(parents=True, exist_ok=True)
            entry = {"path": str(path), "backup": None, "created": False, "skipped": None, "kind": None}
            size = 0
            if not os.path.lexists(path):
                entry["created"] = True
            elif path.is_dir():
                entry["kind"] = "dir"
                size = _tree_size(path, self.max_snapshot_bytes)
                if size is None:
                    entry["skipped"], size = "katta", 0
                else:
                    name = str(len(manifest))
                    shutil.copytree(path, turn_dir / "files" / name, symlinks=True)
                    entry["backup"] = name
            else:
                entry["kind"] = "file"
                size = path.stat().st_size
                if size > self.max_snapshot_bytes:
                    entry["skipped"], size = "katta", 0
                else:
                    name = str(len(manifest))
                    shutil.copy2(path, turn_dir / "files" / name)
                    entry["backup"] = name
            manifest.append(entry)
            self._write_json(turn_dir / "manifest.json", manifest)

            turns = self._turns(session_id)
            rec = next((t for t in turns if t["turn"] == turn_id), None)
            if rec is None:
                rec = {"turn": turn_id, "ts": time.time(), "bytes": 0}
                turns.append(rec)
            rec["bytes"] += size
            self._save_turns(session_id, turns)
            if new_turn:
                self.prune(self.max_bytes, self.max_turns)

    # ---------- undo ----------

    def undo(self, session_id: str, turns: int = 1, current_turn: str = "") -> list[str]:
        """Oxirgi N navbatni teskari tartibda tiklaydi (current_turn hisobga olinmaydi). Hisobot qatorlari."""
        lines: list[str] = []
        with _LOCK:
            history = [t for t in self._turns(session_id) if t["turn"] != current_turn]
            for rec in reversed(history[-max(turns, 0):] if turns > 0 else []):
                turn_dir = self._session(session_id) / rec["turn"]
                ok = True
                for entry in reversed(self._manifest(turn_dir)):
                    ok &= self._restore(entry, turn_dir, lines)
                if not ok:
                    lines.append("Bu navbat toʻliq qaytarilmadi — nusxa saqlab qolindi, qolgan navbatlarga tegilmadi.")
                    break
                shutil.rmtree(turn_dir, ignore_errors=True)
                remaining = [t for t in self._turns(session_id) if t["turn"] != rec["turn"]]
                self._save_turns(session_id, remaining)
        return lines

    def _restore(self, entry: dict, turn_dir: Path, lines: list[str]) -> bool:
        target = Path(entry["path"])
        if entry.get("skipped"):
            lines.append(f"Oʻtkazib yuborildi (juda katta, nusxa olinmagan edi — {entry['skipped']}): {target}")
            return True
        if entry.get("created"):
            if not os.path.lexists(target):
                return True
            try:
                _send_to_bin([target])
            except OSError as e:
                lines.append(f"Savatga oʻtkazib boʻlmadi (oʻzingiz oʻchiring): {target} ({e})")
                return False
            lines.append(f"Savatga oʻtkazildi (shu navbatda yaratilgan edi): {target}")
            return True
        backup = turn_dir / "files" / entry["backup"]
        try:
            if entry.get("kind") == "dir":
                return self._restore_dir(backup, target, lines)
            if os.path.lexists(target) and (target.is_dir() and not target.is_symlink()):
                _send_to_bin([target])  # fayl oʻrnida papka paydo boʻlgan
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup, target)
        except OSError as e:
            lines.append(f"Tiklab boʻlmadi: {target} ({e})")
            return False
        lines.append(f"Fayl tiklandi: {target}")
        return True

    def _restore_dir(self, backup: Path, target: Path, lines: list[str]) -> bool:
        if os.path.lexists(target) and not target.is_dir():
            _send_to_bin([target])
        target.mkdir(parents=True, exist_ok=True)
        # nusxadan keyin paydo boʻlgan narsalar — Savatga (eng yuqori darajadagisi)
        extra: list[Path] = []
        for dirpath, dirs, names in os.walk(target):
            rel = Path(dirpath).relative_to(target)
            for name in list(dirs) + names:
                if not os.path.lexists(backup / rel / name):
                    extra.append(Path(dirpath) / name)
            dirs[:] = [d for d in dirs if os.path.lexists(backup / rel / d)]
        ok = True
        if extra:
            try:
                _send_to_bin(extra)
                lines += [f"Savatga oʻtkazildi (keyin yaratilgan edi): {p}" for p in extra]
            except OSError as e:
                lines.append(f"Savatga oʻtkazib boʻlmadi: {', '.join(map(str, extra))} ({e})")
                ok = False
        for dirpath, _dirs, names in os.walk(backup):
            rel = Path(dirpath).relative_to(backup)
            dest_dir = target / rel
            if os.path.lexists(dest_dir) and not dest_dir.is_dir():
                _send_to_bin([dest_dir])
            dest_dir.mkdir(parents=True, exist_ok=True)
            for name in names:
                dest = dest_dir / name
                if dest.is_dir() and not dest.is_symlink():
                    _send_to_bin([dest])
                shutil.copy2(Path(dirpath) / name, dest, follow_symlinks=False)
        lines.append(f"Papka tiklandi: {target}")
        return ok

    # ---------- prune ----------

    def prune(self, max_bytes: int = MAX_BYTES, max_turns: int = MAX_TURNS) -> None:
        """Har sessiyada eng yangi max_turns navbat; jami hajm max_bytes dan oshsa eng eskilari oʻchadi
        (eng soʻnggi navbat hech qachon oʻchirilmaydi)."""
        with _LOCK:
            if not self.root.is_dir():
                return
            everything: list[tuple[str, dict]] = []
            for sess in self.root.iterdir():
                if not sess.is_dir():
                    continue
                turns = self._turns(sess.name)
                cut = max(len(turns) - max(max_turns, 1), 0)  # eng soʻnggi navbat doim qoladi
                drop, keep = turns[:cut], turns[cut:]
                for rec in drop:
                    shutil.rmtree(sess / rec["turn"], ignore_errors=True)
                if drop:
                    self._save_turns(sess.name, keep)
                everything += [(sess.name, rec) for rec in keep]
            everything.sort(key=lambda item: item[1]["ts"])
            total = sum(rec["bytes"] for _s, rec in everything)
            removed: dict[str, set[str]] = {}
            for sess, rec in everything[:-1]:
                if total <= max_bytes:
                    break
                shutil.rmtree(self._session(sess) / rec["turn"], ignore_errors=True)
                total -= rec["bytes"]
                removed.setdefault(sess, set()).add(rec["turn"])
            for sess, gone in removed.items():
                self._save_turns(sess, [t for t in self._turns(sess) if t["turn"] not in gone])
