"""Buyruq va kod tahlilchisi.

Har bir exec asbobi (run_command = PowerShell, run_python = Python) bajarilishidan oldin shu yerdan
o'tadi. Natija — Verdict: "ok" (xavfsiz), "ask" (Avto rejimda ham foydalanuvchidan so'raladi),
"block" (hech qachon bajarilmaydi).
"""

from __future__ import annotations

import ast
import fnmatch
import glob
import os
import re
import string
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from elnazariy.tools.paths import _inside, desktop_dir

DANGER_PREFIX = "⚠ XAVFLI AMAL: "

Level = Literal["ok", "ask", "block"]
_RANK = {"ok": 0, "ask": 1, "block": 2}


@dataclass
class Verdict:
    level: Level = "ok"
    reasons: list[str] = field(default_factory=list)

    def add(self, level: Level, reason: str) -> None:
        if _RANK[level] > _RANK[self.level]:
            self.level = level
        if reason not in self.reasons:
            self.reasons.append(reason)

    def merge(self, other: Verdict) -> None:
        for r in other.reasons:
            self.add("ok", r)
        if _RANK[other.level] > _RANK[self.level]:
            self.level = other.level


# ---------- himoyalangan ildizlar ----------

def _drive_roots() -> list[Path]:
    return [Path(f"{d}:\\") for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]


def protected_roots(workspace: Path) -> list[Path]:
    """O'chirilishi (yoki ota-papkasi o'chirilishi) taqiqlangan papkalar."""
    home = Path.home()
    windir = Path(os.environ.get("SystemRoot") or "C:\\Windows")
    roots = [
        *_drive_roots(),
        home,
        desktop_dir(),
        Path(workspace),
        windir,
        Path("C:\\Windows"),
        *[Path(p) for p in glob.glob("C:\\Program Files*")],
        Path("C:\\Program Files"),
        Path("C:\\Program Files (x86)"),
        Path("C:\\ProgramData"),
        home / ".elnazariy",
        home / ".ssh",
        home / ".claude",
    ]
    out, seen = [], set()
    for r in roots:
        rp = _full(r)
        key = os.path.normcase(str(rp))
        if key not in seen:
            seen.add(key)
            out.append(rp)
    return out


def _full(p: Path) -> Path:
    try:
        return Path(p).resolve()
    except OSError:
        return Path(os.path.abspath(p))


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(str(a)).rstrip("\\/") == os.path.normcase(str(b)).rstrip("\\/")


def _root_reasons(root: Path, workspace: Path) -> tuple[str, str]:
    """(o'zini o'chirish sababi, ota-papkasini o'chirish sababi)."""
    if _same(root, workspace):
        return "ish papkasining oʻzini oʻchirish", "ish papkasining ota-papkasini oʻchirish"
    if _same(root, _full(Path.home())):
        return "uy papkasini oʻchirish", "uy papkasining ota-papkasini oʻchirish"
    return f"himoyalangan papkani oʻchirish ({root})", f"himoyalangan papkaning ({root}) ota-papkasini oʻchirish"


def _check_delete_target(target: Path, workspace: Path) -> tuple[Level, str]:
    """Aniq yo'l: himoyalangan ildizning o'zi/ota-papkasi → block, aks holda ask."""
    ws = _full(workspace)
    if _same(target, Path(target.anchor)):
        return "block", f"disk ildizini oʻchirish ({target})"
    for root in protected_roots(ws):
        if _same(target, root):
            return "block", _root_reasons(root, ws)[0]
        if _inside(root, target):
            return "block", f"{_root_reasons(root, ws)[1]}: {target}"
    return "ask", f"oʻchirish: {target}"


def _check_delete_path(raw: str, cwd: Path, workspace: Path) -> tuple[Level, str]:
    """Matnli yo'l (wildcard bo'lishi mumkin) — cwd ga nisbatan."""
    full = Path(os.path.abspath(os.path.join(str(cwd), raw)))
    if not any(ch in str(full) for ch in "*?["):
        return _check_delete_target(_full(full), workspace)
    parts = full.parts
    i = next(k for k, part in enumerate(parts) if any(ch in part for ch in "*?["))
    base = _full(Path(*parts[:i])) if i else Path(full.anchor)
    if i != len(parts) - 1:
        return "ask", f"oʻchirish (shablon): {full}"
    pattern = parts[i]
    if pattern in ("*", "*.*"):  # papkaning butun ichi = papkaning o'zi
        level, reason = _check_delete_target(base, workspace)
        return level, reason if level == "block" else f"oʻchirish: {full}"
    for root in protected_roots(workspace):
        if _inside(root, base) and not _same(root, base):
            first = os.path.relpath(os.path.normcase(str(root)), os.path.normcase(str(base))).split(os.sep)[0]
            if fnmatch.fnmatch(first, pattern.lower()):
                return "block", f"himoyalangan papkani shablon bilan oʻchirish ({full})"
    return "ask", f"oʻchirish (shablon): {full}"


# ---------- PowerShell ----------

_SEPARATORS = set(";|&\n\r{}()")
_SQ = "\x00"  # bitta tirnoq ichidagi "$" — ochilmaydi

_ALIASES = {
    "rm": "remove-item", "ri": "remove-item", "del": "remove-item", "erase": "remove-item",
    "rd": "remove-item", "rmdir": "remove-item",
    "iwr": "invoke-webrequest", "curl": "invoke-webrequest", "wget": "invoke-webrequest",
    "irm": "invoke-restmethod",
    "kill": "stop-process", "spps": "stop-process",
    "iex": "invoke-expression", "saps": "start-process", "start": "start-process",
    "sp": "set-itemproperty",
}

_BLOCK_CMDS = {
    "format-volume", "clear-disk", "remove-partition", "initialize-disk", "diskpart", "bcdedit",
    "vssadmin", "stop-computer", "restart-computer", "set-executionpolicy", "format",
}
_NETWORK_CMDS = {"invoke-webrequest", "invoke-restmethod", "start-bitstransfer"}
_SHELLS = {"powershell", "pwsh"}
_ENCODED = re.compile(r"(?i)(?:^|\s)-(?:e|ec|en|enc\w*)(?=\s|$)")


def _tokenize(command: str) -> list[list[str]]:
    """Buyruqlarga (ajratgichlar ; | && || & \\n { } ( )) va tokenlarga bo'ladi. Tirnoqlar olib tashlanadi."""
    commands: list[list[str]] = [[]]
    buf: list[str] = []
    has_tok = False
    quote = None
    i, n = 0, len(command)

    def flush():
        nonlocal buf, has_tok
        if has_tok:
            commands[-1].append("".join(buf))
        buf, has_tok = [], False

    while i < n:
        ch = command[i]
        if quote == "'":
            if ch == "'":
                if i + 1 < n and command[i + 1] == "'":
                    buf.append("'")
                    i += 1
                else:
                    quote = None
            else:
                buf.append(_SQ if ch == "$" else ch)
        elif quote == '"':
            if ch == "`" and i + 1 < n:
                buf.append(command[i + 1])
                i += 1
            elif ch == '"':
                quote = None
            else:
                buf.append(ch)
        elif ch == "`" and i + 1 < n:
            buf.append(command[i + 1])
            has_tok = True
            i += 1
        elif ch == "$" and i + 1 < n and command[i + 1] == "{":  # ${env:X} — bitta token
            end = command.find("}", i)
            end = n - 1 if end < 0 else end
            buf.append(command[i:end + 1])
            has_tok = True
            i = end
        elif ch in "'\"":
            quote = ch
            has_tok = True
        elif ch in " \t,":
            flush()
        elif ch in _SEPARATORS:
            flush()
            if commands[-1]:
                commands.append([])
        else:
            buf.append(ch)
            has_tok = True
        i += 1
    flush()
    return [c for c in commands if c]


def _name(token: str) -> str:
    base = re.split(r"[\\/]", token.replace(_SQ, "$"))[-1].lower()
    base = base.removesuffix(".exe")
    return _ALIASES.get(base, base)


_ENV_RE = re.compile(r"\$\{?env:(\w+)\}?", re.IGNORECASE)


def _expand(token: str, cwd: Path) -> str | None:
    """$env:X, $HOME, ~, $PWD ni ochadi. Boshqa o'zgaruvchi bo'lsa → None."""
    home = str(Path.home())

    def env(m):
        name = m.group(1)
        if name.lower() == "userprofile":
            return home
        return os.environ.get(name, m.group(0))

    s = _ENV_RE.sub(env, token)
    s = re.sub(r"(?i)\$\{?home\}?", lambda _: home, s)
    s = re.sub(r"(?i)\$\{?pwd\}?", lambda _: str(cwd), s)
    if s == "~" or s.startswith(("~\\", "~/")):
        s = home + s[1:]
    if "$" in s:
        return None
    return s.replace(_SQ, "$")


_VALUE_PARAMS = ("filter", "include", "exclude", "credential", "stream", "erroraction", "warningaction")


def _param(tok: str) -> tuple[str, str | None]:
    name, _, val = tok[1:].partition(":")
    return name.lower(), (val if val else None)


def _is_path_param(name: str) -> bool:
    return name in ("lp", "pspath") or (name and "path".startswith(name)) or (
        len(name) >= 2 and "literalpath".startswith(name)
    )


def _is_value_param(name: str) -> bool:
    return name in ("ea", "wa") or (len(name) >= 3 and any(p.startswith(name) for p in _VALUE_PARAMS))


def _delete_targets(args: list[str]) -> list[str]:
    targets: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("-") and len(a) > 1:
            name, val = _param(a)
            if _is_path_param(name):
                if val is not None:
                    targets.append(val)
                elif i + 1 < len(args):
                    targets.append(args[i + 1])
                    i += 1
            elif _is_value_param(name) and val is None:
                i += 1
        elif re.fullmatch(r"/[A-Za-z?](:\S*)?", a):  # cmd uslubidagi kalit: /s /q /f
            pass
        else:
            targets.append(a)
        i += 1
    return targets


def _check_delete(args: list[str], cwd: Path, workspace: Path, v: Verdict) -> None:
    targets = _delete_targets(args)
    if not targets:
        v.add("ask", "oʻchirish (nishon quvurdan yoki koʻrsatilmagan)")
        return
    for t in targets:
        if re.match(r"^[A-Za-z]{2,}:", t) or t.lower().startswith("registry::"):
            v.add("ask", f"oʻchirish (fayl tizimidan tashqari): {t.replace(_SQ, '$')}")
            continue
        exp = _expand(t, cwd)
        if exp is None:
            v.add("ask", f"nishonni aniqlab boʻlmaydigan oʻchirish: {t.replace(_SQ, '$')}")
            continue
        level, reason = _check_delete_path(exp, cwd, workspace)
        v.add(level, reason)


def _is_install(cmd: str, low: list[str]) -> bool:
    return (
        (cmd in ("pip", "pip3") and "install" in low)
        or (cmd in ("python", "py", "python3") and low[:3] == ["-m", "pip", "install"])
        or cmd in ("winget", "choco")
        or (cmd == "npm" and bool(low) and low[0] in ("i", "install", "add"))
    )


def _check_command(tokens: list[str], cwd: Path, workspace: Path, v: Verdict, depth: int) -> None:
    cmd = _name(tokens[0])
    args = tokens[1:]
    low = [a.lower() for a in args]
    joined = " ".join(args)

    if cmd in _BLOCK_CMDS:
        v.add("block", f"tizim yoki diskni buzuvchi buyruq: {tokens[0]}")
    elif cmd == "cipher" and any(a.startswith("/w") for a in low):
        v.add("block", "diskdagi boʻsh joyni oʻchirish (cipher /w)")
    elif cmd == "reg" and low and low[0] == "delete":
        hklm = any(a.startswith(("hklm", "hkey_local_machine")) for a in low)
        v.add("block" if hklm else "ask", "tizim reyestridan oʻchirish")
    elif cmd == "remove-item":
        _check_delete(args, cwd, workspace, v)
    elif cmd in _NETWORK_CMDS:
        v.add("ask", "tarmoqqa ulanish")
    elif _is_install(cmd, low):
        v.add("ask", "dastur oʻrnatish")
    elif cmd in ("stop-process", "taskkill"):
        v.add("ask", "jarayonni toʻxtatish")
    elif cmd == "start-process" and any(a in ("runas", "-verb:runas") for a in low):
        v.add("ask", "administrator huquqi bilan ishga tushirish")
    elif cmd == "set-itemproperty" and any(a.startswith(("hklm", "registry::hkey_local_machine")) for a in low):
        v.add("ask", "tizim reyestrini oʻzgartirish")
    elif cmd == "invoke-expression":
        v.add("ask", "satrni buyruq sifatida bajarish (Invoke-Expression)")
    elif "::delete" in cmd or tokens[0].lower().endswith("::delete"):
        v.add("ask", "oʻchirish (.NET)")

    if cmd in _SHELLS | {"start-process", "cmd"} and _ENCODED.search(joined):
        v.add("block", "yashirin (kodlangan) buyruq: -EncodedCommand")

    # ichki qobiq: powershell -Command "...", cmd /c ...
    if depth < 3:
        inner = None
        if cmd in _SHELLS:
            for k, a in enumerate(low):
                if a in ("-c", "-command", "-com", "-comm", "-comma", "-comman"):
                    inner = " ".join(args[k + 1:])
                    break
        elif cmd == "cmd":
            for k, a in enumerate(low):
                if a in ("/c", "/k", "/r"):
                    inner = " ".join(args[k + 1:])
                    break
        if inner:
            v.merge(_check_ps(inner.replace(_SQ, "$"), cwd, workspace, depth + 1))


def _check_ps(command: str, cwd: Path, workspace: Path, depth: int) -> Verdict:
    v = Verdict()
    if re.search(r"(?i)FromBase64String", command) and re.search(r"(?i)\b(iex|invoke-expression)\b", command):
        v.add("block", "yashirin (base64) buyruqni bajarish")
    for tokens in _tokenize(command):
        _check_command(tokens, cwd, workspace, v, depth)
    if re.search(r"(?i)\.delete\s*\(", command):
        v.add("ask", "oʻchirish (.NET)")
    return v


def check_powershell(command: str, cwd: Path, workspace: Path) -> Verdict:
    return _check_ps(command, Path(cwd), Path(workspace), 0)


# ---------- Python ----------

_DELETE_FUNCS = {"os.remove", "os.unlink", "os.rmdir", "os.removedirs", "shutil.rmtree"}
_DELETE_ATTRS = {"unlink", "rmdir", "rmtree"}
_SUBPROCESS_FUNCS = {
    "subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output",
    "subprocess.Popen", "subprocess.getoutput", "subprocess.getstatusoutput", "os.system", "os.popen",
}
_NETWORK_MODULES = {"requests", "urllib", "urllib3", "httpx", "socket", "aiohttp", "http", "ftplib"}
_DYNAMIC_FUNCS = {"eval", "exec", "__import__", "importlib.import_module"}
_PATH_CTORS = {"Path", "PurePath", "WindowsPath", "PureWindowsPath", "pathlib.Path"}


class _PyChecker(ast.NodeVisitor):
    def __init__(self, cwd: Path, workspace: Path):
        self.cwd, self.ws = cwd, workspace
        self.v = Verdict()
        self.names: dict[str, str] = {}  # mahalliy nom → to'liq nom (import os as o → o: os)

    # importlar
    def visit_Import(self, node):
        for a in node.names:
            self.names[(a.asname or a.name).split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
            self._network(a.name)

    def visit_ImportFrom(self, node):
        mod = node.module or ""
        for a in node.names:
            self.names[a.asname or a.name] = f"{mod}.{a.name}"
        self._network(mod)

    def _network(self, module: str) -> None:
        if module.split(".")[0] in _NETWORK_MODULES:
            self.v.add("ask", f"tarmoqqa ulanish ({module})")

    def _dotted(self, node) -> str | None:
        if isinstance(node, ast.Name):
            return self.names.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            base = self._dotted(node.value)
            return f"{base}.{node.attr}" if base else None
        return None

    def _static_path(self, node) -> str | None:
        """Statik aniqlanadigan yo'l: satr, Path('..'), Path.home(), os.getcwd(), a / 'b'."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return os.path.expanduser(node.value)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            left, right = self._static_path(node.left), self._static_path(node.right)
            return os.path.join(left, right) if left is not None and right is not None else None
        if isinstance(node, ast.Call):
            fn = self._dotted(node.func) or ""
            short = fn.split(".")[-1]
            if short in ("home",) and fn.endswith("Path.home"):
                return str(Path.home())
            if fn in ("os.getcwd",) or fn.endswith("Path.cwd"):
                return str(self.cwd)
            if fn in ("os.path.expanduser",) and node.args:
                return self._static_path(node.args[0])
            if fn in _PATH_CTORS or fn.endswith(".Path"):
                if not node.args:
                    return str(self.cwd)
                parts = [self._static_path(a) for a in node.args]
                return os.path.join(*parts) if all(p is not None for p in parts) else None
        return None

    def _delete(self, node) -> None:
        if node is None:
            self.v.add("ask", "nishonni aniqlab boʻlmaydigan oʻchirish")
            return
        path = self._static_path(node)
        if path is None:
            self.v.add("ask", "nishonni aniqlab boʻlmaydigan oʻchirish")
            return
        level, reason = _check_delete_path(path, self.cwd, self.ws)
        self.v.add(level, reason)

    def _shell(self, node) -> None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            self.v.merge(check_powershell(node.value, self.cwd, self.ws))
        elif isinstance(node, (ast.List, ast.Tuple)) and all(
            isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts
        ):
            # ro'yxat elementlari qobiq ochmaydi → bitta tirnoqda (o'zgaruvchi ochilmaydi)
            quoted = " ".join("'" + e.value.replace("'", "''") + "'" for e in node.elts)
            self.v.merge(check_powershell(quoted, self.cwd, self.ws))
        else:
            self.v.add("ask", "tashqi buyruq (matni aniqlab boʻlmaydi)")

    def visit_Call(self, node):
        fn = self._dotted(node.func)
        first = node.args[0] if node.args else next(
            (k.value for k in node.keywords if k.arg in ("path", "args", "cmd", "command")), None
        )
        if fn in _DELETE_FUNCS:
            self._delete(first)
        elif isinstance(node.func, ast.Attribute) and node.func.attr in _DELETE_ATTRS:
            # x.rmtree(yo'l) — modul funksiyasi; p.unlink()/p.rmdir() — Path usuli
            self._delete(first if node.func.attr == "rmtree" else node.func.value)
        elif fn in _SUBPROCESS_FUNCS:
            self._shell(first)
        elif fn in _DYNAMIC_FUNCS:
            self.v.add("ask", f"dinamik kod bajarish ({fn})")
        self.generic_visit(node)


def check_python(code: str, cwd: Path, workspace: Path) -> Verdict:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return Verdict("ask", ["kodni tahlil qilib boʻlmadi (sintaksis xatosi)"])
    checker = _PyChecker(Path(cwd), Path(workspace))
    checker.visit(tree)
    return checker.v
