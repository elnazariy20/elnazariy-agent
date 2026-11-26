"""ZIP: yaratish va xavfsiz ochish (zip-slip, bomba, absolyut yoʻl himoyasi)."""

from __future__ import annotations

import zipfile
from pathlib import PurePosixPath

from elnazariy.tools.paths import _inside, rel, resolve_path
from elnazariy.tools.registry import ToolResult, tool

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
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for s in srcs:
            files = [s] if s.is_file() else sorted(f for f in s.rglob("*") if f.is_file())
            for f in files:
                if f.resolve() == out.resolve():
                    continue
                z.write(f, f.relative_to(s.parent).as_posix())
                n += 1
    return ToolResult(True, f"ZIP yaratildi: {rel(out, ctx.workspace)} ({n} fayl)")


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
            if not i.is_dir() and i.file_size / max(i.compress_size, 1) > MAX_RATIO:
                return ToolResult(False, f"Siqish nisbati shubhali (>{MAX_RATIO}): {i.filename!r} — ZIP-bomba, rad etildi")
            try:
                t = resolve_path(str(base / i.filename), ctx.workspace, write=True)
            except PermissionError:
                return ToolResult(False, f"Yozuv ruxsat etilgan joydan tashqarida: {i.filename!r} — arxiv rad etildi")
            if not _inside(t, base):
                return ToolResult(False, f"Yozuv papkadan tashqarida: {i.filename!r} — arxiv rad etildi")
            targets.append((i, t))
        n = 0
        for i, t in targets:
            if i.is_dir():
                t.mkdir(parents=True, exist_ok=True)
                continue
            t.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as fi, open(t, "wb") as fo:
                left = i.file_size + 1  # eʼlon qilingan hajmdan ortiq oqim — rad
                while chunk := fi.read(1 << 20):
                    left -= len(chunk)
                    if left < 0:
                        return ToolResult(False, f"{i.filename!r} eʼlon qilingan hajmdan katta — toʻxtatildi")
                    fo.write(chunk)
            n += 1
    return ToolResult(True, f"{n} fayl ochildi: {rel(base, ctx.workspace)}")
