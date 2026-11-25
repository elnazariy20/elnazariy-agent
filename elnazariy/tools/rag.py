"""Lokal hujjat qidiruvi (RAG): papka fayllarini bo'laklab, Ollama embedding bilan indekslaydi
va ma'no bo'yicha qidiradi. Internetsiz. Indeks ~/.elnazariy/index/<papka-hash>/ da, o'zgargan fayllar
bo'yicha yangilanadi."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from elnazariy.tools.files import _is_binary, _walk, read_text
from elnazariy.tools.paths import rel, resolve_path
from elnazariy.tools.registry import ToolResult, tool

TEXT_EXT = {".py", ".md", ".txt", ".rst", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".js", ".ts",
            ".tsx", ".jsx", ".html", ".css", ".sql", ".csv", ".ps1", ".bat", ".java", ".c", ".cpp", ".h", ".cs",
            ".go", ".rs", ".php", ".rb", ".kt", ".swift", ".docx", ".xlsx", ".pdf"}
MAX_FILE = 5_000_000
CHUNK = 800
BATCH = 32


def get_embedder(settings):
    from elnazariy.llm.ollama import OllamaClient

    return OllamaClient(settings).embed


def chunk_text(text: str, size: int = CHUNK) -> list[tuple[int, str]]:
    """(boshlanish qatori, matn) bo'laklari; qator chegaralarida bo'linadi."""
    chunks, buf, start = [], [], 1
    length = 0
    for i, line in enumerate(text.splitlines(), start=1):
        line = line[:size]
        if buf and length + len(line) + 1 > size:
            chunks.append((start, "\n".join(buf)))
            buf, length, start = [], 0, i
        buf.append(line)
        length += len(line) + 1
    if buf and "".join(buf).strip():
        chunks.append((start, "\n".join(buf)))
    return chunks


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        from elnazariy.tools.pdf import extract_pdf_text

        _, pages = extract_pdf_text(path)
        return "\n".join(f"[{n}-sahifa] {t}" for n, t in pages if t)
    if ext == ".docx":
        from elnazariy.tools.office import _read_docx

        return _read_docx(path)
    if ext == ".xlsx":
        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        lines = []
        for sh in wb.worksheets:
            for row in sh.iter_rows(max_row=2000, values_only=True):
                cells = [str(c) for c in row if c is not None]
                if cells:
                    lines.append(f"[{sh.title}] " + " | ".join(cells))
        return "\n".join(lines)
    return read_text(path)


def _index_dir(settings, root: Path) -> Path:
    h = hashlib.sha1(str(root.resolve()).lower().encode()).hexdigest()[:16]
    return settings.home / "index" / h


def _load(d: Path) -> tuple[dict, np.ndarray]:
    meta_f, vec_f = d / "meta.json", d / "vectors.npy"
    if meta_f.is_file() and vec_f.is_file():
        try:
            return json.loads(meta_f.read_text(encoding="utf-8")), np.load(vec_f)
        except (ValueError, OSError):
            pass
    return {"files": {}, "chunks": []}, np.zeros((0, 0), dtype=np.float32)


def _save(d: Path, meta: dict, vecs: np.ndarray) -> None:
    d.mkdir(parents=True, exist_ok=True)
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    np.save(d / "vectors.npy", vecs)


async def build_index(ctx, root: Path) -> tuple[int, int, int]:
    """(fayllar soni, yangilangan fayllar, bo'laklar soni)."""
    d = _index_dir(ctx.settings, root)
    meta, vecs = _load(d)
    current: dict[str, float] = {}
    for f in _walk(root):
        if f.suffix.lower() not in TEXT_EXT:
            continue
        try:
            st = f.stat()
            if st.st_size > MAX_FILE or (f.suffix.lower() not in (".docx", ".xlsx", ".pdf") and _is_binary(f)):
                continue
        except OSError:
            continue
        current[f.relative_to(root).as_posix()] = st.st_mtime

    old_files = meta.get("files", {})
    keep_idx = [i for i, c in enumerate(meta["chunks"]) if old_files.get(c["file"]) == current.get(c["file"])]
    changed = [name for name, mt in current.items() if old_files.get(name) != mt]

    new_chunks = []
    for name in changed:
        try:
            text = extract_text(root / name)
        except Exception:  # noqa: BLE001 — buzuq fayl indeksni to'xtatmasin
            continue
        new_chunks += [{"file": name, "line": line, "text": t} for line, t in chunk_text(text)]

    embed = get_embedder(ctx.settings)
    new_vecs = []
    for i in range(0, len(new_chunks), BATCH):
        batch = new_chunks[i:i + BATCH]
        new_vecs += await embed([f"{c['file']}\n{c['text']}" for c in batch])

    kept = vecs[keep_idx] if len(keep_idx) and vecs.size else None
    parts = [p for p in (kept, np.asarray(new_vecs, dtype=np.float32) if new_vecs else None) if p is not None]
    all_vecs = np.vstack(parts) if parts else np.zeros((0, 0), dtype=np.float32)
    meta = {"root": str(root), "files": current, "chunks": [meta["chunks"][i] for i in keep_idx] + new_chunks}
    _save(d, meta, all_vecs)
    return len(current), len(changed), len(meta["chunks"])


def _fail(e: Exception) -> ToolResult:
    from elnazariy.llm.ollama import OllamaUnavailable

    if isinstance(e, (OllamaUnavailable, PermissionError)):
        return ToolResult(False, str(e))
    raise e


@tool(
    "index_folder",
    "Papkadagi matnli fayllarni (kod, md, txt, docx, xlsx…) maʼno boʻyicha qidirish uchun indekslaydi. "
    "Faqat oʻzgargan fayllar qayta ishlanadi. Keyin search_docs ishlat.",
    risk="read",
    params={"path": "papka (standart: joriy)"},
)
async def index_folder(ctx, path: str = ".") -> ToolResult:
    try:
        root = resolve_path(path, ctx.workspace, write=False)
        files, changed, chunks = await build_index(ctx, root)
    except Exception as e:  # noqa: BLE001
        return _fail(e)
    return ToolResult(True, f"Indekslandi: {files} ta fayl, {changed} ta yangilandi, {chunks} ta boʻlak — {rel(root, ctx.workspace)}")


@tool(
    "search_docs",
    "Papka fayllaridan MAʼNO boʻyicha qidiradi (soʻz aynan mos kelmasa ham). Natija: fayl:qator (oʻxshashlik) — parcha. "
    "Aniq soʻz/regex uchun grep afzal. Indeks yoʻq boʻlsa avtomatik yaratiladi.",
    risk="read",
    params={"query": "nima qidirilmoqda (tabiiy tilda)", "k": "nechta natija", "path": "papka"},
)
async def search_docs(ctx, query: str, k: int = 8, path: str = ".") -> ToolResult:
    try:
        root = resolve_path(path, ctx.workspace, write=False)
        d = _index_dir(ctx.settings, root)
        meta, vecs = _load(d)
        if not meta["chunks"]:
            await build_index(ctx, root)
            meta, vecs = _load(d)
        if not meta["chunks"]:
            return ToolResult(True, "Indeksda matnli fayl yoʻq.")
        q = np.asarray((await get_embedder(ctx.settings)([query]))[0], dtype=np.float32)
    except Exception as e:  # noqa: BLE001
        return _fail(e)
    norms = np.linalg.norm(vecs, axis=1) * (np.linalg.norm(q) or 1.0)
    scores = (vecs @ q) / np.where(norms == 0, 1.0, norms)
    order = np.argsort(-scores)[: max(1, min(k, 30))]
    lines = [f"{len(order)} ta natija:"]
    for i in order:
        c = meta["chunks"][int(i)]
        snippet = " ".join(c["text"].split())[:300]
        lines.append(f"{c['file']}:{c['line']} ({scores[int(i)]:.2f}) — {snippet}")
    return ToolResult(True, "\n".join(lines))
