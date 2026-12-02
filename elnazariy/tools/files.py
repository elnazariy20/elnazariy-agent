"""Fayl va papka asboblari: o'qish, ro'yxat, qidirish, yozish, tahrirlash, papka yaratish."""

from __future__ import annotations

import fnmatch
import os
import re
import time
from pathlib import Path, PurePosixPath

from elnazariy.agent.discipline import (
    NO_DEPS,
    REWRITE_NOTE,
    file_key,
    is_code,
    missing_imports,
    mostly_rewritten,
)
from elnazariy.tools.paths import SECRET_NAMES, rel, resolve_path
from elnazariy.tools.registry import ToolResult, tool

IGNORED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".superpowers",
                ".elnazariy_cache"}
MAX_RESULTS = 200
# glob ichiga kirmaydigan ulkan tizim papkalari (foydalanuvchi hujjatlari bu yerda bo'lmaydi)
SYSTEM_DIRS = {"AppData", "Application Data", "Local Settings", "$Recycle.Bin", "System Volume Information",
               "Windows", "Program Files", "Program Files (x86)", "ProgramData"}
GLOB_SECONDS = 15
BINARY_HINTS = {
    ".docx": "word_write", ".doc": "word_write",
    ".xlsx": "excel_write yoki data_export", ".xlsm": "excel_write", ".xls": "excel_write",
    **{ext: "run_python (masalan matplotlib/PIL bilan)" for ext in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".pdf", ".pptx", ".zip")},
}
LINE_CUT = 500  # bitta qator modelga 500 belgidan oshmasin
TABLE_EXT = {".csv", ".tsv"}
READ_REDIRECT = {
    ".pdf": "pdf_read", ".docx": "word_read", ".xlsx": "excel_read yoki data_profile",
    **{e: "view_image" for e in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")},
}
TABLE_SAMPLE = 20


def _is_binary(path: Path) -> bool:
    with open(path, "rb") as f:
        return b"\x00" in f.read(8192)


def detect_encoding(path: Path) -> str:
    """UTF-8 (BOM bilan ham) yoki eski Windows kirill (cp1251)."""
    with open(path, "rb") as f:
        head = f.read(65536)
    try:
        head.decode("utf-8")
        return "utf-8-sig"
    except UnicodeDecodeError as e:
        # 64 KB chegarasida kesilgan ko'p baytli belgi — bu UTF-8 xatosi emas
        if e.start >= len(head) - 3:
            return "utf-8-sig"
        return "cp1251"


def read_text(path: Path) -> str:
    return path.read_text(encoding=detect_encoding(path), errors="replace")


def _walk(root: Path):
    """IGNORED_DIRS ni o'tkazib yuboradigan rekursiv aylanish."""
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            entries = sorted(d.iterdir(), key=lambda p: p.name.lower())
        except (PermissionError, OSError):
            continue
        for e in entries:
            if e.is_dir():
                if e.name not in IGNORED_DIRS:
                    stack.append(e)
            elif e.name.lower() not in SECRET_NAMES:  # maxfiy kalitlar grep/skaner/indeksga tushmaydi
                yield e


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


@tool(
    "read_file",
    "Matnli faylni qator raqamlari bilan oʻqiydi (UTF-8 va eski kirill cp1251). Katta faylni offset/limit bilan qismlab oʻqi. "
    "Word/Excel uchun word_read/excel_read, katta jadval uchun data_profile ishlat.",
    risk="read",
    params={"path": "fayl yoʻli (workspace ga nisbiy)", "offset": "boshlanish qatori (1 dan)", "limit": "nechta qator"},
)
def read_file(ctx, path: str, offset: int = 1, limit: int = 400) -> ToolResult:
    p = resolve_path(path, ctx.workspace, write=False)
    if p.is_dir():
        return ToolResult(False, f"Bu papka: {path}. Ichini koʻrish uchun list_dir ishlat.")
    if not p.exists():
        return ToolResult(False, f"Fayl topilmadi: {path}")
    redirect = READ_REDIRECT.get(p.suffix.lower())
    if redirect:
        return ToolResult(False, f"{p.name} uchun read_file emas, {redirect} ishlat.")
    if _is_binary(p):
        return ToolResult(False, f"{path} — binar fayl ({_size(p.stat().st_size)}), matn sifatida oʻqib boʻlmaydi.")
    offset = max(1, offset)
    limit = max(1, min(limit, 2000))
    if p.suffix.lower() in TABLE_EXT and offset == 1:
        # katta jadvalni modelga to'liq bermaymiz — kichik model kontekst to'lib adashadi (eval topilmasi)
        with open(p, encoding=detect_encoding(p), errors="replace") as f:
            head = [line.rstrip("\n") for _, line in zip(range(TABLE_SAMPLE + 1), f)]
            total = len(head) + sum(1 for _ in f)
        if total > TABLE_SAMPLE:
            body = "\n".join(f"{i:>6}→{line[:LINE_CUT]}" for i, line in enumerate(head[:TABLE_SAMPLE], start=1))
            return ToolResult(True, (
                f"{rel(p, ctx.workspace)} — jadval fayli, jami {total} qator. Faqat namuna (birinchi {TABLE_SAMPLE}):\n"
                f"{body}\n\nBu faylni oʻqib oʻtirma: tuzilishi uchun data_profile, hisob uchun data_query (SQL) ishlat. "
                "Aniq qatorlar kerak boʻlsa read_file offset bilan."
            ))
    out, total = [], 0
    with open(p, encoding=detect_encoding(p), errors="replace", newline=None) as f:
        for total, line in enumerate(f, start=1):
            if offset <= total < offset + limit:
                line = line.rstrip("\n")
                if len(line) > LINE_CUT:
                    line = line[:LINE_CUT] + "…"
                out.append(f"{total:>6}→{line}")
    shown_end = min(total, offset + limit - 1)
    _mark_seen(ctx, p)
    header = f"{rel(p, ctx.workspace)} — jami {total} qator"
    if total and (offset > 1 or shown_end < total):
        header += f" (koʻrsatilgan: {offset}-{shown_end})"
    return ToolResult(True, header + "\n" + "\n".join(out))


@tool(
    "list_dir",
    "Papka ichidagi fayl va papkalarni daraxt koʻrinishida, hajmi bilan koʻrsatadi.",
    risk="read",
    params={"path": "papka yoʻli", "depth": "necha daraja chuqurlikkacha (1-4)"},
)
def list_dir(ctx, path: str = ".", depth: int = 1) -> ToolResult:
    root = resolve_path(path, ctx.workspace, write=False)
    if not root.is_dir():
        return ToolResult(False, f"Papka topilmadi: {path}")
    depth = max(1, min(depth, 4))
    lines, count = [f"{root}"], 0

    def walk(d: Path, level: int, prefix: str):
        nonlocal count
        try:
            entries = sorted(d.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except (PermissionError, OSError):
            lines.append(prefix + "[ruxsat yoʻq]")
            return
        for e in entries:
            if count >= 500:
                lines.append(prefix + "…[koʻp, chuqurlikni kamaytir]")
                return
            count += 1
            if e.is_dir():
                if e.name in IGNORED_DIRS:
                    continue
                lines.append(f"{prefix}{e.name}/")
                if level < depth:
                    walk(e, level + 1, prefix + "  ")
            else:
                try:
                    size = _size(e.stat().st_size)
                except OSError:
                    size = "?"
                lines.append(f"{prefix}{e.name}  ({size})")

    walk(root, 1, "  ")
    return ToolResult(True, "\n".join(lines))


@tool(
    "glob",
    "Fayllarni shablon boʻyicha topadi, masalan **/*.py yoki docs/*.md. Yangilari birinchi.",
    risk="read",
    params={"pattern": "glob shabloni", "path": "qayerdan qidirish"},
)
def glob(ctx, pattern: str, path: str = ".") -> ToolResult:
    root = resolve_path(path, ctx.workspace, write=False)
    pattern = pattern.replace("\\", "/").lstrip("/")
    # "**" bo'lmasa chuqurlik shablon qismlari bilan cheklanadi (ichkariga keraksiz kirmaslik)
    max_depth = None if "**" in pattern else pattern.count("/")
    want_hidden = pattern.startswith(".") or "/." in pattern  # ".github/*.yml" kabi aniq so'rov
    found, cut = [], False
    deadline = time.monotonic() + GLOB_SECONDS
    for dirpath, dirnames, filenames in os.walk(root):
        d = Path(dirpath)
        depth = len(d.relative_to(root).parts)
        # tizim/yashirin papkalarga kirmaymiz: AppData da yuz minglab fayl — "**/*.xlsx" uy papkasida osilib qolardi
        dirnames[:] = [n for n in dirnames if not _skip_dir(n, want_hidden) and (max_depth is None or depth < max_depth)]
        for name in filenames:
            if name.lower() in SECRET_NAMES:
                continue
            if PurePosixPath((d / name).relative_to(root).as_posix()).full_match(pattern):
                found.append(d / name)
        if time.monotonic() > deadline:
            cut = True
            break
    note = f"\n[{GLOB_SECONDS} s da toʻxtatildi — papka juda katta, aniqroq papka ber]" if cut else ""
    if not found:
        return ToolResult(True, "Hech narsa topilmadi." + note)
    found.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    shown = [rel(f, ctx.workspace) for f in found[:MAX_RESULTS]]
    tail = f"\n…va yana {len(found) - MAX_RESULTS} ta" if len(found) > MAX_RESULTS else ""
    return ToolResult(True, f"{len(found)} ta fayl:\n" + "\n".join(shown) + tail + note)


def _skip_dir(name: str, want_hidden: bool = False) -> bool:
    return name in IGNORED_DIRS or name in SYSTEM_DIRS or (name.startswith(".") and not want_hidden)


@tool(
    "grep",
    "Fayllar ichidan regex boʻyicha qidiradi. Natija: fayl:qator: matn.",
    risk="read",
    params={
        "pattern": "Python regex",
        "path": "papka yoki fayl",
        "glob": "fayl nomi filtri, masalan *.py",
        "ignore_case": "katta-kichik harfni farqlamaslik",
        "context": "topilgan qatordan oldin/keyin nechta qator",
    },
)
def grep(ctx, pattern: str, path: str = ".", glob: str = "*", ignore_case: bool = False, context: int = 0) -> ToolResult:
    try:
        rx = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
    except re.error as e:
        return ToolResult(False, f"Notoʻgʻri regex: {e}")
    root = resolve_path(path, ctx.workspace, write=False)
    targets = [root] if root.is_file() else _walk(root)
    context = max(0, min(context, 5))
    out, hits = [], 0
    for f in targets:
        if not fnmatch.fnmatch(f.name, glob):
            continue
        try:
            if f.stat().st_size > 20_000_000 or _is_binary(f):
                continue
            lines = read_text(f).splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines):
            if rx.search(line):
                hits += 1
                if hits > MAX_RESULTS:
                    break
                name = rel(f, ctx.workspace)
                for j in range(max(0, i - context), i):
                    out.append(f"{name}-{j + 1}- {lines[j][:LINE_CUT]}")
                out.append(f"{name}:{i + 1}: {line[:LINE_CUT]}")
                for j in range(i + 1, min(len(lines), i + 1 + context)):
                    out.append(f"{name}-{j + 1}- {lines[j][:LINE_CUT]}")
        if hits > MAX_RESULTS:
            out.append(f"…{MAX_RESULTS} tadan koʻp natija, qidiruvni aniqroq qil")
            break
    return ToolResult(True, "\n".join(out) if out else "Hech narsa topilmadi.")


@tool(
    "write_file",
    "Faylni toʻliq yozadi (yangi yaratadi yoki ustidan yozadi). Kerakli papkalarni oʻzi yaratadi. "
    "Mavjud faylni qisman oʻzgartirish uchun edit_file ishlat.",
    risk="write",
    params={"path": "fayl yoʻli", "content": "faylning toʻliq matni"},
)
def write_file(ctx, path: str, content: str) -> ToolResult:
    p = resolve_path(path, ctx.workspace, write=True)
    hint = BINARY_HINTS.get(p.suffix.lower())
    if hint:  # eval: model .docx ni oddiy matn qilib yozib, faylni buzdi
        return ToolResult(False, f"{p.suffix} — binar format, write_file bilan yozib boʻlmaydi. {hint} ishlat.")
    if p.is_dir():
        return ToolResult(False, f"Bu papka: {path}")
    existed = p.exists()
    seen = getattr(ctx, "seen", None)
    if existed and seen is not None and file_key(p) not in seen:
        # eval kod_cli: model foydalanuvchining matn.txt faylini oʻqimasdan oʻz matni bilan almashtirdi
        return ToolResult(False, (
            f"{p.name} allaqachon mavjud va bu suhbatda oʻqilmagan — ustidan yozilmadi. Avval read_file bilan oʻqi; "
            "qisman oʻzgartirish uchun edit_file ishlat. Foydalanuvchi faylini oʻz sinov matning bilan almashtirma — "
            "sinov uchun yangi fayl yarat."))
    old = ""
    if existed and is_code(p):
        try:
            old = read_text(p)
        except OSError:
            old = ""
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8", newline="")
    _mark_seen(ctx, p)
    name = rel(p, ctx.workspace)
    n = content.count("\n") + (0 if content.endswith("\n") or not content else 1)
    note = REWRITE_NOTE if old and mostly_rewritten(old, content) else ""
    note += _deps_note(p, content, ctx.workspace)
    return ToolResult(True, f"{'Yangilandi' if existed else 'Yaratildi'}: {name} ({n} qator){note}", files=[name])


def _mark_seen(ctx, p: Path) -> None:
    seen = getattr(ctx, "seen", None)
    if seen is not None:
        seen.add(file_key(p))


def _deps_note(p: Path, content: str, workspace) -> str:
    if p.suffix.lower() != ".py":
        return ""
    mods = missing_imports(content, Path(workspace))
    return NO_DEPS.format(mods=", ".join(mods)) if mods else ""


@tool(
    "edit_file",
    "Fayldagi aniq matn boʻlagini almashtiradi. old faylda aynan bir marta uchrashi kerak "
    "(yoki replace_all=true). Avval read_file bilan oʻqi va old ni aynan koʻchir.",
    risk="write",
    params={"path": "fayl yoʻli", "old": "almashtiriladigan aniq matn", "new": "yangi matn", "replace_all": "hammasini almashtirish"},
)
def edit_file(ctx, path: str, old: str, new: str, replace_all: bool = False) -> ToolResult:
    p = resolve_path(path, ctx.workspace, write=True)
    if not p.is_file():
        return ToolResult(False, f"Fayl topilmadi: {path}")
    if old == "":
        return ToolResult(False, "old boʻsh boʻlishi mumkin emas")
    enc = detect_encoding(p)
    raw = p.read_bytes().decode(enc, errors="replace")
    crlf = "\r\n" in raw
    text = raw.replace("\r\n", "\n")
    old_n, new_n = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
    count = text.count(old_n)
    if count == 0:
        return ToolResult(False, f"old matni {path} ichida topilmadi. Faylni read_file bilan qayta oʻqib, aniq koʻchir.")
    if count > 1 and not replace_all:
        return ToolResult(False, f"old matni {count} marta uchradi. Koʻproq kontekst qoʻsh yoki replace_all=true ber.")
    text = text.replace(old_n, new_n)
    if crlf:
        text = text.replace("\n", "\r\n")
    note = ""
    if enc == "cp1251":
        try:
            data = text.encode("cp1251")
        except UnicodeEncodeError:
            # yangi matnda cp1251 da yo'q belgilar (oʻ, gʻ, emoji) — yo'qotmaslik uchun UTF-8 ga o'tamiz
            data, note = text.encode("utf-8"), " — fayl cp1251 dan UTF-8 ga oʻtkazildi"
    else:
        data = text.encode("utf-8")
    p.write_bytes(data)
    _mark_seen(ctx, p)
    name = rel(p, ctx.workspace)
    note += _deps_note(p, text, ctx.workspace)
    return ToolResult(True, f"Tahrirlandi: {name} ({count} joy){note}", files=[name])


_FILE_EXT = {".py", ".txt", ".md", ".json", ".csv", ".xlsx", ".xls", ".docx", ".doc", ".pptx", ".pdf", ".js",
             ".ts", ".html", ".css", ".yaml", ".yml", ".toml", ".ini", ".bat", ".ps1", ".sh", ".log", ".xml",
             ".sql", ".cfg", ".png", ".jpg", ".jpeg", ".zip", ".exe", ".cmd"}


@tool(
    "make_dir",
    "Yangi papka yaratadi (ichma-ich papkalar bilan).",
    risk="write",
    params={"path": "papka yoʻli, masalan hisobotlar/2026"},
)
def make_dir(ctx, path: str) -> ToolResult:
    p = resolve_path(path, ctx.workspace, write=True)
    if p.exists() and not p.is_dir():
        return ToolResult(False, f"Bu nomda fayl bor: {path}")
    if not p.exists() and p.suffix.lower() in _FILE_EXT:
        return ToolResult(False, f"«{p.name}» fayl nomiga oʻxshaydi — papka emas. "
                                 "Fayl yaratish uchun write_file ishlat.")
    existed = p.is_dir()
    p.mkdir(parents=True, exist_ok=True)
    name = rel(p, ctx.workspace)
    return ToolResult(True, f"{'Allaqachon bor' if existed else 'Yaratildi'}: {name}/", files=[name])


def _move_targets(kw: dict) -> list[str]:
    """undo uchun: manzildagi yangi fayllar ham checkpointga tushsin (undo ularni olib tashlaydi)."""
    src = kw.get("paths") or []
    src = [src] if isinstance(src, str) else list(src)
    dest = str(kw.get("dest") or "")
    return [os.path.join(dest, Path(str(s)).name) for s in src if dest]


@tool(
    "move_path",
    "Fayllarni papkaga koʻchiradi (asli oʻchadi, nusxa emas).",
    risk="write",
    params={"paths": "fayllar", "dest": "papka"},
    targets=_move_targets,
)
def move_path(ctx, paths: list[str], dest: str) -> ToolResult:
    import shutil

    from elnazariy.tools.trash import _is_link

    if isinstance(paths, str):
        paths = [paths]
    if not paths:
        return ToolResult(False, "Yoʻllar koʻrsatilmagan")
    d = resolve_path(dest, ctx.workspace, write=True)
    if d.exists() and not d.is_dir():
        return ToolResult(False, f"Manzil papka emas: {dest}")
    plan: list[tuple[Path, Path]] = []
    for raw in paths:
        s = resolve_path(raw, ctx.workspace, write=True)
        if not s.exists():
            return ToolResult(False, f"Topilmadi: {raw}. Hech narsa koʻchirilmadi.")
        if s.is_dir():
            return ToolResult(False, f"{raw} — papka; move_path faqat fayllarni koʻchiradi "
                                     "(papka uchun run_command Move-Item). Hech narsa koʻchirilmadi.")
        t = d / s.name
        if _is_link(s) or (os.path.lexists(d) and _is_link(d)):
            return ToolResult(False, f"{raw}: havola (symlink/junction) koʻchirilmaydi. Hech narsa koʻchirilmadi.")
        if s.resolve() == t.resolve():
            return ToolResult(False, f"{raw} allaqachon {dest} ichida.")
        if os.path.lexists(t) or any(t == x for _, x in plan):
            return ToolResult(False, f"Manzilda {s.name} allaqachon bor. Hech narsa koʻchirilmadi.")
        if resolve_path(str(t), ctx.workspace, write=True) != t:
            return ToolResult(False, f"{dest}: manzil yoʻli ruxsat etilmagan. Hech narsa koʻchirilmadi.")
        plan.append((s, t))
    d.mkdir(parents=True, exist_ok=True)
    done = []
    for s, t in plan:
        shutil.move(str(s), str(t))
        done.append(rel(t, ctx.workspace))
    left = [rel(s, ctx.workspace) for s, _ in plan if s.exists()]
    msg = f"Koʻchirildi ({len(done)}): " + ", ".join(done) + f" → {rel(d, ctx.workspace)}/"
    if left:
        return ToolResult(False, msg + "; asl joyda qoldi: " + ", ".join(left), files=done)
    return ToolResult(True, msg + " (asl joyda qolmadi)", files=done)
