"""run_python: model yozgan Python kodini alohida jarayonda, workspace ichida bajaradi."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from elnazariy.tools.files import IGNORED_DIRS
from elnazariy.tools.registry import ToolResult, tool
from elnazariy.tools.shell import format_output, run_process

MAX_TIMEOUT = 1800
SNAPSHOT_LIMIT = 20000


def snapshot(root: Path) -> dict[str, tuple[int, int]]:
    """Workspace fayllari: nisbiy yo'l -> (mtime_ns, hajm). Katta papkalarda chegaralangan."""
    out: dict[str, tuple[int, int]] = {}
    stack = [root]
    while stack and len(out) < SNAPSHOT_LIMIT:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        if e.name not in IGNORED_DIRS:
                            stack.append(Path(e.path))
                    elif e.is_file(follow_symlinks=False):
                        st = e.stat()
                        out[Path(e.path).relative_to(root).as_posix()] = (st.st_mtime_ns, st.st_size)
        except OSError:
            continue
    return out


def changed_files(before: dict, after: dict) -> list[str]:
    return sorted(k for k, v in after.items() if before.get(k) != v)


@tool(
    "run_python",
    "Python kodini bajaradi (joriy papkada). Mavjud: pandas, numpy, sympy, duckdb, openpyxl, python-docx, "
    "matplotlib (grafikni plt.savefig('nom.png') bilan saqla). Murakkab hisob, maʼlumotni qayta ishlash, "
    "grafik, fayllarni ommaviy oʻzgartirish uchun ishlat. Natijani print() bilan chiqar.",
    risk="exec",
    params={"code": "toʻliq Python kodi", "timeout": "soniyalarda (standart 300)"},
)
async def run_python(ctx, code: str, timeout: int | None = None) -> ToolResult:
    t = min(max(1, timeout or ctx.settings.python_timeout), MAX_TIMEOUT)
    ws = Path(ctx.workspace)
    before = snapshot(ws)
    fd, script = tempfile.mkstemp(prefix="elnazariy_", suffix=".py")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(code)  # prelud qo'shilmaydi — xato qator raqamlari aniq qoladi (Agg: MPLBACKEND)
        code_rc, out, err = await run_process([sys.executable, "-X", "utf8", script], ws, t)
    finally:
        try:
            os.unlink(script)
        except OSError:
            pass
    # traceback'dagi vaqtinchalik fayl nomini tushunarli qilish
    err = err.replace(script, "<kod>")
    result = format_output(code_rc, out, err, t)
    files = changed_files(before, snapshot(ws))
    if files:
        result.output += "\nYaratilgan/oʻzgargan fayllar: " + ", ".join(files)
        result.files = files
    return result
