"""Git asboblari: holat, farq, tarix — o'qish; commit va faylni qaytarish — ruxsat bilan.
Buyruqlar shell'siz (argumentlar ro'yxati) ishga tushadi: commit xabari ichidagi matn buyruq bo'lib bajarilmaydi."""

from __future__ import annotations

import subprocess

from elnazariy.tools.paths import rel, resolve_path
from elnazariy.tools.registry import ToolResult, tool

GIT_TIMEOUT = 60
DIFF_CUT = 7000


def _git(ws, *args: str) -> tuple[int, str]:
    try:
        r = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=str(ws), capture_output=True,
                           timeout=GIT_TIMEOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except FileNotFoundError:
        return 127, "git oʻrnatilmagan (https://git-scm.com)"
    except subprocess.TimeoutExpired:
        return 124, "git javob bermadi (vaqt tugadi)"
    out = (r.stdout + r.stderr).decode("utf-8", "replace").strip()
    return r.returncode, out


def _repo_check(ws) -> ToolResult | None:
    code, _ = _git(ws, "rev-parse", "--is-inside-work-tree")
    if code != 0:
        return ToolResult(False, "Bu papka git repo emas. Boshlash uchun: run_command('git init') (ruxsat bilan).")
    return None


@tool("git_status", "Git holati: joriy branch, oʻzgargan / yangi / oʻchirilgan fayllar.", risk="read")
def git_status(ctx) -> ToolResult:
    bad = _repo_check(ctx.workspace)
    if bad:
        return bad
    code, out = _git(ctx.workspace, "status", "--short", "--branch")
    return ToolResult(code == 0, out or "Toza: oʻzgarish yoʻq.")


@tool(
    "git_diff",
    "Fayllardagi oʻzgarishlar (oxirgi commit bilan farq). Faylni tahrirlagandan keyin nima oʻzgarganini tekshirish uchun.",
    risk="read",
    params={"path": "faqat shu fayl (ixtiyoriy)", "staged": "commit uchun tayyorlangan oʻzgarishlar"},
)
def git_diff(ctx, path: str | None = None, staged: bool = False) -> ToolResult:
    bad = _repo_check(ctx.workspace)
    if bad:
        return bad
    args = ["diff", "--stat", "--patch"] + (["--cached"] if staged else [])
    if path:
        args += ["--", rel(resolve_path(path, ctx.workspace, write=False), ctx.workspace)]
    code, out = _git(ctx.workspace, *args)
    if len(out) > DIFF_CUT:
        out = out[:DIFF_CUT] + f"\n…[farq qisqartirildi, jami {len(out)} belgi — path bilan bitta faylni koʻr]"
    return ToolResult(code == 0, out or "Farq yoʻq.")


@tool("git_log", "Oxirgi commitlar tarixi (qisqa).", risk="read", params={"n": "nechta commit"})
def git_log(ctx, n: int = 10) -> ToolResult:
    bad = _repo_check(ctx.workspace)
    if bad:
        return bad
    code, out = _git(ctx.workspace, "log", f"-{max(1, min(n, 50))}", "--format=%h %ad %s", "--date=short")
    return ToolResult(code == 0, out or "Commit yoʻq.")


@tool(
    "git_commit",
    "Oʻzgarishlarni git commit qiladi (files berilmasa — hammasi). Foydalanuvchi soʻraganda yoki katta ishni "
    "saqlash uchun ishlat. Xabar qisqa va aniq, oʻzbekcha.",
    risk="write",
    params={"message": "commit xabari", "files": "faqat shu fayllar (ixtiyoriy)"},
)
def git_commit(ctx, message: str, files: list[str] | None = None) -> ToolResult:
    bad = _repo_check(ctx.workspace)
    if bad:
        return bad
    if not message.strip():
        return ToolResult(False, "Commit xabari boʻsh boʻlmasin")
    if files:
        paths = [rel(resolve_path(f, ctx.workspace, write=True), ctx.workspace) for f in files]
        code, out = _git(ctx.workspace, "add", "--", *paths)
    else:
        code, out = _git(ctx.workspace, "add", "-A")
    if code != 0:
        return ToolResult(False, f"git add xatosi: {out}")
    code, out = _git(ctx.workspace, "diff", "--cached", "--quiet")
    if code == 0:
        return ToolResult(False, "Commit qilinadigan oʻzgarish yoʻq.")
    code, out = _git(ctx.workspace, "commit", "-m", message.strip())
    if code != 0:
        return ToolResult(False, f"git commit xatosi: {out}")
    _, head = _git(ctx.workspace, "log", "-1", "--format=%h %s")
    return ToolResult(True, f"Commit qilindi: {head}")


@tool(
    "git_undo_file",
    "Faylni oxirgi commitdagi holatiga QAYTARADI (saqlanmagan oʻzgarishlar yoʻqoladi). Notoʻgʻri tahrirni bekor qilish uchun.",
    risk="write",
    params={"path": "qaytariladigan fayl"},
)
def git_undo_file(ctx, path: str) -> ToolResult:
    p = resolve_path(path, ctx.workspace, write=True)
    bad = _repo_check(ctx.workspace)
    if bad:
        return bad
    name = rel(p, ctx.workspace)
    code, out = _git(ctx.workspace, "restore", "--source=HEAD", "--staged", "--worktree", "--", name)
    if code != 0:
        return ToolResult(False, f"Qaytarib boʻlmadi: {out}")
    return ToolResult(True, f"{name} oxirgi commit holatiga qaytarildi.", files=[name])
