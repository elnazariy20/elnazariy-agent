"""Buyruq va kod tahlilchisi (fail-closed).

Har bir exec asbobi (run_command = PowerShell, run_python = Python) bajarilishidan oldin shu yerdan
o'tadi. Natija — Verdict:
- "ok": har bir buyruq ma'lum xavfsiz ro'yxatda (allowlist);
- "ask": noma'lum yoki xavfli amal — Avto rejimda ham foydalanuvchidan so'raladi;
- "block": halokatli amal — hech qachon bajarilmaydi.
"""

from __future__ import annotations

import ast
import fnmatch
import glob
import os
import re
import shlex
import string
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
_GIT_GLOBAL_RISKY = ("--config-env", "--exec-path", "--git-dir", "--work-tree", "--namespace")
_GIT_ARG_RISKY = ("--output", "--ext-diff", "--textconv", "--upload-pack", "--receive-pack", "--exec")

_SCRIPT_MAX_BYTES = 2 * 1024 * 1024
_PYTEST_MAX_FILES = 200
_PYTEST_SKIP_DIRS = {"node_modules", "__pycache__", "venv", "build", "dist", "site-packages"}
_PYTEST_VALUE_FLAGS = {
    "-k", "-m", "-o", "-w", "--tb", "-r", "--durations", "--maxfail", "--deselect", "--ignore", "--ignore-glob",
    "--log-level", "--import-mode", "--color",
}
_PYTEST_PATH_FLAGS = {"-c", "--rootdir", "--confcutdir"}  # o'qiladigan fayl/papka — ish papkasida bo'lishi shart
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
        if _inside(full, self.ws) or (self.desktop is not None and _inside(full, self.desktop)):
            return "ok", ""
        return "ask", f"ish papkasidan tashqariga yozish: {full}"

    def _target(self, t: str, verb: str, shell: str, write: bool = False) -> Level:
        if re.match(r"[A-Za-z]{2,}:", t) or t.lower().startswith("registry::"):
            self.ask(f"{verb} (fayl tizimidan tashqari): {_show(t)}")
            return "ask"
        exp = self.expand(t, shell)
        if exp is None:
            self.ask(f"nishonni aniqlab boʻlmaydi ({verb}): {_show(t)}")
            return "ask"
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
            self._write_cmd(name, args, shell)
        elif name == "move-item":
            named, pos = _parse_args(args, ("path", "literalpath", "destination", "filter", "include", "exclude"),
                                     cmdsw)
            srcs = named.get("path", []) + named.get("literalpath", []) + pos[:1]
            for t in srcs:
                self._target(t, "koʻchirish", shell)
            for d in named.get("destination", []) + pos[1:2]:
                self._target_block_only(d, shell)
            self.ask("koʻchirish")
        elif name == "rename-item":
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

    def _write_cmd(self, name: str, args: list[str], shell: str) -> None:
        cmdsw = shell == "cmd"
        if name == "new-item":
            named, pos = _parse_args(args, ("path", "name", "itemtype", "value", "target"), cmdsw)
            kind = (named.get("itemtype") or [""])[0].lower()
            if kind in ("symboliclink", "junction", "hardlink"):
                self.ask("havola (symlink/junction) yaratish")
            paths = named.get("path", []) + pos[:1]
            names = named.get("name", [])
            if not paths:
                paths = ["."] if names else []
            if not paths:
                self.ask("yaratish nishoni koʻrsatilmagan")
            for p in paths:
                for t in [os.path.join(p, nm) for nm in names] or [p]:
                    self._target(t, "yozish", shell, write=True)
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
                self.nested(lambda c=code: self.python(c))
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
        path = self._inside_ws(raw)
        if path is None or not path.is_file():
            self.ask(f"skript ish papkasida topilmadi (tahlil qilib boʻlmaydi): {_show(raw)}")
            return
        self._analyze_files([path], "skript")

    def _analyze_files(self, files: list[Path], what: str) -> None:
        """Python fayllar tarkibini check_python bilan tekshiradi (hajm cheklangan)."""
        if len(files) > _PYTEST_MAX_FILES:
            self.ask(f"{what} fayllari juda koʻp ({len(files)} > {_PYTEST_MAX_FILES}) — tahlil qilinmadi")
            return
        texts, total = [], 0
        for f in files:
            try:
                total += f.stat().st_size
                if total > _SCRIPT_MAX_BYTES:
                    self.ask(f"{what} hajmi 2 MB dan katta — tahlil qilinmadi")
                    return
                texts.append((f, f.read_text(encoding="utf-8")))
            except (OSError, UnicodeDecodeError):
                self.ask(f"{what} faylini oʻqib boʻlmadi: {f}")
                return
        for f, text in texts:
            before = len(self.v.reasons)
            self.nested(lambda t=text: self.python(t))
            self.v.reasons[before:] = [f"{f.name}: {r}" for r in self.v.reasons[before:]]

    def _pytest(self, args: list[str], shell: str) -> None:
        targets: list[str] = []
        i = 0
        while i < len(args):
            a = args[i]
            al = a.lower()
            name, eq, _ = al.partition("=")
            if al == "-p" or (al.startswith("-p") and len(al) > 2 and not al.startswith("-p=")):
                plugin = args[i + 1] if al == "-p" and i + 1 < len(args) else a[2:]
                if not plugin.lower().startswith("no:"):
                    self.ask(f"pytest plagini yuklanadi: {_show(plugin)}")
                i += 2 if al == "-p" else 1
                continue
            if name in _PYTEST_PATH_FLAGS | _PYTEST_WRITE_FLAGS:
                value = a[len(name) + 1:] if eq else (args[i + 1] if i + 1 < len(args) else "")
                i += 1 if eq else 2
                if name in _PYTEST_WRITE_FLAGS:
                    self._mutate_path(value, shell)
                elif self._inside_ws(value, shell) is None:
                    self.ask(f"pytest {name} ish papkasidan tashqarida: {_show(value)}")
                continue
            if name in _PYTEST_VALUE_FLAGS and not eq:
                i += 2
                continue
            if a.startswith("-"):
                i += 1
                continue
            targets.append(a.split("::")[0])
            i += 1
        files: list[Path] = []
        for t in targets or ["."]:
            path = self._inside_ws(t, shell)
            if path is None or not path.exists():
                self.ask(f"test nishoni ish papkasida topilmadi: {_show(t)}")
                return
            files += self._conftests_above(path)
            if path.is_dir():
                found = self._collect_tests(path)
                if found is None:
                    self.ask(f"test fayllari juda koʻp (> {_PYTEST_MAX_FILES}) — tahlil qilinmadi")
                    return
                files += found
            else:
                files.append(path)
        unique = sorted({os.path.normcase(str(f)): f for f in files}.values())
        self._analyze_files(unique, "test")

    def _conftests_above(self, path: Path) -> list[Path]:
        out, d = [], path if path.is_dir() else path.parent
        while _inside(d, self.ws):
            if (d / "conftest.py").is_file():
                out.append(d / "conftest.py")
            if _same(d, self.ws) or d.parent == d:
                break
            d = d.parent
        return out

    def _collect_tests(self, root: Path) -> list[Path] | None:
        found: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d.lower() not in _PYTEST_SKIP_DIRS]
            for fn in filenames:
                if fn.endswith(".py") and (fn.startswith("test_") or fn.endswith("_test.py") or fn == "conftest.py"):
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

    def _git(self, args: list[str]) -> None:
        i = 0
        while i < len(args):
            a = args[i]
            if a.startswith(("-c", "-C")) or a.lower().startswith(_GIT_GLOBAL_RISKY):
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

    # ----- Python -----

    def python(self, code: str) -> None:
        try:
            tree = ast.parse(code)
        except SyntaxError:
            self.ask("kodni tahlil qilib boʻlmadi (sintaksis xatosi)")
            return
        _PyChecker(self).visit(tree)


def check_powershell(command: str, cwd: Path, workspace: Path) -> Verdict:
    a = _Analyzer(cwd, workspace)
    a.ps(command)
    return a.v


def check_python(code: str, cwd: Path, workspace: Path) -> Verdict:
    a = _Analyzer(cwd, workspace)
    a.python(code)
    return a.v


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
    return a.v


# ---------- Python ----------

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
_NETWORK_MODULES = {"requests", "urllib", "urllib3", "httpx", "socket", "aiohttp", "http", "ftplib"}
_RISKY_MODULES = {"pty", "multiprocessing", "ctypes", "importlib", "builtins"}
_WATCHED_MODULES = {"os", "shutil", "subprocess", "ctypes", "winreg", "sys", "builtins", "importlib"}
_SAFE_MODULE_ATTRS = (
    "os.path", "os.getcwd", "os.listdir", "os.scandir", "os.walk", "os.environ",
    "os.getenv", "os.sep", "os.linesep", "os.name", "os.cpu_count", "os.stat", "os.fspath", "os.pathsep",
    "os.curdir", "os.devnull",
    "shutil.copyfileobj", "shutil.which", "shutil.disk_usage", "shutil.get_terminal_size",
    "sys.exit", "sys.argv", "sys.path", "sys.stdout", "sys.stderr", "sys.stdin", "sys.version",
    "sys.version_info", "sys.platform", "sys.maxsize", "sys.executable", "sys.getsizeof", "sys.float_info",
    "sys.byteorder", "sys.getrecursionlimit", "sys.setrecursionlimit",
    "subprocess.PIPE", "subprocess.DEVNULL", "subprocess.STDOUT", "subprocess.CalledProcessError",
    "subprocess.TimeoutExpired", "subprocess.CompletedProcess",
    "winreg.OpenKey", "winreg.OpenKeyEx", "winreg.QueryValue", "winreg.QueryValueEx", "winreg.EnumKey",
    "winreg.EnumValue", "winreg.CloseKey", "winreg.QueryInfoKey", "winreg.KEY_READ",
)
_DANGEROUS_NAMES = {
    "eval", "exec", "compile", "__import__", "getattr", "setattr", "delattr", "vars", "globals", "locals",
    "__builtins__", "breakpoint",
}
_DANGEROUS_ATTRS = {"__dict__", "__builtins__", "__globals__", "__subclasses__", "__code__", "__getattribute__"}
_PATH_CTORS = {"Path", "PurePath", "WindowsPath", "PureWindowsPath"}


def _safe_attr(dotted: str) -> bool:
    return dotted.startswith("winreg.HKEY_") or any(
        dotted == s or dotted.startswith(s + ".") for s in _SAFE_MODULE_ATTRS
    )


class _PyChecker(ast.NodeVisitor):
    def __init__(self, analyzer: _Analyzer):
        self.a = analyzer
        self.names: dict[str, str] = {}  # mahalliy nom → to'liq nom (import os as o → o: os)
        self.called: set[int] = set()  # Call.func bo'lgan tugunlar
        self.inner: set[int] = set()  # atribut zanjirining ichki bo'g'inlari
        self.paths: dict[str, str] = {}  # bir marta tayinlangan nom → statik yo'l (p = Path('a'))
        self.single: set[str] = set()  # faqat bir marta tayinlanadigan nomlar

    def visit_Module(self, node):
        counts: dict[str, int] = {}
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
                counts[n.id] = counts.get(n.id, 0) + 1
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                counts[n.name] = counts.get(n.name, 0) + 1
            elif isinstance(n, ast.arg):
                counts[n.arg] = counts.get(n.arg, 0) + 1
        self.single = {k for k, v in counts.items() if v == 1}
        self.generic_visit(node)

    def visit_Assign(self, node):
        self.generic_visit(node)
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id in self.single:
            path = self._static_path(node.value)
            if path is not None:
                self.paths[node.targets[0].id] = path

    def ask(self, reason: str) -> None:
        self.a.ask(reason)

    # importlar
    def _module(self, module: str) -> None:
        root = module.split(".")[0]
        if root in _NETWORK_MODULES:
            self.ask(f"tarmoqqa ulanish ({module})")
        if root in _RISKY_MODULES:
            self.ask(f"xavfli modul: {module}")

    def visit_Import(self, node):
        for a in node.names:
            self.names[(a.asname or a.name).split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
            self._module(a.name)

    def visit_ImportFrom(self, node):
        mod = node.module or ""
        self._module(mod)
        for a in node.names:
            if a.name == "*":
                if mod.split(".")[0] in _WATCHED_MODULES:
                    self.ask(f"yulduzcha import: from {mod} import *")
                continue
            self.names[a.asname or a.name] = f"{mod}.{a.name}"

    def _dotted(self, node) -> str | None:
        if isinstance(node, ast.Name):
            return self.names.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            base = self._dotted(node.value)
            return f"{base}.{node.attr}" if base else None
        return None

    # havolalar (chaqirilmagan funksiya ham)
    def _ref(self, node, dotted: str | None) -> None:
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
        root = dotted.split(".")[0]
        if root in _WATCHED_MODULES and not _safe_attr(dotted):
            self.ask(f"xavfli modul funksiyasi: {dotted}")

    def visit_Attribute(self, node):
        if id(node) not in self.inner:
            chain = node.value
            while isinstance(chain, (ast.Attribute, ast.Name)):
                self.inner.add(id(chain))
                chain = chain.value if isinstance(chain, ast.Attribute) else None
            if node.attr in _DANGEROUS_ATTRS:
                self.ask(f"ichki tuzilmaga murojaat: {node.attr}")
            if node.attr in _DELETE_ATTRS and id(node) not in self.called:
                self.ask(f"oʻchirish usuliga havola: .{node.attr}")
            self._ref(node, self._dotted(node))
        elif node.attr in _DANGEROUS_ATTRS:
            self.ask(f"ichki tuzilmaga murojaat: {node.attr}")
        self.generic_visit(node)

    def visit_Name(self, node):
        if node.id in _DANGEROUS_NAMES:
            self.ask(f"dinamik kod yoki introspeksiya: {node.id}")
        if id(node) in self.inner:
            return
        dotted = self.names.get(node.id)
        if dotted:
            self._ref(node, dotted)

    # yo'llar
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

    def _mutate(self, node, src: bool = False) -> None:
        path = self._static_path(node) if node is not None else None
        if path is None:
            self.ask("fayl tizimini oʻzgartirish (yoʻl nomaʼlum)")
            return
        self.a.mutate(path, src)

    def _chdir(self, node) -> None:
        path = self._static_path(node) if node is not None else None
        full = self.a.resolve(path) if path is not None else None
        self.a.cwd = _full(full) if full is not None else None

    def _shell(self, node) -> None:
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

    def _open(self, node, path_node) -> None:
        mode = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "mode"), None)
        if isinstance(node.func, ast.Attribute):  # Path(...).open(mode)
            mode = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "mode"), None)
        if mode is None:
            return
        if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)):
            self.ask("faylni nomaʼlum rejimda ochish")
            return
        if not any(ch in mode.value for ch in "wax+"):
            return
        path = self._static_path(path_node) if path_node is not None else None
        if path is None:
            self.ask("faylga yozish (yoʻl nomaʼlum)")
            return
        self.a.v.add(*self.a.writable(path))

    def visit_Call(self, node):
        self.called.add(id(node.func))
        fn = self._dotted(node.func)
        first = node.args[0] if node.args else next(
            (k.value for k in node.keywords if k.arg in ("path", "args", "cmd", "command", "file", "src", "name")),
            None,
        )
        second = node.args[1] if len(node.args) > 1 else next(
            (k.value for k in node.keywords if k.arg in ("dst", "target")), None
        )
        attr = node.func.attr if isinstance(node.func, ast.Attribute) else None
        if fn in _COPY_FUNCS:
            if fn == "shutil.move":
                self._mutate(first, src=True)
            self._mutate(second)
        elif fn in _RENAME_FUNCS:
            self._mutate(first, src=True)
            self._mutate(second)
        elif fn in _MKDIR_FUNCS:
            self._mutate(first)
        elif fn in _DELETE_FUNCS:
            self._delete(first)
        elif isinstance(node.func, ast.Attribute) and node.func.attr in _DELETE_ATTRS:
            # x.rmtree(yo'l) — modul funksiyasi; p.unlink()/p.rmdir() — Path usuli
            self._delete(first if node.func.attr == "rmtree" else node.func.value)
        elif fn == "os.chdir":
            self._chdir(first)
        elif fn in _SHELL_FUNCS:
            self._shell(first)
        elif fn in ("open", "io.open"):
            self._open(node, first)
        elif attr == "open" and fn is None:
            self._open(node, node.func.value)
        elif attr in _PATH_WRITE_ATTRS:
            self._mutate(node.func.value)
        elif attr in _PATH_LINK_ATTRS:
            self.ask(f"havola yaratish (.{attr})")
            self._mutate(node.func.value)
        elif attr in ("rename", "replace") and len(node.args) == 1 and not node.keywords:
            # Path.rename(manzil) — str.replace(a, b) 2 argumentli, DataFrame.rename(columns=...) kalitli
            self._mutate(node.func.value, src=True)
            self._mutate(node.args[0])
        self.generic_visit(node)


def _expanduser(path: str, home: Path) -> str:
    if path == "~" or path.startswith(("~\\", "~/")):
        return str(home) + path[1:]
    return path
