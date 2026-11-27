"""ZIP: yaratish va xavfsiz ochish (zip-slip, bomba, absolyut yoʻl himoyasi)."""

from __future__ import annotations

import zipfile
from pathlib import Path, PurePosixPath

from elnazariy.tools.paths import SECRET_NAMES, _inside, rel, resolve_path
from elnazariy.tools.registry import ToolResult, risky_entry, tool
from elnazariy.tools.trash import _is_link

MAX_ENTRIES = 10_000
MAX_TOTAL = 2 * 1024**3
MAX_RATIO = 100


@tool("zip_create", "ZIP yaratadi.", risk="write")
def zip_create(ctx, paths: list[str], out_path: str) -> ToolResult:
    out = resolve_path(out_path, ctx.workspace, write=True)
    srcs = [resolve_path(p, ctx.workspace, write=False) for p in paths]
    for s in srcs:
        if not s.exists():
            return ToolResult(False, f"Topilmadi: {s}")
    out.parent.mkdir(parents=True, exist_ok=True)
    n, skipped = 0, []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for s in srcs:
            files = [s] if s.is_file() else sorted(f for f in s.rglob("*") if f.is_file())
            for f in files:
                if f.resolve() == out.resolve():
                    continue
                try:  # har fayl qayta tekshiriladi: maxfiy kalit, symlink/junction chiqishi
                    ok = f.name.lower() not in SECRET_NAMES and not f.is_symlink()                         and resolve_path(str(f), ctx.workspace, write=False) == f.resolve()
                except PermissionError:
                    ok = False
                if not ok:
                    skipped.append(f.name)
                    continue
                z.write(f, f.relative_to(s.parent).as_posix())
                n += 1
    extra = f"; oʻtkazib yuborildi (maxfiy/ruxsatsiz): {', '.join(skipped[:10])}" if skipped else ""
    return ToolResult(True, f"ZIP yaratildi: {rel(out, ctx.workspace)} ({n} fayl){extra}")


def _risky_resolved(t: Path, base: Path) -> bool:
    """Aniqlangan nishon: ochish papkasiga nisbatan toʻliq tekshiruv; mutlaq yoʻlda faqat .git/__pycache__ qismlari
    (mutlaq yoʻldagi «C:» va 8.3 «VICTUS~1» kabi qismlar xavf emas)."""
    try:
        rest = t.relative_to(base)
    except ValueError:
        return True
    parts = [p.rstrip(". ").lower() for p in t.parts]
    return risky_entry(rest.as_posix()) or ".git" in parts or "__pycache__" in parts


def _through_link(base: Path, name: str) -> bool:
    """Mavjud oraliq komponent symlink/junction boʻlsa (yozuv boshqa joyga oʻtib ketadi)."""
    cur = base
    for part in PurePosixPath(name.replace("\\", "/")).parts:
        cur = cur / part
        if _is_link(cur):
            return True
    return False


def _bad_name(name: str) -> bool:
    if name.startswith(("/", "\\")) or (len(name) > 1 and name[1] == ":"):
        return True
    return ".." in PurePosixPath(name.replace("\\", "/")).parts


@tool("zip_extract", "ZIP ochadi.", risk="write")
def zip_extract(ctx, path: str, dest: str = ".") -> ToolResult:
    src = resolve_path(path, ctx.workspace, write=False)
    if not src.is_file():
        return ToolResult(False, f"ZIP topilmadi: {path}")
    base = resolve_path(dest, ctx.workspace, write=True)
    try:
        z = zipfile.ZipFile(src)
    except zipfile.BadZipFile:
        return ToolResult(False, f"{src.name} — buzuq yoki ZIP emas")
    with z:
        infos = z.infolist()
        if len(infos) > MAX_ENTRIES:
            return ToolResult(False, f"Arxivda juda koʻp yozuv ({len(infos)} > {MAX_ENTRIES}) — rad etildi")
        if sum(i.file_size for i in infos) > MAX_TOTAL:
            return ToolResult(False, "Ochilgan hajm 2 GB dan oshadi — rad etildi")
        targets = []
        for i in infos:
            if _bad_name(i.filename):
                return ToolResult(False, f"Xavfli yoʻl: {i.filename!r} — butun arxiv rad etildi")
            if risky_entry(i.filename):
                return ToolResult(False, f"Xavfli yozuv (.git, __pycache__ yoki kod fayli): {i.filename!r} — butun arxiv rad etildi")
            if not i.is_dir() and i.file_size / max(i.compress_size, 1) > MAX_RATIO:
                return ToolResult(False, f"Siqish nisbati shubhali (>{MAX_RATIO}): {i.filename!r} — ZIP-bomba, rad etildi")
            try:
                t = resolve_path(str(base / i.filename), ctx.workspace, write=True)
            except PermissionError:
                return ToolResult(False, f"Yozuv ruxsat etilgan joydan tashqarida: {i.filename!r} — arxiv rad etildi")
            if not _inside(t, base):
                return ToolResult(False, f"Yozuv papkadan tashqarida: {i.filename!r} — arxiv rad etildi")
            if _risky_resolved(t, base) or _through_link(base, i.filename):
                return ToolResult(False, f"Xavfli yoʻl (.git, __pycache__, kod fayli yoki havola orqali): "
                                         f"{i.filename!r} — butun arxiv rad etildi")
            targets.append((i, t))
        clash = [i.filename for i, t in targets if not i.is_dir() and t.exists()]
        if clash:
            return ToolResult(False, f"Mavjud fayllar bor, hech narsa yozilmadi: {', '.join(clash[:10])}")
        n = 0
        made_files: list = []
        made_dirs: list = []
        try:
            for i, t in targets:
                new = [p for p in (*t.parents, t) if _inside(p, base) and not p.exists()]
                if i.is_dir():
                    t.mkdir(parents=True, exist_ok=True)
                    made_dirs += new
                    continue
                t.parent.mkdir(parents=True, exist_ok=True)
                made_dirs += [p for p in new if p != t]
                with z.open(i) as fi, open(t, "xb") as fo:
                    made_files.append(t)
                    left = i.file_size + 1  # eʼlon qilingan hajmdan ortiq oqim — rad
                    while chunk := fi.read(1 << 20):
                        left -= len(chunk)
                        if left < 0:
                            raise ValueError(f"{i.filename!r} eʼlon qilingan hajmdan katta")
                        fo.write(chunk)
                n += 1
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as e:
            for f in made_files:
                f.unlink(missing_ok=True)
            for d in sorted(set(made_dirs), key=lambda p: len(p.parts), reverse=True):
                try:
                    d.rmdir()
                except OSError:
                    pass
            return ToolResult(False, f"Ochish muvaffaqiyatsiz, yozilganlar oʻchirildi: {e}")
    return ToolResult(True, f"{n} fayl ochildi: {rel(base, ctx.workspace)}")
