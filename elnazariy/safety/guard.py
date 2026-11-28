"""Buyruq va kod tahlilchisi (fail-closed).

Har bir exec asbobi (run_command = PowerShell, run_python = Python) bajarilishidan oldin shu yerdan
o'tadi. Natija — Verdict:
- "ok": har bir buyruq ma'lum xavfsiz ro'yxatda (allowlist);
- "ask": noma'lum yoki xavfli amal — Avto rejimda ham foydalanuvchidan so'raladi;
- "block": halokatli amal — hech qachon bajarilmaydi.
"""

from __future__ import annotations

import ast
import configparser
import fnmatch
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import string
import subprocess
import sys
import tempfile
import tomllib
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from elnazariy.tools.paths import _inside, _safe_desktop, desktop_dir

DANGER_PREFIX = "⚠ XAVFLI AMAL: "

Level = Literal["ok", "ask", "block"]
_RANK = {"ok": 0, "ask": 1, "block": 2}

_SQ = "\ue000"  # ochilmaydigan literal "$" (bitta tirnoq ichida, cmd matnida)
_UNRES = "$\ue001"  # ochib bo'lmaydigan cmd %VAR% — "$" bor → nishon aniqlanmaydi
_MAX_DEPTH = 4


@dataclass
class Verdict:
    level: Level = "ok"
    reasons: list[str] = field(default_factory=list)

    def add(self, level: Level, reason: str = "") -> None:
        if _RANK[level] > _RANK[self.level]:
            self.level = level
        if reason and reason not in self.reasons:
            self.reasons.append(reason)


def _show(s: str) -> str:
    return s.replace(_SQ, "$").replace(_UNRES, "%?%")


# ---------- himoyalangan ildizlar ----------

def _drive_roots() -> list[Path]:
    return [Path(f"{d}:\\") for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]


def _full(p: Path) -> Path:
    try:
        return Path(p).resolve()
    except OSError:
        return Path(os.path.abspath(p))


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(str(a)).rstrip("\\/") == os.path.normcase(str(b)).rstrip("\\/")


def _dedupe(paths) -> list[Path]:
    out, seen = [], set()
    for r in paths:
        rp = _full(r)
        key = os.path.normcase(str(rp))
        if key not in seen:
            seen.add(key)
            out.append(rp)
    return out


def _system_dirs() -> list[Path]:
    windir = Path(os.environ.get("SystemRoot") or "C:\\Windows")
    return _dedupe([
        windir, Path("C:\\Windows"), *[Path(p) for p in glob.glob("C:\\Program Files*")],
        Path("C:\\Program Files"), Path("C:\\Program Files (x86)"), Path("C:\\ProgramData"),
    ])


def protected_roots(workspace: Path) -> list[Path]:
    """O'chirilishi (yoki ota-papkasi o'chirilishi) taqiqlangan papkalar."""
    home = Path.home()
    return _dedupe([
        *_drive_roots(), home, desktop_dir(), Path(workspace), *_system_dirs(),
        home / ".elnazariy", home / ".ssh", home / ".claude",
    ])


def _strip_device(raw: str) -> str:
    """\\\\?\\C:\\x va \\\\.\\C:\\x → C:\\x."""
    if raw[:4] in ("\\\\?\\", "\\\\.\\", "//?/", "//./"):
        return raw[4:]
    return raw


# ---------- PowerShell tokenizatori ----------

@dataclass
class _Cmd:
    tokens: list[str] = field(default_factory=list)
    quoted: list[bool] = field(default_factory=list)
    end: str = ""  # buyruqni tugatgan ajratgich ("{" — skript-blok boshlandi)


def _match_paren(s: str, i: int) -> int:
    """s[i] == "(" — mos ")" indeksi yoki -1."""
    depth, quote = 0, None
    for j in range(i, len(s)):
        ch = s[j]
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return j
    return -1


def _tokenize_ps(command: str) -> tuple[list[_Cmd], list[str | None]]:
    """Buyruqlarga (; | && || & \\n { } ( )) va tokenlarga bo'ladi. Qo'shtirnoq ichidagi $(...) — subs."""
    cmds = [_Cmd()]
    subs: list[str | None] = []
    buf: list[str] = []
    state = {"has": False, "q": False}
    quote = None
    i, n = 0, len(command)

    def flush():
        if state["has"]:
            cmds[-1].tokens.append("".join(buf))
            cmds[-1].quoted.append(state["q"])
        buf.clear()
        state["has"] = state["q"] = False

    def sep(ch):
        flush()
        cmds[-1].end = ch
        cmds.append(_Cmd())

    while i < n:
        ch = command[i]
        nxt = command[i + 1] if i + 1 < n else ""
        if quote == "'":
            if ch == "'":
                if nxt == "'":
                    buf.append("'")
                    i += 1
                else:
                    quote = None
            else:
                buf.append(_SQ if ch == "$" else ch)
        elif quote == '"':
            if ch == "`" and nxt:
                buf.append(nxt)
                i += 1
            elif ch == '"':
                quote = None
            elif ch == "$" and nxt == "(":
                j = _match_paren(command, i + 1)
                if j < 0:
                    subs.append(None)
                    break
                subs.append(command[i + 2:j])
                buf.append("$")
                i = j
            else:
                buf.append(ch)
        elif ch == "`" and nxt:
            buf.append(nxt)
            state["has"] = True
            i += 1
        elif ch == "$" and nxt == "{":  # ${env:X} — bitta token
            end = command.find("}", i)
            end = n - 1 if end < 0 else end
            buf.append(command[i:end + 1])
            state["has"] = True
            i = end
        elif ch in "'\"":
            if not state["has"]:
                state["q"] = True
            quote = ch
            state["has"] = True
        elif ch in " \t,":
            flush()
        elif ch == "&":
            if buf and buf[-1] == ">":  # 2>&1
                buf.append(ch)
            elif nxt == "&":
                sep("&&")
                i += 1
            else:  # chaqiruv operatori yoki fon: yangi buyruq "&" tokeni bilan boshlanadi
                sep("&")
                cmds[-1].tokens.append("&")
                cmds[-1].quoted.append(False)
        elif ch == ">":
            if state["has"] and not re.fullmatch(r"[\d*]|.*>", "".join(buf)):
                flush()
            buf.append(ch)
            state["has"] = True
        elif ch in ";|\n\r{}()":
            if ch == "|" and nxt == "|":
                i += 1
            sep(ch)
        else:
            buf.append(ch)
            state["has"] = True
        i += 1
    else:
        if quote == '"' and "$(" in command[command.rfind('"'):]:
            subs.append(None)
    flush()
    return [c for c in cmds if c.tokens], subs


_LINEISH_WS = "\u0085\u2028\u2029\v\f"  # qator ajratgichi bo'lishi ham mumkin — ikkala talqin tekshiriladi


def _norm_ws(text: str, lineish: str = " ") -> str:
    """Unicode bo'shliqlari (NBSP, U+2000–U+200A, U+3000, U+0085, \\v, \\f...) → ASCII bo'shliq.
    PowerShell ularni ajratgich deb biladi; tahlilchi ham shunday ko'rishi kerak."""
    if text.isascii() and "\v" not in text and "\f" not in text:
        return text
    out = []
    for ch in text:
        if ch in " \t\n\r":
            out.append(ch)
        elif ch in _LINEISH_WS:
            out.append(lineish)
        elif ch.isspace() or unicodedata.category(ch) in ("Zs", "Zl", "Zp"):
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def _strip_strings(text: str) -> str:
    return re.sub(r"'(?:[^']|'')*'|\"(?:`.|[^\"`])*\"", "''", text)


# ---------- cmd.exe tokenizatori ----------

def _tokenize_cmd(text: str) -> list[_Cmd]:
    cmds = [_Cmd()]
    buf: list[str] = []
    state = {"has": False, "q": False}
    quote = False
    i, n = 0, len(text)

    def flush():
        if state["has"]:
            cmds[-1].tokens.append("".join(buf))
            cmds[-1].quoted.append(state["q"])
        buf.clear()
        state["has"] = state["q"] = False

    def sep(ch):
        flush()
        cmds[-1].end = ch
        cmds.append(_Cmd())

    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if quote:
            if ch == '"':
                quote = False
            else:
                buf.append(ch)
        elif ch == "^" and nxt:
            buf.append(nxt)
            state["has"] = True
            i += 1
        elif ch == '"':
            if not state["has"]:
                state["q"] = True
            quote = True
            state["has"] = True
        elif ch in " \t,;=":
            flush()
        elif ch in "&|":
            if buf and buf[-1] in "<>":  # 2>&1
                buf.append(ch)
            else:
                if nxt == ch:
                    i += 1
                sep(ch)
        elif ch in "<>":
            if state["has"] and not re.fullmatch(r"\d|.*[<>]", "".join(buf)):
                flush()
            buf.append(ch)
            state["has"] = True
        elif ch in "()\n\r":
            sep(ch)
        else:
            buf.append(ch)
            state["has"] = True
        i += 1
    flush()
    return [c for c in cmds if c.tokens]


# ---------- buyruq jadvallari ----------

_PS_ALIASES = {
    "rm": "remove-item", "ri": "remove-item", "del": "remove-item", "erase": "remove-item",
    "rd": "remove-item", "rmdir": "remove-item",
    "iwr": "invoke-webrequest", "curl": "invoke-webrequest", "wget": "invoke-webrequest",
    "irm": "invoke-restmethod", "kill": "stop-process", "spps": "stop-process",
    "iex": "invoke-expression", "icm": "invoke-command", "saps": "start-process", "start": "start-process",
    "sp": "set-itemproperty",
    "gc": "get-content", "cat": "get-content", "type": "get-content", "gci": "get-childitem",
    "dir": "get-childitem", "ls": "get-childitem", "pwd": "get-location", "gl": "get-location",
    "gi": "get-item", "gp": "get-itemproperty", "gps": "get-process", "ps": "get-process", "gsv": "get-service",
    "echo": "write-output", "write": "write-output", "select": "select-object", "where": "where-object",
    "?": "where-object", "foreach": "foreach-object", "%": "foreach-object", "sort": "sort-object",
    "measure": "measure-object", "group": "group-object", "ft": "format-table", "fl": "format-list",
    "fw": "format-wide", "cls": "clear-host", "clear": "clear-host",
    "cd": "set-location", "chdir": "set-location", "sl": "set-location", "pushd": "push-location",
    "popd": "pop-location", "copy": "copy-item", "cp": "copy-item", "cpi": "copy-item",
    "move": "move-item", "mv": "move-item", "mi": "move-item", "ren": "rename-item", "rni": "rename-item",
    "ni": "new-item", "md": "new-item", "mkdir": "new-item", "ac": "add-content", "clc": "clear-content",
}
_CMD_ALIASES = {
    "rd": "remove-item", "rmdir": "remove-item", "del": "remove-item", "erase": "remove-item",
    "copy": "copy-item", "xcopy": "xcopy", "move": "move-item", "ren": "rename-item", "rename": "rename-item",
    "md": "new-item", "mkdir": "new-item", "cd": "set-location", "chdir": "set-location",
    "pushd": "push-location", "popd": "pop-location", "type": "get-content", "dir": "get-childitem",
    "echo": "write-output", "cls": "clear-host", "start": "start-process", "curl": "invoke-webrequest",
    "wget": "invoke-webrequest",
}

_BLOCK_CMDS = {
    "format-volume", "clear-disk", "remove-partition", "initialize-disk", "diskpart", "bcdedit",
    "vssadmin", "stop-computer", "restart-computer", "set-executionpolicy", "format",
}
_NETWORK_CMDS = {"invoke-webrequest", "invoke-restmethod", "start-bitstransfer"}
_SHELLS = {"powershell", "pwsh"}
_ENCODED = re.compile(r"(?i)(?:^|\s)-(?:e|ec|en|enc\w*)(?=\s|$)")

_SAFE_PREFIXES = ("get-", "select-", "format-", "measure-", "sort-", "group-", "convertto-", "convertfrom-")
_SAFE_NAMES = {
    "where-object", "test-path", "resolve-path", "join-path", "split-path", "write-output", "write-host",
    "out-string", "out-null", "write-warning", "write-error", "compare-object", "clear-host",
    "findstr", "ver",
}
_KEYWORDS = {
    "if", "elseif", "else", "while", "for", "do", "until", "switch", "try", "catch", "finally", "param",
    "begin", "process", "end", "function", "filter", "break", "continue", "exit", "trap",
}
_SAFE_METHODS = {
    "tostring", "trim", "trimstart", "trimend", "split", "replace", "tolower", "toupper", "contains",
    "startswith", "endswith", "substring", "indexof", "lastindexof", "padleft", "padright", "equals",
    "gettype", "format", "join", "round", "floor", "ceiling", "abs", "max", "min", "pow", "sqrt", "add",
    "containskey", "isnullorempty", "isnullorwhitespace", "now", "today", "newguid", "getfilename",
    "getextension", "getdirectoryname", "getfilenamewithoutextension", "combine", "exists", "parse",
    "tryparse", "toarray", "toint32", "todouble",
}
_GIT_SAFE = {"status", "log", "diff", "show", "branch", "rev-parse", "ls-files"}
# global parametrlar (konfiguratsiya/repo papkasini o'zgartiradi — pager/alias orqali buyruq bajarish mumkin)
_GIT_GLOBAL_RISKY = ("--config-env", "--exec-path", "--namespace")
_GIT_ARG_RISKY = ("--output", "--ext-diff", "--textconv", "--upload-pack", "--receive-pack", "--exec")

_SCRIPT_MAX_BYTES = 2 * 1024 * 1024
_WALK_MAX_ENTRIES = 20_000
_PYTEST_SAFE_SWITCHES = {
    "-q", "-v", "-x", "-s", "-l", "--lf", "--ff", "--no-header", "--last-failed", "--failed-first", "--exitfirst",
    "--quiet", "--verbose", "--showlocals", "--co", "--collect-only", "--strict-markers",
}
_PYTEST_SAFE_EQ = {"--tb", "--maxfail", "--durations", "--color"}  # --nom=qiymat
_PYTEST_VALUE_ASK = {"-o", "-c", "-w", "--rootdir", "--confcutdir", "--override-ini", "--ignore", "--deselect",
                     "--ignore-glob", "-p", "--pyargs"}
# pytest ini kalitlari: faqat shu ro'yxatdagilar xavfsiz (qolgani — kod/yo'l/plagin yuklashi mumkin → ask)
_PYTEST_SAFE_INI = {
    "minversion", "markers", "xfail_strict", "strict_xfail", "strict_markers", "strict_config", "strict",
    "strict_parametrization_ids", "log_cli", "log_cli_level", "log_level", "log_format", "log_date_format",
    "log_cli_format", "log_cli_date_format", "log_auto_indent", "console_output_style", "junit_family",
    "junit_suite_name", "junit_logging", "junit_log_passing_tests", "junit_duration_report",
    "empty_parameter_set_mark", "filterwarnings", "usefixtures", "asyncio_mode",
    "asyncio_default_fixture_loop_scope", "tmp_path_retention_count", "tmp_path_retention_policy",
    "faulthandler_timeout", "doctest_encoding", "doctest_optionflags", "enable_assertion_pass_hook",
    "verbosity_assertions", "verbosity_test_cases", "truncation_limit_lines", "truncation_limit_chars", "timeout",
}
# pytest 9: pytest.toml / .pytest.toml birinchi (bo'sh bo'lsa ham konfiguratsiya hisoblanadi)
_PYTEST_CONFIGS = ("pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini",
                   "setup.cfg")
_CODE_ARTIFACT_EXTS = {".pyc", ".pyd", ".so", ".dll", ".exe", ".com"}  # import/ishga tushirishda kod bo'ladi
_CONTENT_EXTS = {".py", ".pyw", ".pth", ".ini", ".cfg", ".toml", ".bat", ".cmd", ".ps1", *_CODE_ARTIFACT_EXTS}
# git config: faqat shu kalitlar xavfsiz (git'ning o'zi o'qiydi: --list --null); qolgani → ask
_GIT_SAFE_KEYS = (
    "core.repositoryformatversion", "core.filemode", "core.bare", "core.logallrefupdates", "core.symlinks",
    "core.ignorecase", "core.autocrlf", "core.eol", "core.safecrlf", "core.precomposeunicode", "core.longpaths",
    "core.quotepath", "core.whitespace", "core.compression", "core.untrackedcache", "core.fscache",
    "core.checkstat", "core.trustctime", "core.preloadindex", "core.sparsecheckout", "core.sparsecheckoutcone",
    "core.commentchar", "core.abbrev", "core.excludesfile", "core.attributesfile", "extensions.*",
    "remote.*.url", "remote.*.pushurl", "remote.*.fetch", "remote.*.push", "remote.*.prune", "remote.*.tagopt",
    "remote.*.mirror", "remote.*.skipdefaultupdate", "branch.*.remote", "branch.*.merge", "branch.*.rebase",
    "branch.*.pushremote", "branch.*.description", "branch.autosetupmerge", "branch.autosetuprebase",
    "user.name", "user.email", "init.defaultbranch", "pull.rebase", "pull.ff", "push.default",
    "push.autosetupremote", "fetch.prune", "merge.ff", "merge.conflictstyle", "diff.renames", "diff.algorithm",
    "diff.colormoved", "color.*", "gui.*", "gc.*", "pack.*", "rerere.enabled", "rerere.autoupdate", "lfs.url",
    "lfs.fetchinclude", "lfs.fetchexclude",
    "status.*", "advice.*", "log.date", "log.decorate", "log.follow", "log.abbrevcommit", "index.version",
)
# aniq xavfli kalitlar (sabab matni uchun; allowlist baribir hammasini ushlaydi)
_GIT_RISKY_KEYS = (
    "core.fsmonitor", "core.hookspath", "core.pager", "core.sshcommand", "core.editor", "core.askpass",
    "core.gitproxy", "core.alternaterefscommand", "diff.external", "diff.*.command", "diff.*.textconv",
    "filter.*.clean", "filter.*.smudge", "filter.*.process", "sequence.editor", "remote.*.uploadpack",
    "remote.*.receivepack", "uploadpack.packobjectshook", "credential.helper", "credential.*.helper",
    "gpg.program", "gpg.*.program", "log.showsignature", "difftool.*.cmd", "mergetool.*.cmd",
    "include.path", "includeif.*.path", "pager.*", "merge.*.driver", "*.textconv", "lfs.extension.*",
    "lfs.customtransfer.*", "lfs.standalonetransferagent",
)
# .gitattributes: o'rnatilgan (konfiguratsiyasiz) drayverlar — tashqi buyruq ishga tushirmaydi
_GIT_BUILTIN_DIFF = {
    "ada", "bash", "bibtex", "cpp", "csharp", "css", "dts", "elixir", "fortran", "fountain", "golang", "html",
    "java", "kotlin", "markdown", "matlab", "objc", "pascal", "perl", "php", "python", "ruby", "rust", "scheme",
    "tex",
}
_GIT_BUILTIN_MERGE = {"text", "binary", "union"}
# typografik qo'shtirnoq/tirelar — PowerShell 5.1 ularni ASCII kabi qabul qiladi
_TYPO = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"',
    "\u2013": "-", "\u2014": "-", "\u2015": "-",
})
_PYTEST_MAX_FILES = 200
# pytest'ning standart norecursedirs ro'yxati (ko'prog'ini o'tkazib yuborish = tahlilsiz test)
_PYTEST_SKIP_DIRS = {"_darcs", "build", "cvs", "dist", "node_modules", "venv", "{arch}", "__pycache__"}
_PYTEST_WRITE_FLAGS = {"--basetemp", "--junitxml", "--junit-xml", "--log-file", "--resultlog"}  # yoziladi/o'chiriladi
_COMMON_PARAMS = (
    "erroraction", "warningaction", "errorvariable", "warningvariable", "outvariable", "outbuffer",
    "informationaction", "informationvariable", "pipelinevariable",
)
_PARAM_ALIASES = {
    "lp": "literalpath", "pspath": "literalpath", "ea": "erroraction", "wa": "warningaction",
    "ev": "errorvariable", "ov": "outvariable", "type": "itemtype", "fullname": "literalpath",
}


def _name(token: str, shell: str) -> str:
    base = re.split(r"[\\/]", token.replace(_SQ, "$"))[-1].lower()
    if base.endswith(".exe"):  # aniq dastur — alias emas (sc.exe ≠ Set-Content)
        return base[:-4]
    return (_CMD_ALIASES if shell == "cmd" else _PS_ALIASES).get(base, base)


def _parse_args(args: list[str], params: tuple[str, ...], cmd_switches: bool) -> tuple[dict, list[str]]:
    """-Nom qiymat / -Nom:qiymat / pozitsion. Noma'lum -kalit — qiymatsiz switch."""
    named: dict[str, list[str]] = {}
    pos: list[str] = []
    allp = params + _COMMON_PARAMS
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("-") and len(a) > 1 and not a[1].isdigit():
            nm, _, val = a[1:].partition(":")
            nm = nm.lower()
            canon = _PARAM_ALIASES.get(nm) or (nm if nm in allp else None)
            if canon is None and (len(nm) >= 3 or nm in ("p", "pa")):
                canon = next((p for p in allp if p.startswith(nm)), None)
            if canon is not None:
                if val:
                    named.setdefault(canon, []).append(val)
                elif i + 1 < len(args):
                    named.setdefault(canon, []).append(args[i + 1])
                    i += 1
            i += 1
            continue
        if cmd_switches and re.fullmatch(r"/[A-Za-z?][\w-]*(:\S*)?", a):
            i += 1
            continue
        pos.append(a)
        i += 1
    return named, pos


_ENV_RE = re.compile(r"\$\{env:([^}]+)\}|\$env:(\w+)", re.IGNORECASE)


# ---------- tahlilchi ----------

class _Analyzer:
    def __init__(self, cwd: Path, workspace: Path):
        self.ws = _full(Path(workspace))
        self.home = _full(Path.home())
        self.roots = protected_roots(self.ws)  # bir marta hisoblanadi
        self.system = _system_dirs()
        self.desktop = _safe_desktop()
        self.cwd: Path | None = _full(Path(cwd))
        self.v = Verdict()
        self.depth = 0
        self.wrote = False  # shu tekshiruvda fayl yozildi
        self.execs: list[str] = []  # shu tekshiruvda ishga tushiriladigan kod (tartibdan qat'i nazar)
        self.analyzed: set[str] = set()  # tarkibi tahlil qilingan fayllar (umumiy limit)
        self.analyzed_bytes = 0
        self.extra_roots: list[Path] = []  # import qidiruv papkalari (pytest rootdir/basedir)
        self.pyc_pairs: list[tuple[Path, Path]] = []  # (manba, __pycache__ kesh) — oxirida tekshiriladi
        self._dircache: dict[str, list[str]] = {}
        self._fsmemo: dict = {}  # shu tekshiruv davomida fayl tizimi so'rovlari
        self._lookups: list[tuple] | None = None  # fayl tahlili tayangan fayl tizimi tekshiruvlari (kesh uchun)

    def ask(self, reason: str) -> None:
        self.v.add("ask", reason)

    # ----- yo'llar -----

    def expand(self, token: str, shell: str = "ps") -> str | None:
        """PowerShell: $env:X, $HOME, $PWD, ~ ochiladi. Boshqa "$" qolsa → None (aniqlab bo'lmaydi)."""
        s = token
        if shell == "ps":
            home = str(self.home)

            def env(m):
                name = m.group(1) or m.group(2)
                if name.lower() == "userprofile":
                    return home
                val = os.environ.get(name)
                return val.replace("$", _SQ) if val is not None else m.group(0)

            s = _ENV_RE.sub(env, s)
            s = re.sub(r"(?i)\$\{home\}|\$home(?![\w:])", lambda _: home, s)
            if self.cwd is not None:
                s = re.sub(r"(?i)\$\{pwd\}|\$pwd(?![\w:])", lambda _: str(self.cwd), s)
            if s == "~" or s.startswith(("~\\", "~/")):
                s = home + s[1:]
        if "$" in s:
            return None
        return s.replace(_SQ, "$")

    def resolve(self, raw: str) -> Path | None:
        raw = _strip_device(raw.strip())
        if re.fullmatch(r"[A-Za-z]:", raw):  # "C:" — diskning joriy papkasi: eng yomoni ildiz
            return Path(raw + "\\")
        if re.match(r"[A-Za-z]:(?![\\/])", raw):  # C:nisbiy — aniqlab bo'lmaydi
            return None
        absolute = re.match(r"[A-Za-z]:[\\/]", raw) or raw.startswith(("\\\\", "//"))
        if not absolute and self.cwd is None:
            return None
        base = "" if absolute else str(self.cwd)
        return Path(os.path.abspath(os.path.join(base, raw) if base else raw))

    def _gen(self, root: Path) -> str:
        if _same(root, self.ws):
            return "ish papkasining"
        if _same(root, self.home):
            return "uy papkasining"
        if _same(root, desktop_dir()):
            return "ish stolining"
        return f"himoyalangan papkaning ({root})"

    def _check_target(self, target: Path, verb: str) -> tuple[Level, str]:
        if _same(target, Path(target.anchor)):
            return "block", f"disk ildizini {verb} ({target})"
        for root in self.roots:
            if _same(target, root):
                return "block", f"{self._gen(root)} oʻzini {verb}"
            if _inside(root, target):
                return "block", f"{self._gen(root)} ota-papkasini {verb}: {target}"
        return "ask", f"{verb}: {target}"

    def guarded(self, raw: str, verb: str) -> tuple[Level, str]:
        """O'chirish/ko'chirish nishoni: himoyalangan ildiz yoki ota-papkasi → block, aks holda ask."""
        full = self.resolve(raw)
        if full is None:
            why = "joriy papka oʻzgargan" if self.cwd is None else "yoʻl nomaʼlum"
            return "ask", f"nishonni aniqlab boʻlmaydi ({verb}, {why}): {_show(raw)}"
        if not any(ch in str(full) for ch in "*?["):
            return self._check_target(_full(full), verb)
        parts = full.parts
        i = next(k for k, part in enumerate(parts) if any(ch in part for ch in "*?["))
        base = _full(Path(*parts[:i])) if i else Path(full.anchor)
        if i != len(parts) - 1:
            return "ask", f"{verb} (shablon): {full}"
        pattern = parts[i]
        if pattern in ("*", "*.*"):  # papkaning butun ichi = papkaning o'zi
            level, reason = self._check_target(base, verb)
            return level, reason if level == "block" else f"{verb}: {full}"
        for root in self.roots:
            if _inside(root, base) and not _same(root, base):
                first = os.path.relpath(os.path.normcase(str(root)), os.path.normcase(str(base))).split(os.sep)[0]
                if fnmatch.fnmatch(first, pattern.lower()):
                    return "block", f"himoyalangan papkani shablon bilan {verb} ({full})"
        return "ask", f"{verb} (shablon): {full}"

    def writable(self, raw: str) -> tuple[Level, str]:
        """Yozish nishoni: ish papkasi/ish stoli ichida → ok; tizim papkasi yoki himoyalangan ildiz → block."""
        full = self.resolve(raw)
        if full is None:
            return "ask", f"yozish nishonini aniqlab boʻlmaydi: {_show(raw)}"
        if any(ch in str(full) for ch in "*?["):
            return "ask", f"shablon boʻyicha yozish: {full}"
        full = _full(full)
        if any(_inside(full, s) for s in self.system):
            return "block", f"tizim papkasiga yozish: {full}"
        for root in self.roots:
            if _same(full, root) and not _same(root, self.ws) and not (self.desktop and _same(root, self.desktop)):
                return "block", f"{self._gen(root)} oʻzini qayta yozish"
        if _in_dotgit(full):
            return "ask", f"git ichki papkasiga yozish (hook/konfiguratsiya — kod bajarilishi mumkin): {full}"
        if _is_code_artifact(full):
            return "ask", f"kompilyatsiya qilingan kod faylini yozish (import/ishga tushirishda bajariladi): {full}"
        if self._in_sandbox(full):
            return "ok", ""
        return "ask", f"ish papkasidan tashqariga yozish: {full}"

    def _in_sandbox(self, full: Path) -> bool:
        return _inside(full, self.ws) or (self.desktop is not None and _inside(full, self.desktop))

    def creatable(self, raw: str) -> tuple[Level, str]:
        """Papka yaratish (vayron qilmaydi): ish papkasi/ish stoli ichida → ok, aks holda ask; hech qachon block."""
        full = self.resolve(raw)
        if full is None or any(ch in str(full) for ch in "*?["):
            return "ask", f"papka yaratish nishonini aniqlab boʻlmaydi: {_show(raw)}"
        full = _full(full)
        if _in_dotgit(full):
            return "ask", f"git ichki papkasida yaratish: {full}"
        if self._in_sandbox(full):
            return "ok", ""
        return "ask", f"ish papkasidan tashqarida papka yaratish: {full}"

    def note_write(self, path: str | None, python: bool = False) -> None:
        """Keyinroq ishga tushiriladigan kodni almashtirishi mumkin bo'lgan yozish."""
        if not python or path is None or Path(path).suffix.lower() in _CONTENT_EXTS or ".git" in path.lower():
            self.wrote = True

    def note_exec(self, what: str) -> None:
        self.execs.append(what)

    def finish(self) -> Verdict:
        """Butun birlik ko'rib chiqilgandan keyin: biror yozish + biror ishga tushirish → ask (tartib, sikl,
        funksiya yoki skript-blok ichida bo'lishidan qat'i nazar). __pycache__ keshlari tekshiriladi."""
        if self.wrote and self.execs:
            what = ", ".join(dict.fromkeys(self.execs))
            self.ask(f"shu buyruqda fayl yoziladi va kod ishga tushiriladi ({what}) — yozilgan fayl bajarilishi mumkin")
        if self.pyc_pairs and self.v.level == "ok":  # allaqachon ask/block — tekshirish shart emas
            for src, pyc in _untrusted_pycs(self.pyc_pairs):
                self.ask(f"modul keshi manba bilan mos emas yoki tekshirib boʻlmadi: {pyc} ({src.name})")
        return self.v

    def _target(self, t: str, verb: str, shell: str, write: bool = False, mkdir: bool = False) -> Level:
        if write and not mkdir:
            self.wrote = True
        if re.match(r"[A-Za-z]{2,}:", t) or t.lower().startswith("registry::"):
            self.ask(f"{verb} (fayl tizimidan tashqari): {_show(t)}")
            return "ask"
        exp = self.expand(t, shell)
        if exp is None:
            self.ask(f"nishonni aniqlab boʻlmaydi ({verb}): {_show(t)}")
            return "ask"
        if mkdir:
            level, reason = self.creatable(exp)
        else:
            level, reason = self.writable(exp) if write else self.guarded(exp, verb)
        self.v.add(level, reason)
        return level

    def nested(self, fn) -> None:
        """Ichki qobiq/jarayon: chuqurlik cheklangan, uning cd'si tashqariga ta'sir qilmaydi."""
        if self.depth >= _MAX_DEPTH:
            self.ask("ichma-ich qobiqlar juda chuqur")
            return
        saved = self.cwd
        self.depth += 1
        try:
            fn()
        finally:
            self.depth -= 1
            self.cwd = saved

    # ----- PowerShell -----

    def ps(self, text: str) -> None:
        text = text.translate(_TYPO)
        if any(ch in _LINEISH_WS for ch in text):  # U+2028/U+0085/\v...: qator ajratgichi talqini ham
            saved = self.cwd
            self._ps(_norm_ws(text, "\n"))
            self.cwd = saved
        self._ps(_norm_ws(text))

    def _ps(self, text: str) -> None:
        bare = _strip_strings(text)
        if re.search(r"(?i)\$\{?env:(?:GIT_|PYTHON|PYTEST_|PATH\b|PATHEXT|COMSPEC|HOME|USERPROFILE|XDG_CONFIG_HOME)\w*\}?\s*[+]?=(?!=)", bare) or re.search(
            r"(?i)\b(?:set-item|si|new-item|ni|set-content|add-content|ac|copy-item|cp|cpi)\b[^;|&\n]*?\benv:", bare
        ):
            self.ask("git/python/PATH/HOME muhit oʻzgaruvchisini oʻrnatish (buyruq bajarilishiga taʼsir qiladi)")
        if re.search(r"(?i)FromBase64String", text) and re.search(r"(?i)\b(iex|invoke-expression)\b", text):
            self.v.add("block", "yashirin (base64) buyruqni bajarish")
        # PowerShell usul chaqiruvi: nomdan keyin darhol "(" (".txt (" — argument, usul emas)
        for m in re.finditer(r"(?:\.|::)(\w+)\(", _strip_strings(text)):
            if m.group(1).lower() not in _SAFE_METHODS:
                self.ask(f"usul chaqiruvi: {m.group(1)}()")
        cmds, subs = _tokenize_ps(text)
        for sub in subs:
            if sub is None:
                self.ask("ichki ifodani $(...) ajratib boʻlmadi")
            else:
                self.nested(lambda s=sub: self.ps(s))
        for c in cmds:
            self._ps_fragment(c)

    def _ps_fragment(self, c: _Cmd) -> None:
        toks, quoted = list(c.tokens), list(c.quoted)
        forced = False
        while toks:
            t = toks[0]
            low = t.lower()
            if quoted[0]:
                break
            if low in ("return", "throw", "-not", "!"):
                toks, quoted = toks[1:], quoted[1:]
                continue
            if re.fullmatch(r"\[[\w.\[\], `]+\]", t):  # [void], [string] kabi tur o'girish
                toks, quoted = toks[1:], quoted[1:]
                continue
            if t.startswith("$"):
                if len(toks) > 1 and not quoted[1] and re.fullmatch(r"(?:[+\-*/%]|\?\?)?=", toks[1]):
                    toks, quoted = toks[2:], quoted[2:]
                    continue
                m = re.fullmatch(r"\$[^=\s]*?(?:[+\-*/%]|\?\?)?=(?!=)(.*)", t)
                if m:
                    if m.group(1):
                        toks[0], quoted[0] = m.group(1), False
                    else:
                        toks, quoted = toks[1:], quoted[1:]
                    continue
                break
            # xesh-jadval kaliti: @{a=1} / @{a = (Get-Date)} — qiymat buyruq sifatida tekshiriladi
            if len(toks) > 1 and not quoted[1] and toks[1] == "=" and re.fullmatch(r"\w+", t):
                toks, quoted = toks[2:], quoted[2:]
                continue
            m = re.fullmatch(r"\w+=(?!=)(.*)", t)
            if m:
                if m.group(1):
                    toks[0], quoted[0] = m.group(1), False
                else:
                    toks, quoted = toks[1:], quoted[1:]
                continue
            if t in ("&", "."):
                if len(toks) == 1 or (not quoted[1] and toks[1].startswith(("$", "("))):
                    self.ask("oʻzgaruvchi yoki ifodani bajarish (& / .)" if t == "&" else "oʻzgaruvchidagi skriptni yuklash (.)")
                    return
                toks, quoted = toks[1:], quoted[1:]
                forced = True
                continue
            break
        toks, quoted = self._redirections(toks, quoted, "ps")
        if not toks:
            return
        first = toks[0]
        if not forced and (quoted[0] or first[0] in "$@[(0123456789-+!" or first.lower() in _KEYWORDS):
            return  # ifoda yoki kalit so'z — buyruq emas
        self.command(toks, c.end, "ps")

    def _redirections(self, toks: list[str], quoted: list[bool], shell: str) -> tuple[list[str], list[bool]]:
        out_t, out_q = [], []
        i = 0
        while i < len(toks):
            t = toks[i]
            m = None if quoted[i] else re.fullmatch(r"([\d*]?)(>>?|<)(&\d)?(.*)", t)
            if not m:
                out_t.append(t)
                out_q.append(quoted[i])
                i += 1
                continue
            target = None
            if not m.group(3):
                if m.group(4):
                    target = m.group(4)
                elif i + 1 < len(toks):
                    target = toks[i + 1]
                    i += 1
            i += 1
            if m.group(2) == "<" or target is None or target.lower() in ("$null", "nul"):
                continue
            self._target(target, "yozish", shell, write=True)
        return out_t, out_q

    # ----- cmd.exe -----

    def _cmd_var(self, m) -> str:
        name = m.group(1)
        n = name.lower()
        home = str(self.home)
        drive = Path(home).drive
        values = {
            "userprofile": home, "homedrive": drive, "homepath": home[len(drive):],
            "cd": str(self.cwd) if self.cwd is not None else None,
            "systemroot": os.environ.get("SystemRoot") or "C:\\Windows",
            "windir": os.environ.get("windir") or "C:\\Windows",
            "programfiles": os.environ.get("ProgramFiles") or "C:\\Program Files",
            "programfiles(x86)": os.environ.get("ProgramFiles(x86)") or "C:\\Program Files (x86)",
            "programdata": os.environ.get("ProgramData") or "C:\\ProgramData",
            "allusersprofile": os.environ.get("ALLUSERSPROFILE") or "C:\\ProgramData",
            "systemdrive": os.environ.get("SystemDrive") or "C:",
        }
        val = values.get(n)
        return _UNRES if val is None else val.replace("$", _SQ)

    def cmd(self, text: str) -> None:
        text = _norm_ws(text)
        text = re.sub(r"%([^%\s]+)%", self._cmd_var, text.replace("$", _SQ))
        for c in _tokenize_cmd(text):
            toks, _ = self._redirections(c.tokens, c.quoted, "cmd")
            if not toks:
                continue
            if toks[0].startswith("@"):
                toks[0] = toks[0][1:]
                if not toks[0]:
                    continue
            self.command(toks, c.end, "cmd")

    # ----- bitta buyruq (PowerShell va cmd uchun umumiy) -----

    def command(self, toks: list[str], end: str = "", shell: str = "ps") -> None:
        name = _name(toks[0], shell)
        args = toks[1:]
        low = [a.lower().replace(_SQ, "$") for a in args]
        cmdsw = shell == "cmd"

        if name in _SHELLS | {"start-process", "cmd"} and _ENCODED.search(" ".join(low)):
            self.v.add("block", "yashirin (kodlangan) buyruq: -EncodedCommand")
        if name in _BLOCK_CMDS:
            self.v.add("block", f"tizim yoki diskni buzuvchi buyruq: {_show(toks[0])}")
        elif name == "cipher":
            if any(a.startswith("/w") for a in low):
                self.v.add("block", "diskdagi boʻsh joyni oʻchirish (cipher /w)")
            else:
                self.ask("shifrlash (cipher)")
        elif name == "reg":
            if low[:1] == ["delete"]:
                hklm = any(a.startswith(("hklm", "hkey_local_machine")) for a in low)
                self.v.add("block" if hklm else "ask", "tizim reyestridan oʻchirish")
            elif low[:1] != ["query"]:
                self.ask("tizim reyestrini oʻzgartirish")
        elif name in ("set-location", "push-location"):
            self._cd(args, shell)
        elif name == "pop-location":
            self.cwd = None
        elif name == "remove-item":
            named, pos = _parse_args(args, ("path", "literalpath", "filter", "include", "exclude", "credential",
                                            "stream"), cmdsw)
            targets = named.get("path", []) + named.get("literalpath", []) + pos
            if not targets:
                self.ask("oʻchirish (nishon quvurdan yoki koʻrsatilmagan)")
            for t in targets:
                self._target(t, "oʻchirish", shell)
        elif name in ("new-item", "copy-item", "set-content", "add-content", "out-file"):
            self._write_cmd(name, args, shell, toks[0])
        elif name == "move-item":
            self.wrote = True
            named, pos = _parse_args(args, ("path", "literalpath", "destination", "filter", "include", "exclude"),
                                     cmdsw)
            srcs = named.get("path", []) + named.get("literalpath", []) + pos[:1]
            for t in srcs:
                self._target(t, "koʻchirish", shell)
            for d in named.get("destination", []) + pos[1:2]:
                self._target_block_only(d, shell)
            self.ask("koʻchirish")
        elif name == "rename-item":
            self.wrote = True
            named, pos = _parse_args(args, ("path", "literalpath", "newname"), cmdsw)
            for t in named.get("path", []) + named.get("literalpath", []) + pos[:1]:
                self._target(t, "qayta nomlash", shell)
            self.ask("qayta nomlash")
        elif name in ("set-acl", "clear-content", "icacls", "takeown"):
            self._acl_cmd(name, args, shell)
        elif name == "robocopy":
            _, pos = _parse_args(args, (), True)
            if any(a in ("/mir", "/purge") for a in low) and len(pos) >= 2:
                self._target(pos[1], "robocopy /MIR bilan tozalash", shell)
            if any(a in ("/mov", "/move") for a in low) and pos:
                self._target(pos[0], "koʻchirish", shell)
            self.ask("robocopy bilan nusxalash")
        elif name in _NETWORK_CMDS:
            self.ask("tarmoqqa ulanish")
        elif name in _SHELLS:
            self._nested_ps(args)
        elif name == "cmd":
            k = next((j for j, a in enumerate(low) if a in ("/c", "/k", "/r")), None)
            if k is None or k + 1 >= len(args):
                self.ask("cmd (buyruqsiz)")
            else:
                inner = " ".join(args[k + 1:]).replace(_SQ, "$")
                self.nested(lambda: self.cmd(inner))
        elif name in ("python", "py", "python3"):
            self._python_cmd(args)
        elif name in ("pip", "pip3"):
            if low[:1] == ["install"]:
                self.ask("dastur oʻrnatish")
            elif low[:1] not in (["list"], ["show"], ["freeze"]):
                self.ask(f"pip {' '.join(low[:1])}")
        elif name == "git":
            self._git(args)
        elif name == "pytest":
            self._pytest(args, shell)
        elif name == "ruff":
            self._ruff(args, shell)
        elif name in ("winget", "choco") or (name == "npm" and low[:1] in (["i"], ["install"], ["add"])):
            self.ask("dastur oʻrnatish")
        elif name in ("stop-process", "taskkill"):
            self.ask("jarayonni toʻxtatish")
        elif name == "start-process":
            if any(a in ("runas", "-verb:runas") for a in low):
                self.ask("administrator huquqi bilan ishga tushirish")
            self.ask("dastur ishga tushirish (Start-Process)")
        elif name == "set-itemproperty":
            if any(a.startswith(("hklm", "registry::hkey_local_machine")) for a in low):
                self.ask("tizim reyestrini oʻzgartirish")
            self.ask("xususiyatni oʻzgartirish (Set-ItemProperty)")
        elif name == "invoke-expression":
            self.ask("satrni buyruq sifatida bajarish (Invoke-Expression)")
        elif name == "invoke-command":
            self.ask("skript-blokni bajarish (Invoke-Command)")
        elif name == "foreach-object":
            if end not in ("{", "("):
                self.ask("ForEach-Object skript-bloksiz (usul nomi bilan)")
        elif name.startswith(_SAFE_PREFIXES) or name in _SAFE_NAMES:
            pass
        else:
            self.ask(f"nomaʼlum buyruq: {_show(toks[0])}")

    def _target_block_only(self, t: str, shell: str) -> None:
        exp = self.expand(t, shell)
        if exp is None:
            return
        level, reason = self.writable(exp)
        if level == "block":
            self.v.add(level, reason)

    def _cd(self, args: list[str], shell: str) -> None:
        named, pos = _parse_args(args, ("path", "literalpath", "stackname"), shell == "cmd")
        targets = named.get("path", []) + named.get("literalpath", []) + pos
        if not targets:
            return
        t = targets[0]
        if t in ("-", "+"):
            self.cwd = None
            return
        exp = self.expand(t, shell)
        full = self.resolve(exp) if exp is not None else None
        self.cwd = _full(full) if full is not None else None

    def _write_cmd(self, name: str, args: list[str], shell: str, raw: str = "") -> None:
        cmdsw = shell == "cmd"
        if name == "new-item":
            named, pos = _parse_args(args, ("path", "name", "itemtype", "value", "target"), cmdsw)
            kind = (named.get("itemtype") or [""])[0].lower()
            if kind in ("symboliclink", "junction", "hardlink"):
                self.ask("havola (symlink/junction) yaratish")
            is_dir = kind.startswith("dir") or _name(raw, shell) == "new-item" and raw.lower() in ("md", "mkdir")
            paths = named.get("path", []) + pos[:1]
            names = named.get("name", [])
            if not paths:
                paths = ["."] if names else []
            if not paths:
                self.ask("yaratish nishoni koʻrsatilmagan")
            for p in paths:
                for t in [os.path.join(p, nm) for nm in names] or [p]:
                    self._target(t, "yozish", shell, write=True, mkdir=is_dir and "value" not in named)
        elif name == "copy-item":
            named, pos = _parse_args(args, ("path", "literalpath", "destination", "filter", "include", "exclude",
                                            "credential"), cmdsw)
            for d in named.get("destination", []) + pos[1:2] or ["."]:
                self._target(d, "yozish", shell, write=True)
        else:
            named, pos = _parse_args(args, ("path", "literalpath", "filepath", "value", "encoding", "inputobject",
                                            "width", "stream", "delimiter"), cmdsw)
            targets = named.get("path", []) + named.get("literalpath", []) + named.get("filepath", []) + pos[:1]
            if not targets:
                self.ask("yozish nishoni koʻrsatilmagan")
            for t in targets[:1] if not named else targets:
                self._target(t, "yozish", shell, write=True)

    def _acl_cmd(self, name: str, args: list[str], shell: str) -> None:
        verb = "tozalash" if name == "clear-content" else "ruxsat/egalikni oʻzgartirish"
        if name in ("icacls", "takeown"):
            _, pos = _parse_args(args, (), True)
            targets = pos[:1]
        else:
            named, pos = _parse_args(args, ("path", "literalpath", "aclobject", "inputobject", "filter",
                                            "include", "exclude", "stream"), shell == "cmd")
            targets = named.get("path", []) + named.get("literalpath", []) + pos[:1]
        if not targets:
            self.ask(f"{verb} (nishon koʻrsatilmagan)")
        for t in targets:
            self._target(t, verb, shell)
        self.ask(verb)

    _PS_VALUE_FLAGS = frozenset({
        "-executionpolicy", "-ex", "-ep", "-windowstyle", "-w", "-outputformat", "-of", "-inputformat", "-if",
        "-configurationname", "-workingdirectory", "-wd", "-psconsolefile", "-version", "-v", "-settingsfile",
    })

    def _nested_ps(self, args: list[str]) -> None:
        low = [a.lower() for a in args]
        inner = None
        i = 0
        while i < len(args):
            a = low[i]
            if a == "-c" or (len(a) >= 4 and "-command".startswith(a)):
                inner = " ".join(args[i + 1:])
                break
            if a in ("-f", "-file") or (len(a) >= 3 and "-file".startswith(a)):
                self.ask("skript faylini bajarish (-File)")
                return
            if a in self._PS_VALUE_FLAGS:
                i += 2
                continue
            if a.startswith("-"):
                i += 1
                continue
            inner = " ".join(args[i:])
            break
        if not inner or not inner.strip():
            self.ask("ichki PowerShell (buyruqsiz)")
            return
        text = inner.replace(_SQ, "$")
        self.nested(lambda: self.ps(text))

    def _python_cmd(self, args: list[str]) -> None:
        low = [a.lower() for a in args]
        i = 0
        while i < len(args):
            a = low[i]
            if a == "-c":
                code = args[i + 1].replace(_SQ, "$") if i + 1 < len(args) else ""
                self.note_exec("python -c")
                self.nested(lambda c=code: self.python_inline(c))
                return
            if a == "-m":
                mod = low[i + 1:]
                if mod[:2] == ["pip", "install"]:
                    self.ask("dastur oʻrnatish")
                elif mod[:1] == ["pytest"]:
                    self._pytest(args[i + 2:], "ps")
                elif mod[:1] == ["ruff"]:
                    self._ruff(args[i + 2:], "ps")
                elif mod[:2] in (["pip", "list"], ["pip", "show"], ["pip", "freeze"]):
                    pass
                else:
                    self.ask(f"python -m {' '.join(mod[:1])}")
                return
            if a in ("-x", "-w"):
                i += 2
                continue
            if a.startswith("-"):
                i += 1
                continue
            if a.endswith(".py"):
                self._script(args[i])  # skript tarkibi tahlil qilinadi
                return
            break
        self.ask("python (skript koʻrsatilmagan)")

    # ----- skript va test fayllari tarkibi -----

    def _inside_ws(self, raw: str, shell: str = "ps") -> Path | None:
        exp = self.expand(raw, shell)
        full = self.resolve(exp) if exp is not None else None
        if full is None:
            return None
        full = _full(full)
        return full if _inside(full, self.ws) else None

    def _script(self, raw: str) -> None:
        self.note_exec("python skript")
        path = self._inside_ws(raw)
        if path is None or not path.is_file():
            self.ask(f"skript ish papkasida topilmadi (tahlil qilib boʻlmaydi): {_show(raw)}")
            return
        self._analyze_files([path], "skript")

    def _analyze_files(self, files: list[Path], what: str) -> None:
        """Python fayllar va ular import qiladigan ish papkasidagi modullar tarkibini tekshiradi.
        Umumiy limit (shu tekshiruv bo'yicha): 200 fayl / 2 MB — oshsa so'raladi."""
        queue = list(files)
        while queue:
            f = queue.pop(0)
            key = os.path.normcase(str(f))
            if key in self.analyzed:
                continue
            self.analyzed.add(key)
            if len(self.analyzed) > _PYTEST_MAX_FILES:
                self.ask(f"{what}: tahlil qilinadigan fayllar juda koʻp (> {_PYTEST_MAX_FILES})")
                return
            try:
                self.analyzed_bytes += f.stat().st_size
                if self.analyzed_bytes > _SCRIPT_MAX_BYTES:
                    self.ask(f"{what}: tahlil qilinadigan kod hajmi 2 MB dan katta")
                    return
                text = f.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                self.ask(f"{what} faylini oʻqib boʻlmadi: {f}")
                return
            self._pyc_candidates(f)
            imports = self._analyze_one(f, text)
            if imports is not None:
                queue += self._local_imports(f.parent, imports, f.name)

    def _cache_key(self, f: Path, st, text: str) -> tuple:
        # mtime bir xil "tik"da qayta yozilsa ham: o'qilgan matnning xeshi ham kalitda
        return (os.path.normcase(str(_full(f))), st.st_mtime_ns, st.st_size,
                hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest(), len(text), str(self.ws),
                str(self.cwd), str(self.home), str(self.desktop), tuple(str(r) for r in self.extra_roots), self.depth)

    def _recheck(self, lookup: tuple) -> bool:
        kind, name, origin, result = lookup
        o = Path(origin) if origin is not None else None
        if kind == "local":
            return self.local_module(name, o) == result
        return self._mplrc_hits(o) == result

    def _analyze_one(self, f: Path, text: str) -> list | None:
        """Bitta fayl tahlili; natija (path, mtime_ns, size, kontekst) bo'yicha keshlanadi."""
        try:
            key = self._cache_key(f, f.stat(), text)
        except OSError:
            key = None
        hit = _FILE_CACHE.get(key) if key is not None else None
        if hit is not None and all(self._recheck(lk) for lk in hit[5]):
            _FILE_CACHE.move_to_end(key)
            level, reasons, wrote, execs, imports, _ = hit
        else:
            saved_v, saved_wrote, saved_lookups, n_exec = self.v, self.wrote, self._lookups, len(self.execs)
            self.v, self.wrote, self._lookups = Verdict(), False, []
            box: list = []
            try:
                self.nested(lambda: box.append(self.python(text, f.parent)))
            finally:
                sub, wrote, lookups = self.v, self.wrote, self._lookups
                self.v, self.wrote, self._lookups = saved_v, saved_wrote, saved_lookups
            level, reasons = sub.level, [f"{f.name}: {r}" for r in sub.reasons]
            execs = self.execs[n_exec:]
            del self.execs[n_exec:]
            imports = box[0].imports if box and box[0] is not None else None
            if key is not None:
                _FILE_CACHE[key] = (level, reasons, wrote, list(execs), imports, lookups)
                while len(_FILE_CACHE) > _FILE_CACHE_MAX:
                    _FILE_CACHE.popitem(last=False)
        self.v.add(level)
        for r in reasons:
            self.v.add("ok", r)
        self.wrote = self.wrote or wrote
        self.execs += execs
        return imports

    def import_roots(self, origin: Path | None) -> list[Path]:
        """Absolyut import qidiriladigan papkalar (sys.path tartibi): skript papkasi, pytest rootdir/basedir,
        joriy papka, ish papkasi. Hammasi tekshiriladi (birinchi topilgani emas) — soya modul ham tahlil qilinadi."""
        roots = [origin] if origin is not None else []
        roots += self.extra_roots + ([self.cwd] if self.cwd is not None else []) + [self.ws]
        out, seen = [], set()
        for r in roots:
            key = os.path.normcase(str(r))
            if key not in seen and _inside(self._memo_full(r), self.ws):
                seen.add(key)
                out.append(r)
        return out

    def local_module(self, name: str, origin: Path | None) -> bool:
        """name — ish papkasidagi modul/paket (tarkibi import yopilmasida tahlil qilinadi)."""
        found = any(self._isfile(r / f"{name}.py") or self._isdir(r / name) for r in self.import_roots(origin))
        if self._lookups is not None:
            self._lookups.append(("local", name, str(origin) if origin is not None else None, found))
        return found

    def _local_imports(self, origin: Path | None, imports: list[tuple[str, int, list[str]]],
                       label: str = "kod") -> list[Path]:
        """Import → ish papkasidagi modul fayllari (paketlarning __init__.py lari bilan)."""
        roots = self.import_roots(origin)
        out: list[Path] = []
        for mod, level, names in imports:
            parts = mod.split(".") if mod else []
            if level:
                base = origin
                for _ in range(level - 1):
                    base = base.parent if base is not None else None
                found = self._resolve_module(base, parts, names) if base is not None and _inside(base, self.ws) \
                    else None
                if found is None:
                    self.ask(f"nisbiy importni ish papkasida topib boʻlmadi: {'.' * level}{mod} ({label})")
                    continue
                out += found
                continue
            for r in roots:
                found = self._resolve_module(r, parts, names)
                if found:
                    out += found
        return [x for x in (self._memo_full(o) for o in out) if _inside(x, self.ws)]

    def _memo_full(self, p: Path) -> Path:
        key = str(p)
        if key not in self._fsmemo:
            self._fsmemo[key] = _full(p)
        return self._fsmemo[key]

    def _isfile(self, p: Path) -> bool:
        key = "f:" + str(p)
        if key not in self._fsmemo:
            self._fsmemo[key] = p.is_file()
        return self._fsmemo[key]

    def _isdir(self, p: Path) -> bool:
        key = "d:" + str(p)
        if key not in self._fsmemo:
            self._fsmemo[key] = p.is_dir()
        return self._fsmemo[key]

    def _listdir(self, d: Path) -> list[str]:
        key = os.path.normcase(str(d))
        if key not in self._dircache:
            try:
                self._dircache[key] = [e.lower() for e in os.listdir(d)]
            except OSError:
                self._dircache[key] = []
        return self._dircache[key]

    def _artifacts(self, d: Path, name: str) -> None:
        """Manbasiz yoki kompilyatsiya qilingan modul (.pyc/.pyd/.so/.dll) — .py dan oldin yuklanishi mumkin."""
        n = name.lower()
        for e in self._listdir(d):
            if e == f"{n}.pyc" or (e.startswith(n + ".") and e.endswith((".pyd", ".so", ".dll"))):
                self.ask(f"kompilyatsiya qilingan modul fayli (tarkibini tahlil qilib boʻlmaydi): {d / e}")

    def _mplrc_hits(self, origin: Path | None) -> list[str]:
        dirs = {os.path.normcase(str(x)): x for x in (origin, self.cwd) if x is not None}.values()
        return [str(d / "matplotlibrc") for d in dirs if (d / "matplotlibrc").is_file()]

    def matplotlibrc(self, origin: Path | None) -> None:
        """matplotlib import paytida joriy papkadagi matplotlibrc'ni o'qiydi (backend: module://... — import)."""
        hits = self._mplrc_hits(origin)
        if self._lookups is not None:
            self._lookups.append(("mplrc", "", str(origin) if origin is not None else None, hits))
        for h in hits:
            self.ask(f"matplotlibrc fayli (backend/tashqi dastur sozlamasi yuklanadi): {h}")

    def _pyc_candidates(self, f: Path) -> None:
        """f uchun __pycache__ keshlari — oxirida manba bilan solishtiriladi."""
        cache = f.parent / "__pycache__"
        if not self._isdir(cache):
            return
        stem = f.stem.lower()
        for e in self._listdir(cache):
            if e.startswith(stem + ".") and e.endswith(".pyc"):
                self.pyc_pairs.append((f, cache / e))

    def _resolve_module(self, base: Path, parts: list[str], names: list[str]) -> list[Path] | None:
        files: list[Path] = []
        d = base
        for i, part in enumerate(parts):
            self._artifacts(d, part)
            if i == len(parts) - 1 and self._isfile(d / f"{part}.py"):
                files.append(d / f"{part}.py")
                return files
            if self._isfile(d / part / "__init__.py"):
                files.append(d / part / "__init__.py")
            elif not self._isdir(d / part):
                return None
            d = d / part
        if not parts and self._isfile(d / "__init__.py"):
            files.append(d / "__init__.py")
        for n in names:
            self._artifacts(d, n)
            if self._isfile(d / f"{n}.py"):
                files.append(d / f"{n}.py")
            elif self._isfile(d / n / "__init__.py"):
                files.append(d / n / "__init__.py")
        return files if files or parts else None

    def _pytest(self, args: list[str], shell: str) -> None:
        self.note_exec("pytest")
        targets: list[str] = []
        i = 0
        while i < len(args):
            a = args[i]
            al = a.lower()
            name, eq, value = a.partition("=")
            nl = name.lower()
            if al in _PYTEST_SAFE_SWITCHES or re.fullmatch(r"-[vq]+|-r[a-z]*", a, re.IGNORECASE) and not eq:
                i += 1
            elif nl in ("-k", "-m"):
                i += 1 if eq else 2
            elif eq and nl in _PYTEST_SAFE_EQ:
                i += 1
            elif al == "-p" and i + 1 < len(args) and args[i + 1].lower() == "no:cacheprovider":
                i += 2
            elif nl in _PYTEST_WRITE_FLAGS:
                target = value if eq else (args[i + 1] if i + 1 < len(args) else "")
                self._mutate_path(target, shell)
                self.ask(f"pytest parametri: {_show(a)}")
                i += 1 if eq else 2
            elif a.startswith("-"):
                self.ask(f"pytest parametri xavfsiz roʻyxatda yoʻq: {_show(a)}")
                i += 2 if nl in _PYTEST_VALUE_ASK and not eq else 1
            else:
                targets.append(a.split("::")[0])
                i += 1
        files: list[Path] = []
        dirs: list[Path] = []
        for t in targets or ["."]:
            path = self._inside_ws(t, shell)
            if path is None or not path.exists():
                self.ask(f"test nishoni ish papkasida topilmadi: {_show(t)}")
                return
            files += self._package_files_above(path)
            dirs.append(path if path.is_dir() else path.parent)
            if path.is_dir():
                found = self._collect_tests(path)
                if found is None:
                    self.ask(f"test papkasi juda katta (> {_PYTEST_MAX_FILES} test yoki {_WALK_MAX_ENTRIES} element)")
                    return
                files += found
            else:
                files.append(path)
        rootdir = self._pytest_config(dirs[0] if dirs else self.ws)
        unique = sorted({os.path.normcase(str(f)): f for f in files}.values())
        # pytest (prepend rejimi) har test faylining basedir'ini va rootdir'ni sys.path ga qo'shadi
        self.extra_roots += [_pytest_basedir(f) for f in unique] + [rootdir or (dirs[0] if dirs else self.ws)]
        self._analyze_files(unique, "test")

    def _pytest_config(self, start: Path) -> Path | None:
        """pytest konfiguratsiyasi (rootdir): xavfsiz ro'yxatda bo'lmagan kalit → so'raladi. Topilgan papka."""
        d = start
        while True:
            for name in _PYTEST_CONFIGS:
                f = d / name
                if f.is_file():
                    found, risky = _pytest_ini_risky(f)
                    if found:
                        if risky:
                            self.ask(f"pytest konfiguratsiyasi kod yuklashi yoki yigʻishni oʻzgartirishi mumkin: "
                                     f"{f} ({risky})")
                        return d
            if d.parent == d:
                return None
            d = d.parent

    def _package_files_above(self, path: Path) -> list[Path]:
        """Nishondan ish papkasigacha conftest.py va __init__.py (pytest ularni import qiladi)."""
        out, d = [], path if path.is_dir() else path.parent
        while _inside(d, self.ws):
            for name in ("conftest.py", "__init__.py"):
                if (d / name).is_file():
                    out.append(d / name)
            if _same(d, self.ws) or d.parent == d:
                break
            d = d.parent
        return out

    def _collect_tests(self, root: Path) -> list[Path] | None:
        found: list[Path] = []
        visited = 0
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            keep = []
            for d in dirnames:
                full = os.path.join(dirpath, d)
                if (d.startswith(".") or d.lower() in _PYTEST_SKIP_DIRS or d.lower().endswith(".egg")
                        or _is_link(full) or os.path.isfile(os.path.join(full, "pyvenv.cfg"))):
                    continue
                keep.append(d)
            dirnames[:] = keep
            visited += len(dirnames) + len(filenames)
            if visited > _WALK_MAX_ENTRIES:
                return None
            for fn in filenames:
                if fn.endswith(".py") and (fn.startswith("test_") or fn.endswith("_test.py")
                                           or fn in ("conftest.py", "__init__.py")):
                    found.append(Path(dirpath) / fn)
                    if len(found) > _PYTEST_MAX_FILES:
                        return None
        return found

    def _mutate_path(self, raw: str, shell: str) -> None:
        """Yoziladigan/o'chiriladigan papka: himoyalangan → block; ish papkasida → ok; aks holda ask."""
        exp = self.expand(raw, shell)
        if exp is None:
            self.ask(f"nishonni aniqlab boʻlmaydi: {_show(raw)}")
            return
        self.mutate(exp)

    def mutate(self, path: str, src: bool = False) -> None:
        """Fayl tizimini o'zgartirish nishoni. src (ko'chiriladigan manba): himoyalangan/ota-papka → block.
        Manzil: ish papkasi/ish stoli ichida → ok, tizim yoki himoyalangan ildiz (yoki ota-papkasi) → block."""
        if src:
            level, reason = self.guarded(path, "koʻchirish")
            if level == "block":
                self.v.add(level, reason)
                return
        level, reason = self.writable(path)
        if level == "ask":
            g_level, g_reason = self.guarded(path, "qayta yozish")
            if g_level == "block":
                level, reason = g_level, g_reason
        self.v.add(level, reason)

    def _ruff(self, args: list[str], shell: str) -> None:
        self.note_exec("ruff")
        low = [a.lower() for a in args]
        positional: list[str] = []
        i = 0
        while i < len(args):
            a = low[i]
            if a == "--config" or a.startswith("--config="):
                value = args[i][9:] if "=" in a and a.startswith("--config=") else (
                    args[i + 1] if i + 1 < len(args) else "")
                i += 1 if a.startswith("--config=") else 2
                inline = "=" in value and not value.lower().endswith(".toml")
                if not inline and self._inside_ws(value, shell) is None:
                    self.ask(f"ruff --config ish papkasidan tashqarida: {_show(value)}")
                continue
            if not a.startswith("-"):
                positional.append(args[i])
            i += 1
        sub = positional[0].lower() if positional else ""
        if sub not in ("check", "format", "version", "rule", "linter", "config"):
            if sub:
                self.ask(f"ruff {sub}")
            return
        if sub == "format" or "--fix" in low or "--unsafe-fixes" in low:
            for t in positional[1:] or ["."]:
                if self._inside_ws(t, shell) is None:
                    self.ask(f"ruff ish papkasidan tashqaridagi fayllarni oʻzgartiradi: {_show(t)}")

    def _git_path(self, raw: str, base: Path | None) -> Path | None:
        exp = self.expand(raw)
        if exp is None or base is None and not re.match(r"[A-Za-z]:[\\/]", exp):
            return None
        saved, self.cwd = self.cwd, base
        try:
            full = self.resolve(exp)
        finally:
            self.cwd = saved
        return _full(full) if full is not None else None

    def _git(self, args: list[str]) -> None:
        self.note_exec("git")
        base, gitdir = self.cwd, None
        i = 0
        while i < len(args):
            a = args[i]
            al = a.lower()
            flag = next((f for f in ("-C", "--git-dir", "--work-tree") if a == f or a.startswith(f + "=")
                         or (f == "-C" and a.startswith("-C"))), None)
            if flag is not None:
                if a == flag:
                    value = args[i + 1] if i + 1 < len(args) else ""
                    i += 2
                else:
                    value = a[len(flag):].lstrip("=")
                    i += 1
                path = self._git_path(value, base) if value else None
                if path is None or not path.exists() or not self._in_sandbox(path):
                    self.ask(f"git {flag} papkasi aniqlanmadi yoki ish papkasidan tashqarida: {_show(value)}")
                    return
                if flag == "-C":
                    base = path
                elif flag == "--git-dir":
                    gitdir = path
                continue
            if a.startswith("-c") or al.startswith(_GIT_GLOBAL_RISKY):
                self.ask(f"git global parametri (konfiguratsiya/papkani oʻzgartiradi): {_show(a)}")
                return
            if a.startswith("-"):
                i += 1
                continue
            break
        sub = args[i].lower() if i < len(args) else ""
        if sub not in _GIT_SAFE:
            self.ask(f"git {sub}".strip())
            return
        for a in args[i + 1:]:
            if a.lower().startswith(_GIT_ARG_RISKY):
                self.ask(f"git xavfli parametri: {_show(a)}")
        self._git_repo_check(base, gitdir)

    def _git_repo_check(self, base: Path | None, gitdir: Path | None = None) -> None:
        """Repo .git/config va hook'lari: buyruq bajaruvchi sozlama bo'lsa → ask.
        Konfiguratsiyani git'ning o'zi o'qiydi (--list --null) — sarlavhadagi kalit, BOM va h.k. to'g'ri talqin."""
        if gitdir is not None:
            git = gitdir
        else:
            if base is None:
                self.ask("git: joriy papka nomaʼlum")
                return
            d = base
            while not (d / ".git").exists():
                if d.parent == d:
                    return  # repo yo'q — git o'zi xato beradi
                d = d.parent
            git = d / ".git"
        if not git.is_dir():
            self.ask(f"git papkasi boshqa joyga yoʻnaltirilgan yoki topilmadi (gitdir): {git}")
            return
        for cfg in (git / "config", git / "config.worktree"):
            if cfg.is_file():
                entries = _git_config_list(cfg)
                risky = "git bilan oʻqib boʻlmadi" if entries is None else _git_config_risky(entries)
                if risky:
                    self.ask(f"git konfiguratsiyasi buyruq bajarishi mumkin: {risky}")
        self._gitattributes(git.parent if gitdir is None else None, git)
        hooks = git / "hooks"
        try:
            active = [h.name for h in hooks.iterdir() if h.is_file() and not h.name.endswith(".sample")]
        except OSError:
            active = []
        if active:
            self.ask(f"git hook'lari mavjud: {', '.join(sorted(active)[:5])}")

    def _gitattributes(self, worktree: Path | None, git: Path) -> None:
        """.gitattributes (har papkada) va .git/info/attributes: filter=/diff=/merge= drayveri → ask
        (drayver konfiguratsiyasi tashqi buyruq bo'lishi mumkin; o'rnatilgan diff/merge nomlari bundan mustasno)."""
        files = [git / "info" / "attributes"]
        if worktree is not None:
            visited = 0
            for dirpath, dirnames, filenames in os.walk(worktree, followlinks=False):
                keep = []
                for d in dirnames:
                    full = os.path.join(dirpath, d)
                    if d.lower() in (".git", "node_modules", "__pycache__") or _is_link(full) or os.path.isfile(
                            os.path.join(full, "pyvenv.cfg")):
                        continue
                    keep.append(d)
                dirnames[:] = keep
                visited += len(dirnames) + len(filenames)
                if visited > _WALK_MAX_ENTRIES:
                    self.ask("git: .gitattributes qidirish uchun papka juda katta")
                    return
                if ".gitattributes" in filenames:
                    files.append(Path(dirpath) / ".gitattributes")
        for f in files:
            if not f.is_file():
                continue
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                self.ask(f"git atributlar faylini oʻqib boʻlmadi: {f}")
                continue
            for m in re.finditer(r"(?<![\w-])(filter|diff|merge)=(\S+)", text):
                kind, name = m.group(1), m.group(2).lower()
                if (kind == "diff" and name in _GIT_BUILTIN_DIFF) or (kind == "merge" and name in _GIT_BUILTIN_MERGE):
                    continue
                self.ask(f"git atributi tashqi drayverni chaqirishi mumkin: {kind}={m.group(2)} ({f})")
                break

    # ----- Python -----

    def python(self, code: str, origin: Path | None = None) -> _PyChecker | None:
        try:
            tree = ast.parse(code)
        except (SyntaxError, ValueError):
            self.ask("kodni tahlil qilib boʻlmadi (sintaksis xatosi)")
            return None
        checker = _PyChecker(self, origin)
        checker.visit(tree)
        return checker

    def python_inline(self, code: str) -> None:
        """run_python / python -c: kod va u import qiladigan ish papkasidagi modullar (joriy papkadan)."""
        checker = self.python(code, self.cwd)
        if checker is not None:
            files = self._local_imports(self.cwd, checker.imports)
            if files:
                self._analyze_files(files, "import qilingan modul")


def check_powershell(command: str, cwd: Path, workspace: Path) -> Verdict:
    a = _Analyzer(cwd, workspace)
    a.ps(command)
    return a.finish()


def check_python(code: str, cwd: Path, workspace: Path) -> Verdict:
    a = _Analyzer(cwd, workspace)
    a.python_inline(code)
    return a.finish()


def check_pytest(path: str, args: str, cwd: Path, workspace: Path) -> Verdict:
    """run_tests asbobi: pytest <args> <path> papkasida — test fayllari tarkibi tahlil qilinadi."""
    a = _Analyzer(cwd, workspace)
    root = a.resolve(path or ".")
    a.cwd = _full(root) if root is not None else None
    if a.cwd is None or not _inside(a.cwd, a.ws):
        a.ask(f"test papkasi ish papkasidan tashqarida: {path}")
        return a.v
    try:
        tokens = [t.strip("\"'") for t in shlex.split(args or "", posix=False)]
    except ValueError:
        a.ask("pytest argumentlarini tahlil qilib boʻlmadi")
        return a.v
    a._pytest(tokens, "ps")
    return a.finish()


def _in_dotgit(full: Path) -> bool:
    return any(part.lower() == ".git" for part in full.parts)


def _is_link(path: str) -> bool:
    """Symlink yoki junction/reparse nuqta — pytest papka yurishida kirilmaydi."""
    try:
        st = os.lstat(path)
    except OSError:
        return True
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)


def _is_code_artifact(full: Path) -> bool:
    return full.suffix.lower() in _CODE_ARTIFACT_EXTS or any(p.lower() == "__pycache__" for p in full.parts)


def _pytest_basedir(f: Path) -> Path:
    """pytest prepend rejimi: __init__.py bo'lmagan birinchi ota-papka sys.path ga qo'shiladi."""
    d = f.parent
    while (d / "__init__.py").is_file() and d.parent != d:
        d = d.parent
    return d


_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # fon serverda git/python konsol oynasi ochmasin


def _git_exe() -> str | None:
    return shutil.which("git")


def _git_config_list(cfg: Path) -> list[tuple[str, str]] | None:
    """git config --file <cfg> --list --null; git yo'q, xato yoki 5 s dan oshsa → None."""
    exe = _git_exe()
    if not exe:
        return None
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    try:
        r = subprocess.run([exe, "config", "--file", str(cfg), "--list", "--null"], capture_output=True,
                           stdin=subprocess.DEVNULL, timeout=5, env=env, cwd=tempfile.gettempdir(), check=False,
                           creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if r.returncode != 0:
        return None
    out = []
    for entry in r.stdout.split(b"\0"):
        if entry:
            key, _, val = entry.partition(b"\n")
            out.append((key.decode("utf-8", "replace").lower(), val.decode("utf-8", "replace")))
    return out


def _git_config_risky(entries: list[tuple[str, str]]) -> str | None:
    for key, val in entries:
        if "ext::" in val.lower() or val.lower().startswith("fd::"):
            return f"{key} = {val[:40]}"
        if key.startswith("alias."):
            if val.lstrip().startswith("!"):
                return f"{key} (qobiq buyrugʻi)"
            continue  # oddiy git alias — boshqa git buyrug'i
        if any(fnmatch.fnmatchcase(key, pat) for pat in _GIT_RISKY_KEYS):
            return key
        if not any(fnmatch.fnmatchcase(key, pat) for pat in _GIT_SAFE_KEYS):
            return f"{key} (xavfsiz roʻyxatda yoʻq)"
    return None


# marshal (pickle emas) kod obyektini faqat yaratadi, bajarmaydi; buzilgan ma'lumot bo'lsa ham alohida -I jarayonda
_PYC_VERIFY = r"""
import ast, importlib.util, json, marshal, os, sys
res = []
for src, pyc in json.load(sys.stdin):
    ok = False
    try:
        name = os.path.basename(pyc).lower()
        data = open(pyc, "rb").read()
        source = open(src, "rb").read()
        tag = sys.implementation.cache_tag
        # sarlavha (vaqt yoki xesh asosida) muhim emas: kod obyekti manbadan olingani bilan solishtiriladi
        if data[:4] == importlib.util.MAGIC_NUMBER and (".%s." % tag in name or ".%s-" % tag in name):
            if "-pytest-" in name:
                from _pytest.assertion.rewrite import PYTEST_TAG, rewrite_asserts
                if (PYTEST_TAG.lower() + ".pyc") in name:
                    tree = ast.parse(source, filename=src)
                    rewrite_asserts(tree, source, src, None)
                    co = compile(tree, src, "exec", dont_inherit=True)
                    ok = marshal.loads(data[16:]) == co
            else:
                opt = 0
                for n in (1, 2):
                    if ".opt-%d." % n in name:
                        opt = n
                co = compile(source, src, "exec", dont_inherit=True, optimize=opt)
                ok = marshal.loads(data[16:]) == co
    except Exception:
        ok = False
    res.append(ok)
print(json.dumps(res))
"""


_FILE_CACHE: OrderedDict = OrderedDict()  # fayl tahlili natijalari (LRU)
_FILE_CACHE_MAX = 2000
_PYC_CACHE: OrderedDict = OrderedDict()  # (manba, kesh) holati → tekshiruv natijasi (LRU)


def _pyc_key(src: Path, pyc: Path) -> tuple | None:
    try:
        a, b = src.stat(), pyc.stat()
        sha = (hashlib.sha256(src.read_bytes()).hexdigest(), hashlib.sha256(pyc.read_bytes()).hexdigest())
    except OSError:
        return None
    return (os.path.normcase(str(src)), a.st_mtime_ns, a.st_size, os.path.normcase(str(pyc)), b.st_mtime_ns,
            b.st_size, sha, sys.executable)


def _untrusted_pycs(pairs: list[tuple[Path, Path]]) -> list[tuple[Path, Path]]:
    """Keshdagi natijalar ishlatiladi; qolganlari alohida jarayonda tekshiriladi."""
    uniq = list({(os.path.normcase(str(a)), os.path.normcase(str(b))): (a, b) for a, b in pairs}.values())
    keys = [_pyc_key(a, b) for a, b in uniq]
    todo = [pair for pair, k in zip(uniq, keys, strict=True) if k is None or k not in _PYC_CACHE]
    bad = set(map(id, _verify_pycs(todo))) if todo else set()
    out = []
    for pair, k in zip(uniq, keys, strict=True):
        if k is not None and k in _PYC_CACHE:
            ok = _PYC_CACHE[k]
            _PYC_CACHE.move_to_end(k)
        else:
            ok = id(pair) not in bad
            if k is not None:
                _PYC_CACHE[k] = ok
                while len(_PYC_CACHE) > _FILE_CACHE_MAX:
                    _PYC_CACHE.popitem(last=False)
        if not ok:
            out.append(pair)
    return out


def _verify_pycs(pairs: list[tuple[Path, Path]]) -> list[tuple[Path, Path]]:
    """__pycache__ keshi manbaning o'zidan kompilyatsiya qilingan kod bilan bir xilmi (alohida jarayonda,
    marshal ishonchsiz ma'lumotni shu jarayonda yuklamaydi). Tekshirib bo'lmasa — hammasi ishonchsiz."""
    uniq = pairs
    try:
        r = subprocess.run([sys.executable, "-I", "-c", _PYC_VERIFY], input=json.dumps([[str(a), str(b)]
                           for a, b in uniq]).encode(), capture_output=True, timeout=20, cwd=tempfile.gettempdir(),
                           check=False, creationflags=_NO_WINDOW)
        flags = json.loads(r.stdout.decode() or "null")
    except (OSError, subprocess.SubprocessError, ValueError):
        flags = None
    if not isinstance(flags, list) or len(flags) != len(uniq):
        return uniq
    return [pair for pair, ok in zip(uniq, flags, strict=True) if ok is not True]


def _ini_values(v) -> list[str]:
    if isinstance(v, list):
        return [str(x) for x in v]
    return [x.strip() for x in str(v).splitlines() if x.strip()]


def _pytest_ini_risky(f: Path) -> tuple[bool, str]:
    """(bu fayl pytest konfiguratsiyasimi, xavfli kalit yoki xato). Kalitlar allowlist bo'yicha."""
    name = f.name.lower()
    try:
        if name in ("pytest.toml", ".pytest.toml"):
            data = tomllib.loads(f.read_text(encoding="utf-8"))
            opts = data.get("pytest", {})
            if not isinstance(opts, dict):
                return True, "[pytest] jadval emas"
            if set(data) - {"pytest"}:
                return True, "nomaʼlum jadval"
        elif name == "pyproject.toml":
            data = tomllib.loads(f.read_text(encoding="utf-8"))
            tool = data.get("tool", {}).get("pytest")
            if tool is None:
                return False, ""
            if not isinstance(tool, dict):
                return True, "[tool.pytest] jadval emas"
            opts = {k: v for k, v in tool.items() if k != "ini_options"}
            ini = tool.get("ini_options", {})
            if not isinstance(ini, dict):
                return True, "ini_options jadval emas"
            opts.update(ini)
        else:
            cp = configparser.ConfigParser(interpolation=None, strict=False)
            cp.read_string(f.read_text(encoding="utf-8"))
            section = {"tox.ini": "pytest", "setup.cfg": "tool:pytest"}.get(name, "pytest")
            if not cp.has_section(section):
                return name in ("pytest.ini", ".pytest.ini"), ""
            opts = {k: cp.get(section, k) for k in cp.options(section)}
    except (OSError, UnicodeDecodeError, ValueError, configparser.Error, tomllib.TOMLDecodeError) as e:
        return True, f"oʻqib boʻlmadi: {type(e).__name__}"
    risky = sorted(k for k in (str(k).lower() for k in opts) if k not in _PYTEST_SAFE_INI)
    for spec in _ini_values(opts.get("filterwarnings", [])):
        parts = spec.split(":")
        if len(parts) > 2 and "." in parts[2]:  # kategoriya modul nomi bilan — import qilinadi
            risky.append(f"filterwarnings ({parts[2].strip()})")
    return True, ", ".join(risky)


# ---------- Python ----------
#
# Arxitektura: ALLOWLIST. Avto rejimda "ok" faqat agar
# - har bir import xavfsiz modullar ro'yxatida (yoki ish papkasidagi modul — tarkibi tahlil qilinadi);
# - os/sys/shutil/subprocess — faqat ma'lum xavfsiz atributlar (qolgani tahlil + ask);
# - dinamik kod/introspeksiya (eval, getattr, __dunder__, freym atributlari...) yo'q;
# - ruxsat etilgan modullarning xavfli kirish nuqtalari (pandas.read_pickle, numpy.load, .eval/.query...) yo'q.
# Halokatli amal (rmtree uy papkasi, format...) baribir aniqlanadi — block ask'dan ustun.

_DELETE_FUNCS = {"os.remove", "os.unlink", "os.rmdir", "os.removedirs", "shutil.rmtree"}
_DELETE_ATTRS = {"unlink", "rmdir", "rmtree"}
_SHELL_FUNCS = {
    "subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output",
    "subprocess.Popen", "subprocess.getoutput", "subprocess.getstatusoutput", "os.system", "os.popen",
}
_COPY_FUNCS = {
    "shutil.copy", "shutil.copy2", "shutil.copyfile", "shutil.copytree", "shutil.copymode", "shutil.copystat",
    "shutil.move",
}
_RENAME_FUNCS = {"os.rename", "os.replace", "os.renames"}
_MKDIR_FUNCS = {"os.makedirs", "os.mkdir"}
_PATH_WRITE_ATTRS = {"write_text", "write_bytes", "touch", "mkdir"}
_PATH_LINK_ATTRS = {"symlink_to", "hardlink_to"}
_HANDLED_FUNCS = _DELETE_FUNCS | _SHELL_FUNCS | _COPY_FUNCS | _RENAME_FUNCS | _MKDIR_FUNCS | {"os.chdir"}
_ALWAYS_ASK_FUNCS = _SHELL_FUNCS | _RENAME_FUNCS | {"os.chdir"}  # tahlil qilinadi va baribir so'raladi

# xavfsiz modullar (ledger ruling) + kod bajarmaydigan yordamchilar va test fayllari uchun pytest/unittest
_SAFE_IMPORTS = frozenset({
    "math", "cmath", "statistics", "decimal", "fractions", "random", "json", "csv", "re", "string", "textwrap",
    "datetime", "calendar", "time", "collections", "itertools", "heapq", "bisect", "dataclasses", "enum",
    "typing", "pathlib", "numpy", "pandas", "matplotlib", "sympy", "scipy", "openpyxl", "docx", "pptx", "PIL",
    "duckdb", "pprint", "unicodedata", "hashlib", "base64", "uuid", "zoneinfo",
    "copy", "abc", "numbers", "array", "pytest", "unittest", "__future__",
})
_ANALYZED_IMPORTS = frozenset({"os", "sys", "shutil", "subprocess"})
_OS_OK = frozenset({
    "os.path", "os.getcwd", "os.listdir", "os.scandir", "os.walk", "os.environ", "os.environ.get",
    "os.getenv", "os.sep", "os.linesep", "os.name", "os.pathsep", "os.curdir", "os.pardir", "os.extsep",
    "os.devnull",
})
# os.path — faqat oxirgi bo'g'in toza funksiya bo'lsa (os.path.os.system — xavfli)
_SAFE_OS_PATH = {
    "join", "exists", "isdir", "isfile", "basename", "dirname", "abspath", "splitext", "getsize", "normpath",
    "expanduser", "relpath", "isabs", "split", "getmtime", "lexists", "sep",
}
_SYS_OK = frozenset({
    "sys.argv", "sys.exit", "sys.stdout", "sys.stderr", "sys.stdin", "sys.version", "sys.version_info",
    "sys.platform", "sys.maxsize", "sys.float_info",
})
_SYS_PREFIXES = ("sys.stdout.", "sys.stderr.", "sys.stdin.", "sys.version_info.", "sys.float_info.")
_SHUTIL_OK = frozenset({"shutil.copyfileobj"})
# ruxsat etilgan modullarning xavfli qismlari (prefiks)
_DENY_DOTTED = (
    "numpy.load", "numpy.f2py", "numpy.distutils", "numpy.ctypeslib", "numpy.testing", "numpy.lib.format",
    "numpy.lib.npyio", "pandas.read_pickle", "pandas.read_hdf", "pandas.HDFStore", "pandas.eval",
    "pandas.set_option", "pandas.option_context", "pandas.options", "typing.get_type_hints", "typing.ForwardRef",
    "sympy.sympify", "sympy.parse_expr", "sympy.parsing", "sympy.lambdify", "sympy.utilities", "sympy.external",
    "sympy.testing", "sympy.preview", "sympy.printing.preview", "sympy.init_session", "sympy.interactive",
    "matplotlib.animation", "matplotlib.rc", "matplotlib.rc_file", "matplotlib.rc_context",
    "matplotlib.rcParams.update", "matplotlib.pyplot.rc", "matplotlib.pyplot.rc_context",
    "matplotlib.pyplot.rcParams.update", "scipy.datasets", "scipy.LowLevelCallable", "PIL.ImageShow",
    "PIL.ImageMath", "PIL.EpsImagePlugin", "PIL.ImageGrab", "pytest.main", "pytest.importorskip",
    "pytest.register_assert_rewrite", "unittest.mock", "unittest.TestLoader", "unittest.defaultTestLoader",
    "unittest.main", "duckdb.install_extension", "duckdb.load_extension",
)
# yulduzcha import (from numpy import *) bilan kelgan xavfli nomlar
_STAR_DENY = {
    "numpy": {"load"}, "pandas": {"read_pickle", "read_hdf", "eval", "set_option", "option_context"},
    "typing": {"get_type_hints", "ForwardRef"},
    "sympy": {"sympify", "parse_expr", "lambdify", "preview", "init_session"}, "pytest": {"main", "importorskip"},
    "unittest": {"main", "mock", "TestLoader"},
}
# har qanday zanjirda (obyektdan ham) xavfli modul bo'g'ini: glob.os, random._os, x.pickle
_DANGER_SEGMENTS = {
    "os": "os", "_os": "os", "nt": "os", "posix": "os", "shutil": "shutil", "_shutil": "shutil",
    "subprocess": "subprocess", "_subprocess": "subprocess", "sys": "sys", "_sys": "sys", "ctypes": "ctypes",
    "_ctypes": "ctypes", "winreg": "winreg", "_winreg": "winreg", "importlib": "importlib", "_imp": "importlib",
    "builtins": "builtins", "__builtin__": "builtins",
    **{m: m for m in ("pickle", "_pickle", "cPickle", "marshal", "shelve", "runpy", "pydoc", "timeit", "cProfile",
                      "_lsprof", "zipimport", "webbrowser", "codeop", "pdb", "bdb", "pty", "_posixsubprocess",
                      "_winapi", "msvcrt", "fileinput", "codecs", "_io", "multiprocessing", "_thread")},
}
# modul zanjirida (np.lib.x, pd.io.y): ruxsat etilmagan har qanday stdlib moduli nomi
_BENIGN_SEGMENTS = {"select", "trace", "signal", "types", "token", "string", "array", "copy"}
_MODULE_DANGER_SEGMENTS = frozenset(sys.stdlib_module_names) - _SAFE_IMPORTS - _BENIGN_SEGMENTS
_SAFE_SUBMODULES = ("scipy.io", "pandas.api.types")
_DANGEROUS_NAMES = {
    "eval", "exec", "compile", "__import__", "getattr", "setattr", "delattr", "vars", "globals", "locals",
    "__builtins__", "breakpoint", "input", "help",
}
_OK_DUNDER_NAMES = {"__name__", "__file__", "__doc__", "__all__", "__version__", "__author__"}
_OK_DUNDER_ATTRS = {"__init__", "__name__", "__qualname__", "__doc__"}
# har qanday obyektda xavfli atribut/usul nomlari (chaqiruv yoki havola)
_DENY_ATTRS = {
    "eval", "query", "unsafe_eval", "lambda_eval", "read_pickle", "to_pickle", "runsource", "runcode",
    "interact", "pipepager", "tempfilepager", "run_path", "run_module", "runctx", "runcall", "attrgetter",
    "methodcaller", "load_module", "exec_module", "import_module", "startfile", "system", "popen", "putenv",
    "kill", "killpg", "chmod", "lchmod", "chown", "lchown", "install_extension", "load_extension",
    "loadTestsFromName", "loadTestsFromNames", "discover", "syspath_prepend", "get_field", "get_value",
    "f_globals", "f_locals", "f_builtins", "f_back", "f_code", "gi_frame", "cr_frame", "ag_frame", "tb_frame",
    "gi_code", "cr_code", "ag_code", "co_code", "set_option", "option_context",
}
# satr sifatida berilgan xavfli nom (df.apply('eval'), getattr orqali usul tanlash)
_DENY_STRINGS = {
    "eval", "exec", "query", "system", "popen", "read_pickle", "to_pickle", "getattr", "setattr", "compile",
    "runsource", "pipepager", "attrgetter", "methodcaller", "startfile", "unsafe_eval", "load_module",
    "import_module",
}
_URL_RE = re.compile(r"^\s*[a-zA-Z][a-zA-Z0-9+.-]*://")
_DUNDER_STR_RE = re.compile(r"__(?!main__)\w+__")
# faylga yozuvchi usullar: birinchi argument (yoki shu kalitlar) — yo'l
_WRITER_ATTRS = {
    "savefig", "to_csv", "to_excel", "to_json", "to_parquet", "to_html", "to_markdown", "to_feather", "to_stata",
    "to_latex", "to_xml", "to_hdf", "to_orc", "save", "savetxt", "savez", "savez_compressed", "tofile", "to_file",
    "imsave", "imwrite", "savemat", "write_image", "write_html", "memmap", "ExcelWriter",
}
_WRITER_DOTTED = {"scipy.io.wavfile.write"}
_WRITER_KWARGS = ("path", "path_or_buf", "buf", "fname", "file", "filename", "excel_writer", "output", "fp", "f",
                  "target", "file_name", "path_or_buffer", "fid", "path_or_stream", "where", "uri")
# yozuvchi NOMI bo'yicha (fail-closed): har qanday obyektda shu nom bilan boshlangan usul — yo'l argumenti tekshiriladi
_WRITER_NAME_RE = re.compile(r"(?i)^(write|save|dump|to_|export|mmwrite|savez|savetxt|tofile|netcdf_file|"
                             r"excelwriter|imwrite|imsave)")
# nomi mos, lekin fayl yo'li olmaydi (fayl obyekti yoki toza o'giruvchi)
_WRITER_PURE = {
    "write", "writelines", "writer", "writerow", "writerows", "writeheader", "dumps", "to_datetime", "to_numeric",
    "to_timedelta", "to_offset", "to_period", "to_timestamp", "to_dict", "to_numpy", "to_list", "to_frame",
    "to_records", "to_series", "to_flat_index", "to_pydatetime", "to_tuples", "to_dense", "to_coo", "to_df",
    "to_arrow_table", "to_pandas", "to_arrow", "to_julian_date", "to_native_types",
}
_WRITER_ASK = {"to_sql", "to_clipboard", "to_gbq"}  # bazaga/buferga — nishonni tekshirib bo'lmaydi
_WRITER_FILEOBJ = {"json.dump"}  # nishon — open() natijasi (u alohida tekshiriladi)
_STAR_OK_CALLEES = {
    "print", "max", "min", "sum", "zip", "list", "tuple", "set", "frozenset", "dict", "sorted", "range", "len",
    "any", "all", "enumerate", "map", "filter", "str", "int", "float", "complex", "bool", "abs", "round",
    "divmod", "pow", "isinstance", "issubclass", "super", "reversed", "iter", "next",
}
_MPL_BACKENDS = {"Agg", "agg", "SVG", "svg", "PDF", "pdf", "PS", "ps", "TkAgg", "tkagg"}
_SQL_ATTRS = {"sql", "execute", "executemany", "from_query"}
_SQL_RISKY = re.compile(r"(?i)\b(copy|export|attach|detach|install|load|pragma|set|reset|call|import|secret|"
                        r"checkpoint|create\s+(?:or\s+replace\s+)?(?:macro|function|secret))\b|://|;")
# sympy: satr argumentlari sympify → eval orqali bajariladi; satr manbalari so'raladi
_SYMPY_NAME_FUNCS = {"symbols", "Symbol", "Function", "Dummy", "var", "Wild", "IndexedBase", "Idx", "MatrixSymbol"}
_SYMPY_NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:[\s,:]+[A-Za-z][A-Za-z0-9_]*)*[\s,]*")
_SYMPY_BAD_NAMES = {"eval", "exec", "open", "getattr", "setattr", "delattr", "compile", "input", "globals",
                    "locals", "vars", "breakpoint", "help", "import"}
_SYMPY_STR_FUNCS = {"str", "repr", "format", "ascii", "chr", "bytes", "bytearray", "hex", "oct", "bin", "open",
                    "input"}
_SYMPY_STR_ATTRS = {"join", "format", "format_map", "replace", "decode", "encode", "translate", "read",
                    "read_text", "read_bytes", "readline", "readlines", "iterdir", "glob", "rglob", "listdir",
                    "scandir", "walk", "getenv", "load", "loads", "read_csv", "read_excel", "read_json",
                    "read_table", "reader", "DictReader", "upper", "lower", "title", "capitalize", "swapcase",
                    "strip", "lstrip", "rstrip", "zfill", "ljust", "rjust", "center", "casefold", "removeprefix",
                    "removesuffix"}
_PATH_CTORS = {"Path", "PurePath", "WindowsPath", "PureWindowsPath"}


def _canon(dotted: str | None, module_chain: bool = False) -> str | None:
    """Zanjirdagi oxirgi xavfli modul bo'g'inidan boshlab: os.path.os.system → os.system, glob.os → os.
    Modul zanjirida (np.lib.npyio.pickle) ruxsat etilmagan stdlib nomi ham ildiz bo'ladi."""
    if not dotted:
        return dotted
    parts = dotted.split(".")
    for i in range(len(parts) - 1, -1, -1):
        if parts[i] in _DANGER_SEGMENTS:
            return ".".join([_DANGER_SEGMENTS[parts[i]], *parts[i + 1:]])
        if module_chain and i > 0 and parts[i] in _MODULE_DANGER_SEGMENTS:
            prefix = ".".join(parts[:i + 1])
            if not any(prefix == s or prefix.startswith(s + ".") for s in _SAFE_SUBMODULES):
                return ".".join(parts[i:])
    return dotted


def _writer_name(name: str | None) -> bool:
    return bool(name) and name not in _WRITER_PURE and (name in _WRITER_ATTRS or bool(_WRITER_NAME_RE.match(name)))


def _is_dunder(name: str) -> bool:
    return len(name) > 4 and name.startswith("__") and name.endswith("__")


class _PyChecker(ast.NodeVisitor):
    def __init__(self, analyzer: _Analyzer, origin: Path | None = None):
        self.a = analyzer
        self.origin = origin  # kod joylashgan papka (import qidirish uchun)
        self.names: dict[str, str] = {}  # mahalliy nom → to'liq nom (import os as o → o: os)
        self.modules: set[str] = set()  # "import X" bilan bog'langan nomlar (modul obyekti)
        self.local_mods: set[str] = set()  # ish papkasidagi modul ildizlari (tarkibi tahlil qilinadi)
        self.star: set[str] = set()  # yulduzcha import qilingan modul ildizlari
        self.called: set[int] = set()  # Call.func bo'lgan tugunlar
        self.inner: set[int] = set()  # atribut zanjirining ichki bo'g'inlari
        self.paths: dict[str, str] = {}  # bir marta tayinlangan nom → statik yo'l (p = Path('a'))
        self.single: set[str] = set()  # faqat bir marta tayinlanadigan nomlar
        self.bound: set[str] = set()  # modulda bog'langan barcha nomlar
        self.imports: list[tuple[str, int, list[str]]] = []  # (modul, nisbiy daraja, nomlar)
        self.docstrings: set[int] = set()
        self.sympy = False
        self.duckdb = False
        self.defs: set[str] = set()  # shu kodda aniqlangan funksiya/klasslar (tanasi ham tahlil qilinadi)

    def ask(self, reason: str) -> None:
        self.a.ask(reason)

    # ----- modul darajasi -----

    def visit_Module(self, node):
        counts: dict[str, int] = {}

        def bind(name):
            if name:
                counts[name] = counts.get(name, 0) + 1

        # har qanday bog'lash shakli sanaladi: faqat bitta oddiy Assign bo'lsa nom statik yo'l bo'la oladi
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
                bind(n.id)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                bind(n.name)
                self.defs.add(n.name)
            elif isinstance(n, ast.arg):
                bind(n.arg)
            elif isinstance(n, ast.ExceptHandler):
                bind(n.name)
            elif isinstance(n, ast.alias):
                bind((n.asname or n.name).split(".")[0])
            elif isinstance(n, (ast.MatchAs, ast.MatchStar)):
                bind(n.name)
            elif isinstance(n, ast.MatchMapping):
                bind(n.rest)
            elif isinstance(n, (ast.Global, ast.Nonlocal)):
                for g in n.names:
                    bind(g)
                    bind(g)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body:
                first = n.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                    self.docstrings.add(id(first.value))
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""]
                roots = {m.split(".")[0] for m in mods}
                self.sympy |= "sympy" in roots
                self.duckdb |= "duckdb" in roots
        self.single = {k for k, v in counts.items() if v == 1}
        self.bound = set(counts)
        self.generic_visit(node)
        if self.sympy:
            self._sympy_strings(node)

    def visit_Assign(self, node):
        self.generic_visit(node)
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id in self.single:
            path = self._static_path(node.value)
            if path is not None:
                self.paths[node.targets[0].id] = path

    # ----- importlar -----

    def _import_root(self, module: str) -> None:
        """Import qilinadigan modul ildizi: xavfsiz ro'yxat, tahlil qilinadigan (os/sys/...) yoki ish papkasida."""
        root = module.split(".")[0]
        if root in ("matplotlib",):
            self.a.matplotlibrc(self.origin)
        if root in _ANALYZED_IMPORTS:
            if root == "subprocess":
                self.ask("tashqi jarayon moduli (subprocess)")
            return
        if root in _SAFE_IMPORTS:
            reason = self._module_reason(module)
            if reason:
                self.ask(reason)
            return
        if self.a.local_module(root, self.origin):
            self.local_mods.add(root)
            return
        self.ask(f"modul xavfsiz roʻyxatda yoʻq: {module}")

    def visit_Import(self, node):
        self.a.note_exec("import")
        for a in node.names:
            self.imports.append((a.name, 0, []))
            local = (a.asname or a.name).split(".")[0]
            self.names[local] = a.name if a.asname else a.name.split(".")[0]
            self.modules.add(local)
            self._import_root(a.name)

    def visit_ImportFrom(self, node):
        self.a.note_exec("import")
        mod = node.module or ""
        level = node.level or 0
        self.imports.append((mod, level, [a.name for a in node.names if a.name != "*"]))
        if not level:
            self._import_root(mod)
        root = mod.split(".")[0]
        for a in node.names:
            if a.name == "*":
                if level or root not in _SAFE_IMPORTS:
                    self.ask(f"yulduzcha import: from {'.' * level}{mod} import *")
                self.star.add(root)
                continue
            self.names[a.asname or a.name] = f"{mod}.{a.name}" if mod else a.name
            if level:  # nisbiy import — ish papkasidagi modul (yopilmada tahlil qilinadi)
                self.local_mods.add((mod or a.name).split(".")[0])
                continue
            dotted = _canon(f"{mod}.{a.name}", module_chain=True)
            if _is_dunder(a.name):
                self.ask(f"ichki tuzilmani import qilish: {a.name}")
            elif dotted not in _HANDLED_FUNCS:
                reason = self._module_reason(dotted)
                if reason:
                    self.ask(reason)

    # ----- modul havolalari -----

    def _module_reason(self, dotted: str) -> str | None:
        """Modul zanjiri (import qilingan nomdan): None — ruxsat; aks holda so'rash sababi."""
        parts = dotted.split(".")
        root = parts[0]
        if root == "os":
            if dotted in _OS_OK or dotted in _HANDLED_FUNCS:
                return None
            if len(parts) == 3 and parts[1] == "path" and parts[2] in _SAFE_OS_PATH:
                return None
            return f"os funksiyasi xavfsiz roʻyxatda yoʻq: {dotted}"
        if root == "sys":
            if dotted in _SYS_OK or dotted.startswith(_SYS_PREFIXES):
                return None
            return f"sys atributi xavfsiz roʻyxatda yoʻq: {dotted}"
        if root == "shutil":
            if dotted in _SHUTIL_OK or dotted in _HANDLED_FUNCS:
                return None
            return f"shutil funksiyasi xavfsiz roʻyxatda yoʻq: {dotted}"
        if root == "subprocess":
            return None if dotted in _SHELL_FUNCS else f"tashqi jarayon moduli: {dotted}"
        if root in _SAFE_IMPORTS:
            if any(p.startswith("_") and not _is_dunder(p) for p in parts[1:]):
                return f"modulning ichki (yopiq) qismi: {dotted}"
            for d in _DENY_DOTTED:
                if dotted == d or dotted.startswith(d + "."):
                    return f"xavfli funksiya (kod yoki fayl yuklaydi): {dotted}"
            return None
        if root in self.local_mods:
            return None
        return f"modul xavfsiz roʻyxatda yoʻq: {dotted}"

    def _chain(self, node) -> tuple[str | None, bool]:
        """(kanonik nuqtali nom, modul zanjirimi). Modul zanjiri — import qilingan nomdan yoki xavfli bo'g'indan."""
        parts: list[str] = []
        cur = node
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if not isinstance(cur, ast.Name):
            return None, False
        base = cur.id
        module_chain = base in self.names
        raw = ".".join([self.names.get(base, base), *reversed(parts)])
        canon = _canon(raw, module_chain)
        if not module_chain and canon != raw:
            return canon, True
        return canon, module_chain

    def _dotted(self, node) -> str | None:
        return self._chain(node)[0]

    def _ref(self, node, dotted: str | None, module_chain: bool) -> None:
        if not dotted:
            return
        called = id(node) in self.called
        if dotted in _HANDLED_FUNCS:
            if not called:
                self.ask(f"xavfli funksiyaga havola: {dotted}")
            return
        if dotted.startswith("asyncio.create_subprocess"):
            self.ask(f"tashqi jarayon: {dotted}")
            return
        if module_chain:
            reason = self._module_reason(dotted)
            if reason:
                self.ask(reason)

    def visit_Attribute(self, node):
        attr = node.attr
        if _is_dunder(attr) and attr not in _OK_DUNDER_ATTRS:
            self.ask(f"ichki tuzilmaga murojaat: {attr}")
        if attr in _DENY_ATTRS:
            self.ask(f"xavfli usul yoki atribut: .{attr}")
        if id(node) not in self.inner:
            chain = node.value
            while isinstance(chain, (ast.Attribute, ast.Name)):
                self.inner.add(id(chain))
                chain = chain.value if isinstance(chain, ast.Attribute) else None
            if attr in _DELETE_ATTRS and id(node) not in self.called:
                self.ask(f"oʻchirish usuliga havola: .{attr}")
            if id(node) not in self.called and (_writer_name(attr) or attr in _PATH_WRITE_ATTRS or attr == "open"
                                                 or attr in _WRITER_ASK):
                self.ask(f"faylga yozuvchi usul qiymat sifatida (chaqiruvsiz): .{attr}")
            self._ref(node, *self._chain(node))
        self.generic_visit(node)

    def visit_Name(self, node):
        name = node.id
        if name in _DANGEROUS_NAMES:
            self.ask(f"dinamik kod yoki introspeksiya: {name}")
        elif _is_dunder(name) and name not in _OK_DUNDER_NAMES:
            self.ask(f"ichki tuzilmaga murojaat: {name}")
        if name == "pytest_plugins" and isinstance(node.ctx, ast.Store):
            self.ask("pytest_plugins — qoʻshimcha plaginlar yuklanadi")
        if self.star:
            for root in self.star:
                if name in _STAR_DENY.get(root, ()):
                    self.ask(f"xavfli funksiya (yulduzcha importdan): {root}.{name}")
        if id(node) in self.inner:
            return
        if name in self.modules and id(node) not in self.called and isinstance(node.ctx, ast.Load):
            self.ask(f"modulni qiymat sifatida ishlatish (atributlarini tekshirib boʻlmaydi): {name}")
        if isinstance(node.ctx, ast.Load) and id(node) not in self.called:
            target = _canon(self.names[name], True) if name in self.names else name
            last = target.split(".")[-1]
            if target in ("open", "io.open", "codecs.open") or (name in self.names and (
                    _writer_name(last) or last in _WRITER_ASK)):
                self.ask(f"faylga yozuvchi funksiya qiymat sifatida: {name}")
        if name in self.names:
            self._ref(node, _canon(self.names[name], True), True)

    def visit_Subscript(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            target = self._dotted(node.value) or ""
            if target == "os.environ":
                self.ask("muhit oʻzgaruvchisini oʻzgartirish (os.environ)")
            if target.endswith("rcParams"):
                key = node.slice
                bad = not (isinstance(key, ast.Constant) and isinstance(key.value, str)) or key.value.startswith(
                    ("animation.", "text.usetex", "text.latex", "pgf.", "backend", "webagg.", "savefig.directory"))
                if bad:
                    self.ask("matplotlib sozlamasi tashqi dastur ishga tushirishi mumkin (rcParams)")
        self.generic_visit(node)

    def visit_Constant(self, node):
        if isinstance(node.value, str) and id(node) not in self.docstrings:
            v = node.value
            if _URL_RE.match(v):
                self.ask(f"URL (tarmoq yoki tashqi manba): {v[:60]}")
            if v.strip() in _DENY_STRINGS:
                self.ask(f"xavfli nom satr sifatida: {v.strip()!r}")
            if _DUNDER_STR_RE.search(v):
                self.ask(f"satrda ichki tuzilma nomi: {v[:60]!r}")

    # ----- yo'llar -----

    def _static_path(self, node) -> str | None:
        """Statik aniqlanadigan yo'l: satr, Path('..'), Path.home(), os.getcwd(), a / 'b', expanduser."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return self.paths.get(node.id)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            left, right = self._static_path(node.left), self._static_path(node.right)
            return os.path.join(left, right) if left is not None and right is not None else None
        if not isinstance(node, ast.Call):
            return None
        fn = self._dotted(node.func) or ""
        if fn.endswith("Path.home"):
            return str(self.a.home)
        if fn == "os.getcwd" or fn.endswith("Path.cwd"):
            return str(self.a.cwd) if self.a.cwd is not None else None
        if fn == "os.path.expanduser" and node.args:
            inner = self._static_path(node.args[0])
            return _expanduser(inner, self.a.home) if inner is not None else None
        if fn == "os.path.join" and node.args:
            parts = [self._static_path(x) for x in node.args]
            return os.path.join(*parts) if all(p is not None for p in parts) else None
        if isinstance(node.func, ast.Attribute) and node.func.attr == "expanduser":
            inner = self._static_path(node.func.value)
            return _expanduser(inner, self.a.home) if inner is not None else None
        if fn.split(".")[-1] in _PATH_CTORS:
            if not node.args:
                return str(self.a.cwd) if self.a.cwd is not None else None
            parts = [self._static_path(x) for x in node.args]
            return os.path.join(*parts) if all(p is not None for p in parts) else None
        return None

    def _delete(self, node) -> None:
        path = self._static_path(node) if node is not None else None
        if path is None:
            self.ask("nishonni aniqlab boʻlmaydigan oʻchirish")
            return
        self.a.v.add(*self.a.guarded(path, "oʻchirish"))

    def _mutate(self, node, src: bool = False, mkdir: bool = False) -> None:
        path = self._static_path(node) if node is not None else None
        if not mkdir:
            self.a.note_write(path, python=True)
        if path is None:
            self.ask("fayl tizimini oʻzgartirish (yoʻl nomaʼlum)")
            return
        if mkdir:
            self.a.v.add(*self.a.creatable(path))
        else:
            self.a.mutate(path, src)

    def _chdir(self, node) -> None:
        path = self._static_path(node) if node is not None else None
        full = self.a.resolve(path) if path is not None else None
        self.a.cwd = _full(full) if full is not None else None

    def _shell(self, node) -> None:
        self.a.note_exec("tashqi jarayon")
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
            self.a.nested(lambda: self.a.cmd(text))
        elif isinstance(node, (ast.List, ast.Tuple)) and node.elts and all(
            isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts
        ):
            # ro'yxat — qobiqsiz: "$" ochilmaydi
            toks = [e.value.replace("$", _SQ) for e in node.elts]
            self.a.nested(lambda: self.a.command(toks, "", "ps"))
        else:
            self.ask("tashqi buyruq (matni aniqlab boʻlmaydi)")

    def _open(self, node, path_node, mode_index: int = 1) -> None:
        mode = node.args[mode_index] if len(node.args) > mode_index else next(
            (k.value for k in node.keywords if k.arg == "mode"), None)
        if mode is None:
            return
        if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)):
            self.a.note_write(None, python=True)
            self.ask("faylni nomaʼlum rejimda ochish")
            return
        if not any(ch in mode.value for ch in "wax+"):
            return
        self._write_target(path_node)

    def _write_target(self, path_node, what: str = "faylga yozish") -> None:
        path = self._static_path(path_node) if path_node is not None else None
        self.a.note_write(path, python=True)
        if path is None:
            self.ask(f"{what} (yoʻl nomaʼlum)")
            return
        self.a.v.add(*self.a.writable(path))

    def _writer(self, node) -> None:
        target = node.args[0] if node.args else next(
            (k.value for k in node.keywords if k.arg in _WRITER_KWARGS), None)
        if target is not None:
            self._write_target(target, "faylga yozuvchi usul")
        elif node.keywords and not node.args:
            self.ask("faylga yozuvchi usul: yoʻl kaliti nomaʼlum (nishonni tekshirib boʻlmaydi)")

    def _sql(self, node) -> None:
        q = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg in ("query", "sql")), None)
        if q is None:
            return
        if not (isinstance(q, ast.Constant) and isinstance(q.value, str)):
            self.ask("SQL soʻrovi matnini aniqlab boʻlmaydi (duckdb fayl yozishi/kengaytma yuklashi mumkin)")
        elif _SQL_RISKY.search(q.value):
            self.ask("SQL fayl yozishi yoki kengaytma yuklashi mumkin (COPY/ATTACH/INSTALL/LOAD...)")
        else:
            for lit in re.findall(r"'((?:[^']|'')*)'", q.value):
                lit = lit.replace("''", "'")
                if not re.search(r"[\\/]|^[A-Za-z]:|\.\w{1,8}$", lit):
                    continue  # yo'lga o'xshamaydi
                full = self.a.resolve(lit)
                if full is None or not self.a._in_sandbox(_full(full)):
                    self.ask(f"SQL ish papkasidan tashqaridagi faylni oʻqiydi: {lit[:60]}")

    def visit_Call(self, node):
        self.called.add(id(node.func))
        fn, _module_chain = self._chain(node.func) if isinstance(node.func, (ast.Name, ast.Attribute)) \
            else (None, False)
        first = node.args[0] if node.args else next(
            (k.value for k in node.keywords if k.arg in ("path", "args", "cmd", "command", "file", "src", "name")),
            None,
        )
        second = node.args[1] if len(node.args) > 1 else next(
            (k.value for k in node.keywords if k.arg in ("dst", "target")), None
        )
        attr = node.func.attr if isinstance(node.func, ast.Attribute) else None
        wname = attr or (fn.split(".")[-1] if fn else None)
        if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
            plain = isinstance(node.func, ast.Name) and node.func.id not in self.names and (
                node.func.id in _STAR_OK_CALLEES or node.func.id in self.defs)
            if not plain:
                self.ask(f"argumentlar *args/**kwargs bilan yashirilgan (nishonni tekshirib boʻlmaydi): {wname or '?'}")
        if fn in ("matplotlib.use", "matplotlib.pyplot.switch_backend", "matplotlib.pyplot.use"):
            b = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "backend"), None)
            if not (isinstance(b, ast.Constant) and b.value in _MPL_BACKENDS):
                self.ask("matplotlib backend xavfsiz roʻyxatda yoʻq (modul yuklashi mumkin)")
        if fn in _ALWAYS_ASK_FUNCS:
            self.ask(f"Avto rejimda soʻraladigan amal: {fn}")
        if any(k.arg == "backend" for k in node.keywords):
            self.ask("backend= modul nomi bilan import qilishi mumkin")
        if fn in _COPY_FUNCS:
            if fn == "shutil.move":
                self._mutate(first, src=True)
            self._mutate(second)
        elif fn in _RENAME_FUNCS:
            self._mutate(first, src=True)
            self._mutate(second)
        elif fn in _MKDIR_FUNCS:
            self._mutate(first, mkdir=True)
        elif fn in _DELETE_FUNCS:
            self._delete(first)
        elif isinstance(node.func, ast.Attribute) and node.func.attr in _DELETE_ATTRS:
            # x.rmtree(yo'l) — modul funksiyasi; p.unlink()/p.rmdir() — Path usuli
            self._delete(first if node.func.attr == "rmtree" else node.func.value)
        elif fn == "os.chdir":
            self._chdir(first)
        elif fn in _SHELL_FUNCS:
            if any(k.arg == "env" for k in node.keywords):
                self.ask("jarayon oʻzgartirilgan muhit oʻzgaruvchilari bilan (env=)")
            self._shell(first)
        elif fn in ("open", "io.open", "codecs.open"):
            self._open(node, first)
        elif fn == "fileinput.input" and any(k.arg == "inplace" for k in node.keywords):
            self._write_target(first)
        elif attr == "open" and fn is None:
            self._open(node, node.func.value, mode_index=0)  # Path(...).open(mode)
        elif attr in _PATH_WRITE_ATTRS:
            self._mutate(node.func.value, mkdir=attr == "mkdir")
        elif attr and re.fullmatch(r"(?:spawn|exec)[lv]p?e?", attr):
            self.ask(f"jarayon yoki buyruq usuli: .{attr}()")
        elif attr in _PATH_LINK_ATTRS:
            self.ask(f"havola yaratish (.{attr})")
            self._mutate(node.func.value)
        elif attr in ("rename", "replace") and len(node.args) == 1 and not node.keywords:
            # Path.rename(manzil) — str.replace(a, b) 2 argumentli, DataFrame.rename(columns=...) kalitli
            self._mutate(node.func.value, src=True)
            self._mutate(node.args[0])
        elif wname in _WRITER_ASK:
            self.ask(f"maʼlumotni bazaga/buferga yozish (nishonni tekshirib boʻlmaydi): {wname}()")
        elif fn in _WRITER_DOTTED or (fn not in _WRITER_FILEOBJ and _writer_name(wname)):
            self._writer(node)
        elif fn == "duckdb.connect" and first is not None and not (
                isinstance(first, ast.Constant) and first.value == ":memory:"):
            self._write_target(first, "maʼlumotlar bazasi fayli")
        if self.duckdb and attr in _SQL_ATTRS | {"query"} or fn in ("duckdb.sql", "duckdb.execute",
                                                                     "duckdb.query"):
            self._sql(node)
        self.generic_visit(node)

    # ----- sympy: satr → sympify → eval -----

    def _sympy_strings(self, tree) -> None:
        parents: dict[int, ast.AST] = {}
        for n in ast.walk(tree):
            for c in ast.iter_child_nodes(n):
                parents[id(c)] = n

        def callee(call) -> str:
            f = call.func
            return f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else "")

        def print_arg(n) -> bool:
            p = parents.get(id(n))
            if isinstance(p, ast.keyword) and p.arg in ("sep", "end"):
                p = parents.get(id(p))
            return isinstance(p, ast.Call) and callee(p) == "print" and (n in p.args or any(
                k.value is n for k in p.keywords))

        reason = "sympy satrni kod sifatida bajaradi (sympify/eval) — satr manbai"
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, (str, bytes)) and id(n) not in self.docstrings:
                p = parents.get(id(n))
                if isinstance(p, ast.JoinedStr) or print_arg(n):
                    continue
                if (isinstance(p, ast.Call) and n in p.args and callee(p) in _SYMPY_NAME_FUNCS
                        and isinstance(n.value, str) and _SYMPY_NAME_RE.fullmatch(n.value)
                        and "__" not in n.value and not set(re.split(r"[\s,:]+", n.value)) & _SYMPY_BAD_NAMES):
                    continue
                self.ask(f"{reason}: {str(n.value)[:40]!r}")
            elif isinstance(n, ast.JoinedStr) and not print_arg(n):
                self.ask(f"{reason}: f-satr")
            elif isinstance(n, ast.Call) and (
                    (isinstance(n.func, ast.Name) and n.func.id in _SYMPY_STR_FUNCS)
                    or (isinstance(n.func, ast.Attribute) and n.func.attr in _SYMPY_STR_ATTRS)):
                self.ask(f"{reason}: {callee(n)}()")
            elif isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Slice):
                self.ask(f"{reason}: kesma (slice)")


def _expanduser(path: str, home: Path) -> str:
    if path == "~" or path.startswith(("~\\", "~/")):
        return str(home) + path[1:]
    return path
