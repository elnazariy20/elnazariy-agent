"""Git asboblari: holat, farq, tarix — o'qish; commit va faylni qaytarish — ruxsat bilan.
Buyruqlar shell'siz (argumentlar ro'yxati) ishga tushadi: commit xabari ichidagi matn buyruq bo'lib bajarilmaydi."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path

from elnazariy.tools.paths import rel, resolve_path
from elnazariy.tools.registry import ToolResult, tool

GIT_TIMEOUT = 60
DIFF_CUT = 7000

# Begona repo .git/config orqali git status paytida ham buyruq bajartirishi mumkin (fsmonitor, filter,
# gpg.ssh.defaultKeyCommand…) — sinovda tasdiqlangan. Taqiqlar ro'yxati hech qachon to'liq bo'lmaydi, shuning
# uchun RUXSAT ro'yxati: repo'ning o'z sozlamasida faqat shu kalitlar bo'lishi mumkin, boshqasi — blok.
SAFE_LOCAL_KEY = re.compile(
    r"^(core\.(repositoryformatversion|filemode|bare|logallrefupdates|symlinks|ignorecase|autocrlf|eol|"
    r"precomposeunicode|longpaths|quotepath|safecrlf|checkstat|trustctime)"
    r"|user\.(name|email|signingkey)|init\.defaultbranch|pull\.(rebase|ff)|push\.(default|autosetupremote)"
    r"|remote\.[^.]+\.(url|pushurl|fetch|tagopt|prune)|branch\.[^.]+\.(remote|merge|rebase|pushremote)"
    r"|extensions\.(objectformat|worktreeconfig)|color\..+|i18n\..+|gui\..+|lfs\.repositoryformatversion)$",
    re.IGNORECASE,
)


def _safe_flags() -> list[str]:
    """Har chaqiruvda majburan (buyruq qatoridagi -c eng ustun): fsmonitor, hook'lar, pager, tashqi diff,
    imzolash (gpg/ssh dasturlari) o'chiq."""
    return ["-c", "core.quotepath=false", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={no_hooks_dir()}",
            "-c", "core.pager=cat", "-c", "diff.external=", "-c", "commit.gpgSign=false", "-c", "tag.gpgSign=false",
            "-c", "log.showSignature=false", "-c", "gpg.program=false", "-c", "gpg.ssh.program=false",
            "-c", "gpg.ssh.defaultKeyCommand=", "-c", "gpg.x509.program=false"]


_hooks_dir: Path | None = None


def no_hooks_dir() -> Path:
    """Shaxsiy bo'sh papka (mkdtemp — nomi oldindan ma'lum emas, boshqa dastur unga hook qo'ya olmaydi)."""
    global _hooks_dir
    if _hooks_dir is None or not _hooks_dir.is_dir():
        _hooks_dir = Path(tempfile.mkdtemp(prefix="eln_nohooks_"))
    return _hooks_dir


def _git(ws, *args: str) -> tuple[int, str]:
    # GIT_CONFIG_NOSYSTEM qo'yilmaydi: Windows Git tizim sozlamasidagi core.autocrlf o'chib, har fayl "o'zgargan"
    # bo'lib ko'rinardi (sinovda topildi). Tizim sozlamasini begona repo o'zgartira olmaydi — xavf yo'q.
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        r = subprocess.run(["git", *_safe_flags(), *args], cwd=str(ws), capture_output=True, env=env,
                           timeout=GIT_TIMEOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except FileNotFoundError:
        return 127, "git oʻrnatilmagan (https://git-scm.com)"
    except subprocess.TimeoutExpired:
        return 124, "git javob bermadi (vaqt tugadi)"
    out = (r.stdout + r.stderr).decode("utf-8", "replace").strip()
    return r.returncode, out


def _dangerous_keys(ws) -> list[str]:
    code, out = _git(ws, "config", "--list", "--name-only", "--show-scope")
    if code != 0:  # o'qib bo'lmasa — xavfsiz deb hisoblamaymiz (fail closed)
        return ["(sozlamalarni oʻqib boʻlmadi)"]
    bad = []
    for line in out.splitlines():
        scope, _, key = line.partition("\t")
        # faqat repo'ning o'z fayllari; "command" — bizning xavfsiz -c bayroqlarimiz
        if scope in ("local", "worktree") and not SAFE_LOCAL_KEY.match(key.strip()):
            bad.append(key.strip())
    return bad


def _repo_check(ws) -> ToolResult | None:
    code, _ = _git(ws, "rev-parse", "--is-inside-work-tree")
    if code != 0:
        return ToolResult(False, "Bu papka git repo emas. Boshlash uchun: run_command('git init') (ruxsat bilan).")
    bad = _dangerous_keys(ws)
    if bad:
        return ToolResult(False, (
            f"Xavfsizlik: bu repo sozlamalarida buyruq bajaradigan kalitlar bor ({', '.join(sorted(set(bad)))}). "
            "Begona repo boʻlishi mumkin — git asboblari ishlatilmaydi. Ishonsangiz, run_command bilan (ruxsat soʻralib) "
            "bajaring yoki .git/config ni tekshiring."
        ))
    return None


@tool("git_status", "Git holati: joriy branch, oʻzgargan / yangi / oʻchirilgan fayllar.", risk="read")
def git_status(ctx) -> ToolResult:
    bad = _repo_check(ctx.workspace)
    if bad:
        return bad
    code, out = _git(ctx.workspace, "status", "--short", "--branch", "--untracked-files=all", "--", ".")  # faqat ish papkasi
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
    args = ["diff", "--no-ext-diff", "--no-textconv", "--stat", "--patch"] + (["--cached"] if staged else [])
    args += ["--", rel(resolve_path(path, ctx.workspace, write=False), ctx.workspace) if path else "."]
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
    # pathspec doim ish papkasi bilan cheklanadi: papka kattaroq repo ichida bo'lsa ham tashqariga tegilmaydi
    paths = [rel(resolve_path(f, ctx.workspace, write=True), ctx.workspace) for f in files] if files else ["."]
    code, out = _git(ctx.workspace, "add", "-A", "--", *paths)
    if code != 0:
        return ToolResult(False, f"git add xatosi: {out}")
    code, out = _git(ctx.workspace, "diff", "--cached", "--quiet", "--", *paths)
    if code == 0:
        return ToolResult(False, "Commit qilinadigan oʻzgarish yoʻq.")
    code, out = _git(ctx.workspace, "commit", "-m", message.strip(), "--", *paths)
    if code != 0:
        return ToolResult(False, f"git commit xatosi: {out}")
    _, head = _git(ctx.workspace, "log", "-1", "--format=%h %s")
    return ToolResult(True, f"Commit qilindi: {head}")


@tool(
    "git_undo_file",
    "Faylni oxirgi COMMITdagi holatiga qaytaradi — saqlanmagan oʻzgarishlar yoʻqoladi. FAQAT foydalanuvchi aniq shuni soʻrasa; oddiy «qaytar» uchun undo_changes.",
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
