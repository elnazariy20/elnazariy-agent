"""Kod sifati va xavfsizlik: ruff (bag), bandit (zaiflik), maxfiy kalit skaneri, pip-audit, pytest."""

from __future__ import annotations

import importlib.util
import json
import re
import shlex
import sys
from pathlib import Path

from elnazariy.tools.files import IGNORED_DIRS, _is_binary, _walk, read_text
from elnazariy.tools.paths import rel, resolve_path
from elnazariy.tools.registry import ToolResult, tool
from elnazariy.tools.shell import run_process

RANK = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
CHECK_TIMEOUT = 300


def _module_available(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def _missing(pkg: str) -> ToolResult:
    return ToolResult(False, f"{pkg} oʻrnatilmagan. Oʻrnatish: pip install {pkg}")


def _fmt(findings: list[tuple[str, str, int, str, str]]) -> str:
    """findings: (daraja, fayl, qator, kod, xabar) -> HIGH oldin tartiblangan qatorlar."""
    findings = sorted(findings, key=lambda f: (RANK.get(f[0], 3), f[1], f[2]))
    counts = {lvl: sum(1 for f in findings if f[0] == lvl) for lvl in RANK}
    head = f"Topildi: {len(findings)} ta (HIGH {counts['HIGH']}, MEDIUM {counts['MEDIUM']}, LOW {counts['LOW']})"
    return head + "\n" + "\n".join(f"[{lvl}] {fn}:{ln} — {code} — {msg}" for lvl, fn, ln, code, msg in findings)


def _relname(name: str, ws: Path) -> str:
    p = Path(name)
    return rel(p if p.is_absolute() else ws / p, ws)


# ---------- ruff ----------

def _ruff_level(code: str) -> str:
    if code.startswith(("F821", "F822", "F823", "F811", "E9", "F63", "F7", "B0")):
        return "HIGH" if code.startswith(("F821", "F822", "F823", "E9", "F63", "F7")) else "MEDIUM"
    if code.startswith(("F", "B")):
        return "MEDIUM"
    return "LOW"


@tool(
    "lint",
    "Python kodida baglarni topadi (ruff: aniqlanmagan nom, ishlatilmagan import, xavfli standart qiymatlar, "
    "mantiqiy xatolar). Bag izlashda BIRINCHI shuni ishlat, keyin kodni oʻqib tasdiqla.",
    risk="read",
    params={"path": "papka yoki fayl"},
)
async def lint(ctx, path: str = ".") -> ToolResult:
    target = resolve_path(path, ctx.workspace, write=False)
    if not _module_available("ruff"):
        return _missing("ruff")
    code, out, err = await run_process(
        [sys.executable, "-m", "ruff", "check", "--no-cache", "--output-format", "json",
         "--select", "E4,E7,E9,F,B,W6", "--exclude", ",".join(IGNORED_DIRS), str(target)],
        ctx.workspace, CHECK_TIMEOUT,
    )
    if code is None:
        return ToolResult(False, "ruff vaqti tugadi")
    try:
        items = json.loads(out or "[]")
    except json.JSONDecodeError:
        return ToolResult(False, f"ruff xatosi: {err.strip()[-1500:]}")
    if not items:
        return ToolResult(True, "Muammo topilmadi (ruff).")
    findings = [
        (_ruff_level(i["code"] or "E999"), _relname(i["filename"], ctx.workspace), i["location"]["row"],
         i["code"] or "E999", i["message"] + (" [avto-tuzatish bor]" if i.get("fix") else ""))
        for i in items
    ]
    return ToolResult(True, _fmt(findings))


# ---------- maxfiy kalitlar ----------

SECRET_PATTERNS = [
    ("Telegram bot token", re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b")),
    ("AWS kirish kaliti", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Groq API kaliti", re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b")),
    ("OpenAI/Anthropic API kaliti", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("Google API kaliti", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Shaxsiy kalit (private key)", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("Parol/sir qiymati", re.compile(
        r"(?i)\b(?:password|passwd|parol|secret|api[_-]?key|token)\b\s*[:=]\s*['\"]?([^'\"\s#]{6,})")),
]


def _mask(s: str) -> str:
    return s[:4] + "…" + "*" * 6 if len(s) > 8 else "***"


def scan_secrets(root: Path, ws: Path) -> list[tuple[str, str, int, str, str]]:
    files = [root] if root.is_file() else _walk(root)
    out = []
    for f in files:
        try:
            if f.stat().st_size > 2_000_000 or _is_binary(f):
                continue
            lines = read_text(f).splitlines()
        except OSError:
            continue
        for n, line in enumerate(lines, start=1):
            for label, rx in SECRET_PATTERNS:
                m = rx.search(line)
                if m:
                    value = m.group(1) if m.groups() else m.group(0)
                    out.append(("HIGH", rel(f, ws), n, "SECRET", f"{label} kodda ochiq turibdi: {_mask(value)}"))
                    break
    return out


@tool(
    "security_scan",
    "Xavfsizlik tekshiruvi: bandit (eval, shell=True, SQL injection, zaif kriptografiya, ochiq parollar…) "
    "va barcha fayllarda maxfiy kalit/token/parol skaneri. Natija HIGH→LOW tartibida.",
    risk="read",
    params={"path": "papka yoki fayl"},
)
async def security_scan(ctx, path: str = ".") -> ToolResult:
    target = resolve_path(path, ctx.workspace, write=False)
    findings = scan_secrets(target, ctx.workspace)
    notes = []
    if _module_available("bandit"):
        code, out, err = await run_process(
            [sys.executable, "-m", "bandit", "-r", "-f", "json", "-q",
             "-x", ",".join(f"*/{d}/*" for d in IGNORED_DIRS), str(target)],
            ctx.workspace, CHECK_TIMEOUT,
        )
        if code is None:
            notes.append("bandit vaqti tugadi")
        else:
            try:
                data = json.loads(out)
                for r in data.get("results", []):
                    text = r["issue_text"]
                    if r["test_id"] in ("B105", "B106", "B107"):  # bandit sirni xabarda ochiq ko'rsatadi
                        text = re.sub(r"'([^']*)'", lambda m: "'" + _mask(m.group(1)) + "'", text)
                    findings.append((
                        r["issue_severity"], _relname(r["filename"], ctx.workspace), r["line_number"],
                        r["test_id"], f"{text} (ishonch: {r['issue_confidence']})",
                    ))
            except json.JSONDecodeError:
                notes.append(f"bandit xatosi: {err.strip()[-500:]}")
    else:
        notes.append("bandit oʻrnatilmagan (pip install bandit) — faqat maxfiy kalitlar tekshirildi")
    text = _fmt(findings) if findings else "Xavfsizlik muammosi topilmadi."
    if notes:
        text += "\n" + "\n".join(f"Eslatma: {n}" for n in notes)
    return ToolResult(True, text)


# ---------- bog'liqliklar ----------

_NET_ERRORS = ("ConnectionError", "Max retries", "NameResolutionError", "getaddrinfo", "Network is unreachable", "timed out")


@tool(
    "deps_audit",
    "Python bogʻliqliklarida (requirements.txt / pyproject.toml) maʼlum zaifliklarni qidiradi (pip-audit). "
    "Zaifliklar bazasi uchun internet kerak.",
    risk="read",
    params={"path": "loyiha papkasi"},
)
async def deps_audit(ctx, path: str = ".") -> ToolResult:
    root = resolve_path(path, ctx.workspace, write=False)
    if not _module_available("pip_audit"):
        return _missing("pip-audit")
    req = root / "requirements.txt"
    if req.is_file():
        args = ["-r", str(req)]
    elif (root / "pyproject.toml").is_file():
        args = [str(root)]
    else:
        return ToolResult(False, f"{rel(root, ctx.workspace)} ichida requirements.txt yoki pyproject.toml topilmadi.")
    code, out, err = await run_process(
        [sys.executable, "-m", "pip_audit", "--format", "json", "--progress-spinner", "off", *args],
        ctx.workspace, CHECK_TIMEOUT,
    )
    if code is None:
        return ToolResult(False, "pip-audit vaqti tugadi")
    if any(e in err for e in _NET_ERRORS):
        return ToolResult(False, "Internet yoʻq: zaifliklar bazasini (PyPI/OSV) yuklab boʻlmadi. Internet ulanganda qayta urin.")
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return ToolResult(False, f"pip-audit xatosi: {err.strip()[-1500:]}")
    findings = []
    for dep in data.get("dependencies", []):
        for v in dep.get("vulns", []):
            fix = ", ".join(v.get("fix_versions") or []) or "tuzatish yoʻq"
            findings.append(("HIGH", dep["name"], 0, v["id"], f"{dep['name']}=={dep.get('version')} — tuzatilgan versiya: {fix}"))
    return ToolResult(True, _fmt(findings) if findings else "Maʼlum zaifliklar topilmadi.")


# ---------- testlar ----------

@tool(
    "run_tests",
    "pytest testlarini ishga tushiradi. Kodni tuzatgandan keyin natijani shu bilan TEKSHIR.",
    risk="exec",
    params={"path": "loyiha papkasi", "args": "pytest argumentlari, masalan tests/test_a.py -k nom"},
)
async def run_tests(ctx, path: str = ".", args: str = "") -> ToolResult:
    root = resolve_path(path, ctx.workspace, write=False)
    if not _module_available("pytest"):
        return _missing("pytest")
    code, out, err = await run_process(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--color=no", *shlex.split(args, posix=False)],
        root, 600,
    )
    if code is None:
        return ToolResult(False, "Testlar 600 s da tugamadi")
    text = (out + ("\n" + err if err.strip() else "")).strip()
    return ToolResult(code == 0, f"[kod {code}]\n{text}")
