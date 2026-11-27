"""Asboblar reestri: @tool dekoratori, JSON-sxema, argument tekshiruvi, ruxsat so'rash."""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import os
import re
import sys
import types
import typing
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from elnazariy.config import Settings

Risk = Literal["read", "write", "exec"]
OUTPUT_LIMIT = 8000


@dataclass
class ToolResult:
    ok: bool
    output: str
    files: list[str] = field(default_factory=list)


@dataclass
class ToolContext:
    settings: Settings
    workspace: Path
    session_id: str
    approve: Callable[[str, str], Awaitable[bool]]
    emit: Callable[[Any], Awaitable[None]]
    # joriy Agent (delegate kabi asboblar uchun); Agent.run o'rnatadi
    agent: Any = None
    # joriy navbat identifikatori (Agent._loop o'rnatadi); bo'sh bo'lsa checkpoint olinmaydi
    turn_id: str = ""
    # shu suhbatda oʻqilgan/yozilgan fayllar (Agent.seen_files); None — tekshiruv yoʻq (eski xatti-harakat)
    seen: set | None = None


@dataclass
class ToolSpec:
    name: str
    description: str
    risk: Risk
    parameters: dict
    handler: Callable[..., Any]
    # Python funksiya asboblari: parametr nomi -> (tur, standart qiymat bormi)
    signature: dict[str, tuple[Any, bool]] | None = None
    external: bool = False
    # standart (argumentda berilmagan) chiqish yoʻllari: checkpoint handlerdan OLDIN ularni ham koʻrishi uchun
    targets: Callable[[dict], list[str]] | None = None


def truncate(text: str, limit: int = OUTPUT_LIMIT) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n…[kesildi: {len(text) - limit} belgi]"


# ---------- JSON-sxema type hint'lardan ----------

def _unwrap_optional(tp):
    origin = typing.get_origin(tp)
    if origin in (typing.Union, types.UnionType):
        args = [a for a in typing.get_args(tp) if a is not type(None)]
        if len(args) == 1:
            return args[0]
    return tp


def _json_type(tp) -> dict:
    tp = _unwrap_optional(tp)
    origin = typing.get_origin(tp)
    if origin is Literal:
        values = list(typing.get_args(tp))
        kind = "integer" if all(isinstance(v, int) for v in values) else "string"
        return {"type": kind, "enum": values}
    if tp is str:
        return {"type": "string"}
    if tp is bool:
        return {"type": "boolean"}
    if tp is int:
        return {"type": "integer"}
    if tp is float:
        return {"type": "number"}
    if origin is list or tp is list:
        args = typing.get_args(tp)
        return {"type": "array", "items": _json_type(args[0]) if args else {}}
    if origin is dict or tp is dict:
        return {"type": "object"}
    return {}


def _build_schema(fn, params: dict[str, str]) -> tuple[dict, dict]:
    hints = typing.get_type_hints(fn)
    sig = inspect.signature(fn)
    props, required, signature = {}, [], {}
    for i, (name, p) in enumerate(sig.parameters.items()):
        if i == 0:  # ctx
            continue
        tp = hints.get(name, str)
        prop = _json_type(tp)
        if name in params:
            prop["description"] = params[name]
        props[name] = prop
        has_default = p.default is not inspect.Parameter.empty
        if not has_default:
            required.append(name)
        signature[name] = (tp, has_default)
    return {"type": "object", "properties": props, "required": required}, signature


def tool(name: str, description: str, risk: Risk = "read", params: dict[str, str] | None = None,
         targets: Callable[[dict], list[str]] | None = None):
    """Funksiyani asbob sifatida belgilaydi. Birinchi argument doim ctx (ToolContext)."""

    def wrap(fn):
        schema, signature = _build_schema(fn, params or {})
        fn.__tool__ = ToolSpec(name, description, risk, schema, fn, signature, targets=targets)
        return fn

    return wrap


def collect_tools(module) -> list:
    return [v for v in vars(module).values() if callable(v) and hasattr(v, "__tool__")]


# ---------- argumentlarni tekshirish ----------

def _coerce(value, tp):
    tp = _unwrap_optional(tp)
    if value is None:
        return None
    if tp is bool and isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "1", "ha", "yes"):
            return True
        if low in ("false", "0", "yoq", "yo'q", "no"):
            return False
        raise ValueError(value)
    if tp is int and not isinstance(value, bool):
        if isinstance(value, float) and not value.is_integer():
            raise ValueError(value)
        return int(value)
    if tp is float and not isinstance(value, bool):
        return float(value)
    if tp is str and not isinstance(value, str):
        return str(value)
    if typing.get_origin(tp) is list and isinstance(value, str):
        import json

        parsed = json.loads(value)
        if not isinstance(parsed, list):
            raise ValueError(value)
        return parsed
    return value


def _prepare_args(spec: ToolSpec, args: dict) -> dict:
    if "_raw" in args:
        raise ValueError(
            "argumentlar JSON obyekt emas. Argumentlarni toʻgʻri JSON koʻrinishida qayta yubor: "
            + str(args["_raw"])[:200]
        )
    if spec.signature is None:  # tashqi (MCP) asbob — o'zi tekshiradi
        return args
    out = {}
    for name, (tp, has_default) in spec.signature.items():
        if name not in args or args[name] is None:
            if not has_default:
                raise ValueError(f"majburiy argument yetishmaydi: {name}")
            continue
        try:
            out[name] = _coerce(args[name], tp)
        except (TypeError, ValueError):
            raise ValueError(f"argument notoʻgʻri turda: {name} = {args[name]!r}") from None
    return out


def _summary(name: str, args: dict) -> str:
    """Ruxsat so'rovi matni. HECH QACHON kesilmaydi: qaror to'liq argumentga asoslanishi shart.
    json.dumps boshqaruv belgilarini (\\t, \\n, \\r) ko'rinadigan qiladi."""
    import json

    return f"{name}\n{json.dumps(args, ensure_ascii=False, indent=2, default=str)}"


# Tahlilchidan o'tadigan exec asboblari: asbob nomi -> tekshiriladigan argument
_GUARDED = {"run_command": "command", "run_python": "code", "run_tests": None}


_FALLBACK_DANGER_PREFIX = "⚠ XAVFLI AMAL: "  # elnazariy.safety yuklanmasa ham ogohlantirish chiqadi


_CODE_ARTIFACT_EXTS = (".pyc", ".pyd", ".so", ".dll", ".exe", ".com")


def risky_entry(name: str) -> bool:
    """Arxiv yozuvi nomi .git / __pycache__ ichida yoki kompilyatsiya qilingan kod fayli (.pyc, .dll…) mi."""
    parts = [part for part in PurePosixPath(name.replace("\\", "/")).parts if part not in ("", ".")]
    for part in parts:
        norm = part.rstrip(". ").lower()  # Windows oxiridagi nuqta/boʻsh joyni tashlab yuboradi
        if norm != part.lower() or ":" in part or re.search(r"~\d", part):
            return True  # «.git.», «__pycache__ », ADS «x:stream», 8.3 qisqa nom («GIT~1»)
        if norm in (".git", "__pycache__"):
            return True
    return bool(parts) and PurePosixPath(parts[-1]).suffix.lower() in _CODE_ARTIFACT_EXTS


def _dotgit_write(kwargs: dict, ws: Path) -> tuple[str, str] | None:
    """Yozish asbobining nishoni .git ichida (hook/config) yoki kompilyatsiya qilingan kod fayli
    (__pycache__, .pyc/.pyd/.dll...) bo'lsa — (yo'l, sabab). Bunday yozish keyin kod bajarishi mumkin."""
    values = [kwargs.get("path"), kwargs.get("out_path"), kwargs.get("dest")]  # dest: zip_extract
    extra = kwargs.get("paths")  # delete_path: yoʻllar roʻyxati
    values += list(extra) if isinstance(extra, (list, tuple)) else [extra]
    for value in values:
        if isinstance(value, str) and value.strip():
            raw = Path(value.strip())
            full = raw if raw.is_absolute() else ws / raw
            try:
                full = full.resolve()
            except OSError:
                pass
            parts = [part.lower() for part in (*raw.parts, *full.parts)]
            if ".git" in parts:
                return value, f"git ichki papkasiga yozish (hook/konfiguratsiya — kod bajarilishi mumkin): {value}"
            if "__pycache__" in parts or full.suffix.lower() in _CODE_ARTIFACT_EXTS:
                return value, f"kompilyatsiya qilingan kod faylini yozish (import paytida bajariladi): {value}"
    return None


def _guard(name: str, kwargs: dict, ctx: ToolContext, risk: str = "read") -> tuple[str, list[str], str] | None:
    """run_command/run_python uchun (daraja, sabablar, ogohlantirish prefiksi); boshqa asboblar uchun None.
    Fail-closed: import yoki tahlil xatosi → "ask", hech qachon jim o'tkazib yuborilmaydi."""
    if name not in _GUARDED:
        if risk == "write":
            try:
                hit = _dotgit_write(kwargs, Path(ctx.workspace))
            except Exception as e:  # noqa: BLE001 — fail-closed
                hit = ("", f"yozish nishonini tahlil qilib boʻlmadi ({type(e).__name__})")
            if hit is not None:
                try:
                    from elnazariy import safety

                    prefix = safety.DANGER_PREFIX
                except Exception:  # noqa: BLE001
                    prefix = _FALLBACK_DANGER_PREFIX
                return "ask", [hit[1]], prefix
        return None
    key = _GUARDED[name]
    if key is not None and not isinstance(kwargs.get(key), str):
        return None
    ws = Path(ctx.workspace)
    try:
        from elnazariy import safety

        if name == "run_tests":  # pytest test fayllarini (conftest ham) import qiladi — tarkibi tekshiriladi
            verdict = safety.check_pytest(str(kwargs.get("path") or "."), str(kwargs.get("args") or ""), ws, ws)
        else:
            check = safety.check_powershell if name == "run_command" else safety.check_python
            verdict = check(kwargs[key], ws, ws)
        return verdict.level, list(verdict.reasons), safety.DANGER_PREFIX
    except Exception as e:  # noqa: BLE001 — tahlilchi xatosi amalni jim o'tkazib yubormasligi kerak
        return "ask", [f"buyruqni tahlil qilib boʻlmadi ({type(e).__name__})"], _FALLBACK_DANGER_PREFIX


_NO_SNAPSHOT = {"undo_changes"}  # o'zini nusxalab o'zini qaytarish halqasi bo'lmasin


def _snapshot_targets(name: str, kwargs: dict, ctx: ToolContext, targets=None) -> None:
    """Yozish asbobi nishonlarining (path, out_path, paths[]) holatini handlerdan OLDIN saqlaydi.
    Havola (symlink/junction) bo'lsa — havolaning o'zi yoziladi, manzili nusxalanmaydi. Papka nusxasi faqat
    delete_path uchun. Xato asbobni to'xtatmaydi, lekin stderr'ga yoziladi."""
    from elnazariy.safety.checkpoints import CheckpointStore
    from elnazariy.tools.paths import resolve_path
    from elnazariy.tools.trash import _is_link

    values = [kwargs.get("path"), kwargs.get("out_path"), kwargs.get("dest")]
    extra = kwargs.get("paths")
    values += list(extra) if isinstance(extra, (list, tuple)) else [extra]
    if targets is not None:
        try:
            values += list(targets(kwargs))
        except Exception:  # noqa: BLE001 — nishonni aniqlab boʻlmasa, asbobning oʻzi xato beradi
            pass
    ws = Path(ctx.workspace).resolve()
    is_delete = name == "delete_path"
    store = CheckpointStore(Path(ctx.settings.home) / "checkpoints")
    for value in values:
        if not isinstance(value, str) or not value.strip():
            continue
        try:
            lex = Path(os.path.abspath(ws / os.path.expanduser(value.strip())))
            if os.path.lexists(lex) and _is_link(lex):
                parent = resolve_path(str(lex.parent), ws, write=True)
                if os.path.normcase(str(parent)) == os.path.normcase(str(lex.parent)):
                    store.snapshot_link(ctx.session_id, ctx.turn_id, lex)
                if is_delete:
                    continue  # delete_path faqat havolani o'chiradi, manzil tegilmaydi
            target = resolve_path(value, ws, write=True)
        except (PermissionError, ValueError):
            continue  # asbobning o'zi rad etadi
        except Exception as e:  # noqa: BLE001
            print(f"[elnazariy] checkpoint olinmadi: {value}: {type(e).__name__}: {e}", file=sys.stderr)
            continue
        try:
            store.snapshot(ctx.session_id, ctx.turn_id, target, dirs=is_delete)
        except Exception as e:  # noqa: BLE001 — nusxa xatosi yozishni to'xtatmaydi
            print(f"[elnazariy] checkpoint olinmadi: {target}: {type(e).__name__}: {e}", file=sys.stderr)


class Registry:
    def __init__(self):
        self._tools: dict[str, ToolSpec] = {}

    def add(self, fn) -> None:
        spec: ToolSpec = fn.__tool__
        self._tools[spec.name] = spec

    def add_external(self, name: str, description: str, schema: dict, risk: Risk, handler) -> None:
        self._tools[name] = ToolSpec(name, description, risk, schema, handler, None, external=True)

    def remove(self, name: str) -> None:
        self._tools.pop(name, None)

    def subset(self, only: list[str] | None = None, exclude: tuple[str, ...] = ()) -> Registry:
        r = Registry()
        r._tools = {n: s for n, s in self._tools.items() if (only is None or n in only) and n not in exclude}
        return r

    def names(self) -> list[str]:
        return sorted(self._tools)

    def spec(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def schemas(self, only: list[str] | None = None) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {"name": s.name, "description": s.description, "parameters": s.parameters},
            }
            for s in self._tools.values()
            if only is None or s.name in only
        ]

    async def call(self, name: str, args: dict, ctx: ToolContext) -> ToolResult:
        spec = self._tools.get(name)
        if spec is None:
            return ToolResult(False, f"Nomaʼlum asbob: {name}. Mavjud asboblar: {', '.join(self.names())}")
        try:
            kwargs = _prepare_args(spec, args or {})
        except ValueError as e:
            return ToolResult(False, f"Xato: {e}")

        rejected = ToolResult(False, "Foydalanuvchi tomonidan rad etildi. Boshqa yoʻl taklif qil yoki soʻra.")
        level, reasons, prefix = _guard(name, kwargs, ctx, spec.risk) or ("ok", [], "")
        if level == "block":
            return ToolResult(
                False,
                "Bloklandi: " + "; ".join(reasons)
                + ". Bu amal xavfsizlik qoidasi bilan taqiqlangan — boshqa yoʻl taklif qil.",
            )
        if level == "ask":
            # Avto rejimda ham so'raladi: xavfli amal hech qachon jim bajarilmaydi
            summary = prefix + "; ".join(reasons) + "\n" + _summary(name, kwargs)
            if not await ctx.approve(name, summary):
                return rejected
        elif (
            spec.risk in ("write", "exec")
            and not ctx.settings.auto_approve
            and not await ctx.approve(name, _summary(name, kwargs))
        ):
            return rejected

        if spec.risk == "write" and ctx.turn_id and name not in _NO_SNAPSHOT:
            await asyncio.to_thread(_snapshot_targets, name, kwargs, ctx, spec.targets)

        try:
            if spec.external:
                result = await spec.handler(kwargs)
            elif inspect.iscoroutinefunction(spec.handler):
                result = await spec.handler(ctx, **kwargs)
            else:
                result = await asyncio.to_thread(spec.handler, ctx, **kwargs)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — har qanday xato modelga qaytadi
            return ToolResult(False, f"Xato ({type(e).__name__}): {e}")

        if isinstance(result, ToolResult):
            result.output = truncate(result.output)
            return result
        return ToolResult(True, truncate("" if result is None else str(result)))


def load_plugins(directory: Path, registry: Registry) -> list[str]:
    """~/.elnazariy/tools/*.py dagi @tool funksiyalarini yuklaydi. Buzuq plagin boshqalarini to'xtatmaydi."""
    directory = Path(directory)
    if not directory.is_dir():
        return []
    loaded = []
    for path in sorted(directory.glob("*.py")):
        mod_name = f"elnazariy_plugin_{path.stem}"
        try:
            spec = importlib.util.spec_from_file_location(mod_name, path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except Exception as e:  # noqa: BLE001
            print(f"[elnazariy] plagin yuklanmadi: {path.name}: {e}", file=sys.stderr)
            continue
        for fn in collect_tools(module):
            registry.add(fn)
            loaded.append(fn.__tool__.name)
    return loaded
