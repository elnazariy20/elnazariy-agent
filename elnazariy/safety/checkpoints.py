"""Checkpointlar: har yozish asbobidan OLDIN nusxa; undo bilan oxirgi navbat(lar)ni qaytarish.

Joylashuv: <root>/<session>/turns.json (navbatlar tartibi) va <root>/<session>/<turn>/manifest.json + files/<n>.
Manifest yozuvi: {"path", "backup", "created", "skipped", "kind"} (+ havola uchun "link_target", "is_junction",
"is_dir"; papka ichidagi havolalar uchun "links"). Hech narsa doimiy oʻchirilmaydi: yaratilgan yoki keyin
oʻzgartirilgan narsalar Savatga yuboriladi, iloji boʻlmasa hisobotda aytiladi va ustiga yozilmaydi.

Xavfsizlik: tiklashda har nishon qayta tekshiriladi (sandbox, yoʻlda havola yoʻqligi); havola orqali hech
qachon yozilmaydi; havolalarning oʻzi (manzili emas) saqlanadi va qayta yaratiladi.
"""

from __future__ import annotations

import filecmp
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

from elnazariy.tools import trash
from elnazariy.tools.paths import _inside, desktop_dir, resolve_path

MAX_SNAPSHOT_BYTES = 200 * 1024 * 1024
MAX_TURN_BYTES = 300 * 1024 * 1024
MAX_BYTES = 1_073_741_824
MAX_TURNS = 50

_LOCK = threading.RLock()


def _key(path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _log(msg: str) -> None:
    print(f"[elnazariy] checkpoint: {msg}", file=sys.stderr)


def _is_link(p: Path) -> bool:
    return trash._is_link(p)


def _bin(paths: list[Path]) -> None:
    trash.send_to_recycle_bin(paths)  # atribut orqali: sinovlarda monkeypatch ishlaydi


def _walk(root: Path):
    """(nisbiy yoʻl, tur) — tur: "dir" | "file" | "link". Havolalar ichiga kirilmaydi."""
    stack = [Path()]
    while stack:
        rel = stack.pop()
        try:
            entries = sorted(os.scandir(root / rel), key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            r = rel / entry.name
            full = root / r
            if _is_link(full):
                yield r, "link"
            elif entry.is_dir(follow_symlinks=False):
                yield r, "dir"
                stack.append(r)
            else:
                yield r, "file"


def _tree_size(path: Path, limit: int) -> int | None:
    """Papkadagi oddiy fayllar hajmi (havolalar ichiga kirilmaydi); limitdan oshsa None."""
    total = 0
    for rel, kind in _walk(path):
        if kind == "file":
            try:
                total += os.lstat(path / rel).st_size
            except OSError:
                continue
            if total > limit:
                return None
    return total


def _link_info(p: Path) -> dict:
    target = os.readlink(p)
    target = target.removeprefix("\\\\?\\")
    is_junction = bool(getattr(Path(p), "is_junction", lambda: False)())
    return {"link_target": target, "is_junction": is_junction, "is_dir": is_junction or os.path.isdir(p)}


def _make_link(path: Path, info: dict) -> None:
    if info.get("is_junction"):
        # tashqi jarayon (cmd.exe) yoʻq: yoʻldagi & | ^ % kabi belgilar buyruq sifatida talqin qilinmaydi
        try:
            import _winapi

            create = _winapi.CreateJunction
        except (ImportError, AttributeError):
            raise OSError("junction faqat Windows'da yaratiladi") from None
        create(str(info["link_target"]), str(path))
        if not os.path.lexists(path):
            raise OSError("junction yaratilmadi")
    else:
        os.symlink(info["link_target"], path, target_is_directory=bool(info.get("is_dir")))


def _same_link(path: Path, info: dict) -> bool:
    try:
        return _is_link(path) and _key(_link_info(path)["link_target"]) == _key(info["link_target"])
    except OSError:
        return False


def _rmtree(path: Path) -> bool:
    shutil.rmtree(path, ignore_errors=True)
    return not os.path.lexists(path)


class CheckpointStore:
    def __init__(self, root: Path, max_snapshot_bytes: int = MAX_SNAPSHOT_BYTES,
                 max_bytes: int = MAX_BYTES, max_turns: int = MAX_TURNS, max_turn_bytes: int = MAX_TURN_BYTES):
        self.root = Path(root)
        self.max_snapshot_bytes = max_snapshot_bytes
        self.max_bytes = max_bytes
        self.max_turns = max_turns
        self.max_turn_bytes = max_turn_bytes
        self.failed = False  # oxirgi undo da biror yozuv tiklanmadimi

    # ---------- ichki yordamchilar ----------

    def _session(self, session_id: str) -> Path:
        return self.root / session_id

    @staticmethod
    def _write_json(path: Path, data) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)

    def _turns(self, session_id: str) -> list[dict]:
        """Navbatlar roʻyxati. Buzuq (JSON/tuzilma xato) — boʻsh deb olinadi; vaqtinchalik oʻqish xatosi
        (qulf, ruxsat) — OSError koʻtariladi, chaqiruvchi hech narsani oʻchirmaydi."""
        path = self._session(session_id) / "turns.json"
        if not path.exists():
            return []
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as e:
            _log(f"turns.json oʻqilmadi ({path}): {e} — bu safar tegilmaydi")
            raise
        try:
            turns = json.loads(text)
            if not isinstance(turns, list):
                raise TypeError("roʻyxat emas")
            turns = [t for t in turns if isinstance(t, dict) and isinstance(t.get("turn"), str)]
        except (ValueError, TypeError) as e:
            _log(f"buzuq turns.json ({path}): {e} — boʻsh deb olinadi")
            return []
        return [t for t in turns if (self._session(session_id) / t["turn"]).is_dir()]

    def _save_turns(self, session_id: str, turns: list[dict]) -> None:
        self._write_json(self._session(session_id) / "turns.json", turns)

    def _manifest(self, turn_dir: Path) -> list[dict]:
        try:
            data = json.loads((turn_dir / "manifest.json").read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    # ---------- snapshot ----------

    def _record(self, session_id: str, turn_id: str, path: Path, make_entry) -> None:
        with _LOCK:
            turn_dir = self._session(session_id) / turn_id
            manifest = self._manifest(turn_dir)
            if any(_key(e["path"]) == _key(path) for e in manifest):
                return  # shu navbatdagi birinchi holat saqlanadi
            new_turn = not turn_dir.is_dir()
            (turn_dir / "files").mkdir(parents=True, exist_ok=True)
            turns = self._turns(session_id)
            rec = next((t for t in turns if t["turn"] == turn_id), None)
            if rec is None:
                rec = {"turn": turn_id, "ts": time.time(), "bytes": 0}
                turns.append(rec)
            entry = {"path": str(path), "backup": None, "created": False, "skipped": None, "kind": None}
            budget = max(0, self.max_turn_bytes - rec["bytes"])  # bitta navbat ham diskni toʻldirmasin
            size = make_entry(entry, turn_dir / "files" / str(len(manifest)), budget)
            manifest.append(entry)
            self._write_json(turn_dir / "manifest.json", manifest)
            rec["bytes"] += size
            self._save_turns(session_id, turns)
            if new_turn:
                self.prune(self.max_bytes, self.max_turns)

    def snapshot(self, session_id: str, turn_id: str, path: Path, dirs: bool = True) -> None:
        """Yoʻlning shu navbatdagi BIRINCHI holatini saqlaydi. dirs=False: papka boʻlsa nusxa olinmaydi.
        Havola boʻlsa — faqat havolaning oʻzi (snapshot_link)."""
        path = Path(path)
        if os.path.lexists(path) and _is_link(path):
            self.snapshot_link(session_id, turn_id, path)
            return
        if path.is_dir() and not dirs:
            return

        def make(entry, dest: Path, budget: int) -> int:
            limit = min(self.max_snapshot_bytes, budget)
            if not os.path.lexists(path):
                entry["created"] = True
                return 0
            if path.is_dir():
                entry["kind"] = "dir"
                size = _tree_size(path, limit)
                if size is None:
                    entry["skipped"] = "katta"
                    return 0
                dest.mkdir()
                links = []
                for rel, kind in _walk(path):
                    if kind == "dir":
                        (dest / rel).mkdir(exist_ok=True)
                    elif kind == "file":
                        shutil.copy2(path / rel, dest / rel, follow_symlinks=False)
                    else:
                        try:
                            links.append({"rel": rel.as_posix(), **_link_info(path / rel)})
                        except OSError as e:
                            _log(f"havola oʻqilmadi: {path / rel}: {e}")
                entry["backup"] = dest.name
                entry["links"] = links
                return size
            entry["kind"] = "file"
            size = path.stat().st_size
            if size > limit:
                entry["skipped"] = "katta"
                return 0
            shutil.copy2(path, dest)
            entry["backup"] = dest.name
            return size

        self._record(session_id, turn_id, path, make)

    def snapshot_link(self, session_id: str, turn_id: str, path: Path) -> None:
        """Havolaning oʻzini (manzilini emas) saqlaydi; manzil sandbox tashqarisida boʻlsa ham."""
        path = Path(path)

        def make(entry, dest: Path, budget: int) -> int:
            entry["kind"] = "link"
            entry.update(_link_info(path))
            return 0

        self._record(session_id, turn_id, path, make)

    # ---------- undo ----------

    def undo(self, session_id: str, turns: int = 1, current_turn: str = "", *, workspace: Path) -> list[str]:
        """Oxirgi N navbatni teskari tartibda tiklaydi (current_turn hisobga olinmaydi). Hisobot qatorlari.
        Har nishon workspace/ish stoli ichida va yoʻlida havola yoʻqligi qayta tekshiriladi."""
        lines: list[str] = []
        self.failed = False
        with _LOCK:
            history = [t for t in self._turns(session_id) if t["turn"] != current_turn]
            for rec in reversed(history[-turns:] if turns > 0 else []):
                turn_dir = self._session(session_id) / rec["turn"]
                ok = True
                for entry in reversed(self._manifest(turn_dir)):
                    ok &= self._restore(entry, turn_dir, Path(workspace), lines)
                if not ok:
                    self.failed = True
                    lines.append("Bu navbat toʻliq qaytarilmadi — nusxa saqlab qolindi, qolgan navbatlarga tegilmadi.")
                    break
                if not _rmtree(turn_dir):
                    _log(f"navbat papkasi oʻchmadi: {turn_dir} (keyin prune tozalaydi)")
                self._save_turns(session_id, [t for t in self._turns(session_id) if t["turn"] != rec["turn"]])
        return lines

    @staticmethod
    def _unsafe(target: Path, workspace: Path, own_link: bool = False) -> str | None:
        """Nishonga yozish xavfli boʻlsa sabab; xavfsiz boʻlsa None. own_link: havolaning oʻzi tiklanadi."""
        check = target.parent if own_link else target
        try:
            resolved = resolve_path(str(check), workspace, write=True)
        except PermissionError as e:
            return str(e)
        if _key(resolved) != _key(check):
            return "yoʻlda havola (symlink/junction) bor"
        if not own_link and os.path.lexists(target) and _is_link(target):
            return "nishon havola (symlink/junction)"
        roots = [Path(workspace).resolve(), desktop_dir()]
        root = next((r for r in roots if _inside(check, r)), None)
        if root is not None:
            cur = check
            while _key(cur) != _key(root) and _inside(cur, root):
                if os.path.lexists(cur) and _is_link(cur):
                    return f"yoʻlda havola bor: {cur}"
                cur = cur.parent
        return None

    @staticmethod
    def _bin_current(target: Path, lines: list[str]) -> bool:
        try:
            _bin([target])
        except OSError as e:
            lines.append(f"Joriy versiyani Savatga oʻtkazib boʻlmadi — tegilmadi: {target} ({e})")
            return False
        lines.append(f"Ustiga yozishdan oldin joriy versiya Savatga oʻtkazildi (yoʻqolmaydi): {target}")
        return True

    def _restore(self, entry: dict, turn_dir: Path, workspace: Path, lines: list[str]) -> bool:
        target = Path(entry["path"])
        if entry.get("skipped"):
            lines.append(f"Oʻtkazib yuborildi (juda katta, nusxa olinmagan edi — {entry['skipped']}): {target}")
            return True
        kind = entry.get("kind")
        why = self._unsafe(target, workspace, own_link=kind == "link")
        if why:
            lines.append(f"Tiklash rad etildi: {target} — {why}")
            return False
        if kind == "link":
            return self._restore_link(target, entry, lines)
        if entry.get("created"):
            if not os.path.lexists(target):
                return True
            try:
                _bin([target])
            except OSError as e:
                lines.append(f"Savatga oʻtkazib boʻlmadi (oʻzingiz oʻchiring): {target} ({e})")
                return False
            lines.append(f"Savatga oʻtkazildi (shu navbatda yaratilgan edi; joriy versiya Savatda): {target}")
            return True
        backup = turn_dir / "files" / entry["backup"]
        try:
            if kind == "dir":
                return self._restore_dir(backup, target, entry.get("links") or [], lines)
            if os.path.lexists(target):
                if target.is_file() and filecmp.cmp(target, backup, shallow=False):
                    lines.append(f"Fayl oʻzgarmagan: {target}")
                    return True
                if not self._bin_current(target, lines):
                    return False
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup, target, follow_symlinks=False)
        except OSError as e:
            lines.append(f"Tiklab boʻlmadi: {target} ({e})")
            return False
        lines.append(f"Fayl tiklandi: {target}")
        return True

    def _restore_link(self, target: Path, info: dict, lines: list[str]) -> bool:
        if _same_link(target, info):
            lines.append(f"Havola joyida: {target}")
            return True
        if os.path.lexists(target):
            if _is_link(target):
                try:
                    trash._remove_link(target)  # boshqa havola: faqat havolaning oʻzi, manzili tegilmaydi
                except OSError as e:
                    lines.append(f"Havolani tiklab boʻlmadi: {target} ({e})")
                    return False
            elif not self._bin_current(target, lines):
                return False
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            _make_link(target, info)
        except OSError as e:
            lines.append(f"Havolani tiklab boʻlmadi: {target} → {info['link_target']} ({e})")
            return False
        kind = "junction" if info.get("is_junction") else "symlink"
        lines.append(f"Havola qayta yaratildi ({kind}): {target} → {info['link_target']}")
        return True

    def _restore_dir(self, backup: Path, target: Path, links: list[dict], lines: list[str]) -> bool:
        ok = True
        if os.path.lexists(target) and not target.is_dir() and not self._bin_current(target, lines):
            return False
        target.mkdir(parents=True, exist_ok=True)
        real_t = Path(os.path.realpath(target))
        saved = dict(_walk(backup))
        link_rels = {Path(lk["rel"]) for lk in links}
        current = dict(_walk(target))

        def under(rel: Path) -> bool:
            return _inside(Path(os.path.realpath(target / rel)), real_t)

        # nusxadan keyin paydo boʻlgan yoki turi oʻzgargan narsalar — Savatga (eng yuqori daraja)
        extra: list[Path] = []
        for rel, kind in sorted(current.items()):
            if any(_inside(rel, e) for e in extra):
                continue
            if kind == "link":
                if rel not in link_rels:
                    lines.append(f"Havolaga tegilmadi (keyin yaratilgan): {target / rel}")
                continue
            if saved.get(rel) != kind:
                extra.append(rel)
        if extra:
            try:
                _bin([target / r for r in extra])
            except OSError as e:
                lines.append(f"Savatga oʻtkazib boʻlmadi: {', '.join(str(target / r) for r in extra)} ({e})")
                return False
            lines += [f"Savatga oʻtkazildi (keyin yaratilgan yoki oʻzgargan edi): {target / r}" for r in extra]

        for rel, kind in sorted(saved.items()):
            dest = target / rel
            ancestors = [*reversed(rel.parents)][1:]
            if (any(_is_link(target / a) for a in ancestors) or (os.path.lexists(dest) and _is_link(dest))
                    or not under(rel.parent)):
                lines.append(f"Tiklash rad etildi: {dest} — yoʻlda havola bor")
                ok = False
                continue
            if kind == "dir":
                dest.mkdir(exist_ok=True)
                continue
            if os.path.lexists(dest):
                if filecmp.cmp(dest, backup / rel, shallow=False):
                    continue
                if not self._bin_current(dest, lines):
                    ok = False
                    continue
            shutil.copy2(backup / rel, dest, follow_symlinks=False)
        for lk in links:
            dest = target / lk["rel"]
            if _same_link(dest, lk):
                continue
            if os.path.lexists(dest) or not under(Path(lk["rel"]).parent):
                lines.append(f"Havolani tiklab boʻlmadi (joy band yoki xavfli): {dest}")
                ok = False
                continue
            try:
                _make_link(dest, lk)
            except OSError as e:
                lines.append(f"Havolani tiklab boʻlmadi: {dest} ({e})")
                ok = False
        lines.append(f"Papka tiklandi: {target}")
        return ok

    # ---------- prune ----------

    def prune(self, max_bytes: int = MAX_BYTES, max_turns: int = MAX_TURNS) -> None:
        """Har sessiyada eng yangi max_turns navbat; jami hajm max_bytes dan oshsa eng eskilari oʻchadi
        (eng soʻnggi navbat oʻchirilmaydi). turns.json da yoʻq (yetim) papkalar ham tozalanadi.
        Oʻchmagan (qulflangan) papkaning yozuvi saqlanadi — keyingi safar yana urinadi."""
        with _LOCK:
            if not self.root.is_dir():
                return
            everything: list[tuple[str, dict]] = []
            for sess in self.root.iterdir():
                if not sess.is_dir():
                    continue
                try:
                    turns = self._turns(sess.name)
                except OSError:
                    continue  # vaqtinchalik xato: bu sessiya keyingi safar tozalanadi
                listed = {t["turn"] for t in turns}
                for d in sess.iterdir():
                    if d.is_dir() and d.name not in listed and not _rmtree(d):
                        _log(f"yetim papka oʻchmadi: {d}")
                cut = max(len(turns) - max(max_turns, 1), 0)  # eng soʻnggi navbat doim qoladi
                kept = [rec for rec in turns[:cut] if not _rmtree(sess / rec["turn"])] + turns[cut:]
                if not kept:
                    _rmtree(sess)
                    continue
                self._save_turns(sess.name, kept)
                everything += [(sess.name, rec) for rec in kept]
            everything.sort(key=lambda item: item[1]["ts"])
            total = sum(rec["bytes"] for _s, rec in everything)
            removed: dict[str, set[str]] = {}
            for sess, rec in everything[:-1]:
                if total <= max_bytes:
                    break
                if _rmtree(self._session(sess) / rec["turn"]):
                    total -= rec["bytes"]
                    removed.setdefault(sess, set()).add(rec["turn"])
            for sess, gone in removed.items():
                try:
                    self._save_turns(sess, [t for t in self._turns(sess) if t["turn"] not in gone])
                except OSError as e:
                    _log(f"turns.json yangilanmadi ({sess}): {e}")
