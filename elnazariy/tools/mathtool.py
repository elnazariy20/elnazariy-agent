"""Matematika asbobi (SymPy). Hisob alohida jarayonda timeout bilan bajariladi.

Xavfsizlik: SymPy parse_expr ichida eval ishlatadi. Shuning uchun kirish avval tekshiriladi:
qo'shtirnoq, `__`, nuqta orqali atributga murojaat (.diff dan tashqari), lambda taqiqlanadi;
eval esa faqat oq ro'yxatdagi SymPy nomlari bilan, __builtins__ bo'sh holda ishlaydi.
"""

from __future__ import annotations

import json
import re
import sys

from elnazariy.tools.registry import ToolResult, tool

MATH_TIMEOUT = 60

TASKS = (
    "solve", "inequality", "nsolve", "simplify", "factor", "expand", "apart",
    "diff", "integrate", "limit", "series", "sum", "dsolve", "evaluate",
    "matrix_det", "matrix_inv", "matrix_eigen", "matrix_rank", "matrix_rref",
    "factorint", "isprime",
    "mean", "median", "mode", "stdev", "variance", "pstdev", "pvariance",
)
STATS_TASKS = ("mean", "median", "mode", "stdev", "variance", "pstdev", "pvariance")

_ALLOWED_NAMES = ["sin", "cos", "tan", "cot", "sec", "csc", "asin", "acos", "atan", "atan2", "acot", "sinh", "cosh", "tanh", "coth", "asinh", "acosh", "atanh", "exp", "log", "ln", "sqrt", "cbrt", "root", "Abs", "sign", "floor", "ceiling", "factorial", "binomial", "gamma", "beta", "erf", "erfc", "pi", "E", "I", "oo", "zoo", "nan", "Min", "Max", "gcd", "lcm", "Mod", "re", "im", "conjugate", "arg", "Matrix", "Derivative", "Integral", "Sum", "Product", "Eq", "Ne", "Lt", "Le", "Gt", "Ge", "Symbol", "Integer", "Float", "Rational", "Function", "Heaviside", "DiracDelta"]

_FORBIDDEN_WORDS = {"lambda", "import", "exec", "eval", "open", "getattr", "setattr", "delattr",
                    "globals", "locals", "vars", "compile", "input", "breakpoint", "__builtins__"}


class MathInputError(ValueError):
    pass


def _check_safe(s: str) -> None:
    if "__" in s or "'" in s or '"' in s or "`" in s or "\\" in s:
        raise MathInputError("ruxsat etilmagan belgi (qoʻshtirnoq, __ yoki \\)")
    # nuqta orqali atributga murojaat: faqat .diff( ruxsat
    for m in re.finditer(r"\.\s*([A-Za-z_]\w*)", s):
        if m.group(1) != "diff":
            raise MathInputError(f"ruxsat etilmagan murojaat: .{m.group(1)}")
    for word in re.findall(r"[A-Za-z_]\w*", s):
        if word in _FORBIDDEN_WORDS:
            raise MathInputError(f"ruxsat etilmagan soʻz: {word}")
    if len(s) > 5000:
        raise MathInputError("ifoda juda uzun")


def _namespace():
    import sympy

    ns = {name: getattr(sympy, name) for name in _ALLOWED_NAMES if hasattr(sympy, name)}
    ns["ln"] = sympy.log
    ns["e"] = sympy.E  # e^x — Eyler soni (model va odamlar shunday yozadi)
    ns["__builtins__"] = {}
    return ns


def _parse(s: str):
    from sympy import Eq
    from sympy.parsing.sympy_parser import (
        convert_xor,
        implicit_multiplication,
        parse_expr,
        standard_transformations,
    )

    s = s.strip()
    _check_safe(s)
    s = s.replace("−", "-").replace("×", "*").replace("÷", "/").replace("²", "^2").replace("³", "^3")
    transformations = standard_transformations + (implicit_multiplication, convert_xor)
    ns = _namespace()
    # f(x), y(t) kabi noma'lum funksiyalar: aks holda implicit_multiplication ularni f*x deb o'qiydi
    from sympy import Function

    for name in re.findall(r"([A-Za-z]\w*)\s*\(", s):
        if name not in ns:
            ns[name] = Function(name)
    # yakka "=" ni tenglamaga aylantirish (==, <=, >=, != emas)
    parts = re.split(r"(?<![<>=!])=(?!=)", s)
    try:
        if len(parts) == 2:
            lhs = parse_expr(parts[0], global_dict=ns, transformations=transformations)
            rhs = parse_expr(parts[1], global_dict=ns, transformations=transformations)
            return Eq(lhs, rhs)
        if len(parts) > 2:
            raise MathInputError("bitta ifodada bir nechta '=' bor; tenglamalarni ';' bilan ajrat")
        return parse_expr(s, global_dict=ns, transformations=transformations)
    except MathInputError:
        raise
    except Exception as e:  # noqa: BLE001
        raise MathInputError(f"ifodani tushunib boʻlmadi: {s!r} ({type(e).__name__}: {e})") from None


def _as_zero(e):
    from sympy import Eq

    return e.lhs - e.rhs if isinstance(e, Eq) else e


def _bounds(point: str | None):
    if not point or "," not in point:
        raise MathInputError("chegaralarni point='a,b' koʻrinishida ber (masalan '0,1' yoki '1,oo')")
    a, b = point.split(",", 1)
    return _parse(a), _parse(b)


def _symbols(var: str):
    from sympy import Symbol

    names = [v.strip() for v in re.split(r"[,\s]+", var or "x") if v.strip()]
    for n in names:
        if not re.fullmatch(r"[A-Za-z]\w*", n):
            raise MathInputError(f"oʻzgaruvchi nomi notoʻgʻri: {n}")
    return [Symbol(n) for n in names]


def _stats(task: str, expr: str) -> dict:
    """Aniq statistika: sonlar sympy.Rational (oʻnli kasr satrdan aniq oʻqiladi)."""
    import sympy as sp

    text = expr.strip()
    words = text.split()
    if ";" in text:  # ';' ajratgich boʻlsa vergul — oʻnli kasr belgisi: «0,5; 1,5»
        tokens = [t.replace(",", ".") for t in re.split(r"[;\s]+", text) if t]
    elif len(words) > 1 and all(re.fullmatch(r"[-+]?\d+(,\d+)?", w) for w in words):
        tokens = [w.replace(",", ".") for w in words]  # «0,5 1,5 2,5» — boʻsh joy bilan ajratilgan oʻnli kasrlar
    else:
        tokens = [t for t in re.split(r"[,;\s]+", text) if t]
    if not tokens:
        raise MathInputError("sonlar roʻyxati boʻsh")
    nums = []
    for t in tokens:
        try:
            nums.append(sp.Rational(t))
        except (TypeError, ValueError):
            raise MathInputError(f"son emas: {t!r} (faqat sonlar, vergul yoki boʻsh joy bilan)") from None
    n = len(nums)
    mean = sum(nums, sp.Integer(0)) / n
    out: dict = {}
    if task == "mean":
        res = mean
    elif task == "median":
        srt = sorted(nums)
        res = srt[n // 2] if n % 2 else (srt[n // 2 - 1] + srt[n // 2]) / 2
    elif task == "mode":
        counts: dict = {}
        for v in nums:
            counts[v] = counts.get(v, 0) + 1
        top = max(counts.values())
        modes = sorted(v for v, c in counts.items() if c == top)
        out["result"] = ", ".join(str(v) for v in modes)
        out["approx"] = ", ".join(str(sp.N(v, 10)) for v in modes)
        return out
    else:
        pop = task.startswith("p")
        if n < (1 if pop else 2):
            raise MathInputError("tanlanma dispersiyasi uchun kamida 2 ta son kerak")
        var = sum(((v - mean) ** 2 for v in nums), sp.Integer(0)) / (n if pop else n - 1)
        if task.endswith("variance"):
            res = var
        else:
            root = sp.sqrt(var)
            res = root if root.is_Rational else sp.Pow(var, sp.Rational(1, 2), evaluate=False)
    out["result"] = str(res)
    out["approx"] = str(sp.N(res, 10))
    return out


def _compute(task: str, expr: str, var: str, point: str | None, order: int, digits: int) -> dict:
    import sympy as sp

    if task in STATS_TASKS:
        return _stats(task, expr)
    syms = _symbols(var)
    x = syms[0]
    out: dict = {}

    if task == "solve":
        pieces = [p for p in re.split(r"[;\n]", expr) if p.strip()]
        if len(pieces) > 1:
            eqs = [_parse(p) for p in pieces]
            res = sp.solve(eqs, syms, dict=False)
        else:
            e = _parse(pieces[0])
            res = sp.solve(e, x)
            try:
                res = sorted(res, key=sp.default_sort_key)
                z = _as_zero(e)
                if all(sp.simplify(z.subs(x, r)) == 0 for r in res):
                    out["check"] = "tekshirildi: barcha ildizlar tenglamani qanoatlantiradi"
                if any(not r.is_Rational for r in res):
                    out["approx"] = str([sp.N(r, digits) for r in res])
            except (TypeError, AttributeError):
                pass
    elif task == "inequality":
        res = sp.reduce_inequalities(_parse(expr), x)
    elif task == "nsolve":
        res = sp.N(sp.nsolve(_as_zero(_parse(expr)), x, sp.N(_parse(point or "0"))), digits)
    elif task in ("simplify", "factor", "expand", "apart"):
        res = getattr(sp, task)(_parse(expr))
    elif task == "diff":
        res = sp.diff(_parse(expr), x, max(1, order))
    elif task == "integrate":
        e = _parse(expr)
        res = sp.integrate(e, (x, *_bounds(point))) if point else sp.integrate(e, x)
        if isinstance(res, sp.Integral):
            out["approx"] = str(sp.N(res, digits)) if point else "yopiq koʻrinishdagi integral topilmadi"
        if point:  # model aniqmas integralga ham chegara qo'shib yuborishi mumkin — boshlang'ich funksiya ham bo'lsin
            anti = sp.integrate(e, x)
            if not isinstance(anti, sp.Integral):
                out["antiderivative"] = str(anti)
    elif task == "limit":
        p, direction = (point or "0").strip(), "+-"
        if p.endswith(("+", "-")) and len(p) > 1:
            p, direction = p[:-1], p[-1]
        target = _parse(p)
        if target in (sp.oo, -sp.oo):
            direction = "-" if target == sp.oo else "+"
        res = sp.limit(_parse(expr), x, target, dir=direction)
    elif task == "series":
        n = order if order > 1 else 6
        res = sp.series(_parse(expr), x, _parse(point) if point else 0, n)
    elif task == "sum":
        res = sp.summation(_parse(expr), (x, *_bounds(point)))
    elif task == "dsolve":
        e = _parse(expr)
        eq = e if isinstance(e, sp.Eq) else sp.Eq(e, 0)
        funcs = [f for f in eq.atoms(sp.core.function.AppliedUndef)]
        if not funcs:
            raise MathInputError("differensial tenglamada nomaʼlum funksiya yoʻq (masalan f(x))")
        res = sp.dsolve(eq, funcs[0])
    elif task == "evaluate":
        res = sp.N(_parse(expr), max(2, min(digits, 1000)))
    elif task.startswith("matrix_"):
        m = sp.Matrix(_parse(expr))
        res = {
            "matrix_det": m.det,
            "matrix_inv": m.inv,
            "matrix_rank": m.rank,
            "matrix_eigen": m.eigenvals,
            "matrix_rref": lambda: m.rref()[0],
        }[task]()
    elif task == "factorint":
        res = sp.factorint(sp.Integer(_parse(expr)))
    elif task == "isprime":
        res = sp.isprime(sp.Integer(_parse(expr)))
    else:
        raise MathInputError(f"nomaʼlum vazifa: {task}. Mavjud: {', '.join(TASKS)}")

    out["result"] = str(res)
    try:
        out["latex"] = sp.latex(res)
    except Exception:  # noqa: BLE001
        out["latex"] = ""
    return out


def compute(task: str, expr: str, var: str = "x", point: str | None = None, order: int = 1, digits: int = 15) -> dict:
    """Sof hisob (shu jarayonda). Natija: {ok, result, latex, check?, approx?} yoki {ok: False, error}."""
    try:
        return {"ok": True, **_compute(task, expr, var, point, order, digits)}
    except MathInputError as e:
        return {"ok": False, "error": f"Ifoda xatosi: {e}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"Hisoblab boʻlmadi ({type(e).__name__}): {e}"}


@tool(
    "math_solve",
    "Matematikani SymPy bilan ANIQ hisoblaydi (oʻzing hisoblama). "
    "task: solve (sistema: ';' bilan, var='x,y'), inequality, nsolve (point=boshlangʻich), simplify, factor, expand, "
    "apart, diff (order), integrate (point='a,b' aniq), limit (point='0','0+','oo'), series (order), "
    "sum (point='1,oo'), dsolve (f(x).diff(x)+f(x)=0), evaluate (digits), "
    "matrix_det/inv/eigen/rank/rref ([[1,2],[3,4]]), factorint, isprime, "
    "mean/median/mode/stdev/variance (expr='2 4 4 5'; kasr: 0.5 yoki «0,5; 1,5»; tanlanma n-1), pstdev/pvariance. "
    "Yozuv: x^2, 2x, sqrt(), exp(), log(), pi, E, oo.",
    risk="read",
    params={
        "task": "vazifa turi",
        "expr": "ifoda yoki tenglama",
        "var": "oʻzgaruvchi(lar), masalan x yoki x,y",
        "point": "FAQAT kerak boʻlsa: limit nuqtasi ('0','oo') yoki aniq integral/yigʻindi chegarasi ('0,1'). "
                 "Aniqmas integralda BERMA",
        "order": "hosila/qator tartibi",
        "digits": "sonli aniqlik (xonalar)",
    },
)
async def math_solve(
    ctx, task: str, expr: str, var: str = "x", point: str | None = None, order: int = 1, digits: int = 15
) -> ToolResult:
    from elnazariy.tools.shell import run_process

    payload = json.dumps(
        {"task": task, "expr": expr, "var": var, "point": point, "order": order, "digits": digits}, ensure_ascii=False
    )
    code, out, err = await run_process(
        [sys.executable, "-m", "elnazariy.tools.mathtool", payload], ctx.workspace, MATH_TIMEOUT
    )
    if code is None:
        return ToolResult(False, f"Hisob {MATH_TIMEOUT} s da tugamadi (vaqt tugadi). Masalani soddalashtir yoki sonli usul (nsolve/evaluate) ishlat.")
    try:
        r = json.loads(out.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        return ToolResult(False, f"Hisob jarayoni xatosi: {err.strip()[-1000:]}")
    if not r["ok"]:
        return ToolResult(False, r["error"])
    lines = [f"Natija: {r['result']}"]
    if r.get("approx"):
        lines.append(f"Taqriban: {r['approx']}")
    if r.get("antiderivative"):
        lines.append(f"Boshlangʻich funksiya (aniqmas integral): {r['antiderivative']} + C")
    if r.get("check"):
        lines.append(f"Tekshiruv: {r['check']}")
    if r.get("latex"):
        lines.append(f"LaTeX: {r['latex']}")
    return ToolResult(True, "\n".join(lines))


if __name__ == "__main__":
    args = json.loads(sys.argv[1])
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(compute(**args), ensure_ascii=False))
