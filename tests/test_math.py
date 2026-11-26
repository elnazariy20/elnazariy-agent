import time

import pytest

from elnazariy.tools import mathtool
from elnazariy.tools.mathtool import compute
from elnazariy.tools.registry import Registry, ToolContext, collect_tools


def ok(task, expr, **kw):
    r = compute(task, expr, **kw)
    assert r["ok"], r
    return r["result"]


# ---------- tenglamalar ----------

def test_solve_quadratic():
    assert ok("solve", "x**2 - 5*x + 6") == "[2, 3]"


def test_solve_caret_and_equals():
    assert ok("solve", "x^2 = 4") == "[-2, 2]"


def test_solve_implicit_multiplication():
    assert ok("solve", "2x + 3 = 7") == "[2]"


def test_solve_complex_roots():
    assert ok("solve", "x^2 + 1 = 0") == "[-I, I]"


def test_solve_system():
    r = ok("solve", "x + y = 10; x - y = 2", var="x,y")
    assert r == "{x: 6, y: 4}"


def test_solve_inequality():
    r = ok("inequality", "x^2 - 4 > 0")
    assert "-oo < x" in r and "x < -2" in r and "2 < x" in r


def test_nsolve_numeric():
    r = ok("nsolve", "cos(x) = x", point="1")
    assert r.startswith("0.739085133215")


# ---------- analiz ----------

def test_diff():
    assert ok("diff", "sin(x)*x**2") == "x**2*cos(x) + 2*x*sin(x)"


def test_diff_order():
    assert ok("diff", "x^5", order=3) == "60*x**2"


def test_integrate_indefinite():
    assert ok("integrate", "1/(1+x**2)") == "atan(x)"


def test_integrate_by_parts():
    assert ok("integrate", "x*exp(x)") == "(x - 1)*exp(x)"


def test_lowercase_e_is_euler_number():
    # model ko'pincha e^x yozadi (jonli sinovda topilgan)
    assert ok("integrate", "x*e^x") == "(x - 1)*exp(x)"
    assert ok("evaluate", "e", digits=5) == "2.7183"


def test_integrate_definite():
    assert ok("integrate", "x^2", point="0,3") == "9"


def test_definite_integral_also_gives_antiderivative():
    # eval: model aniqmas integralga chegara qo'shib yubordi — boshlang'ich funksiya ham ko'rinsin
    r = compute("integrate", "x*exp(x)", point="0,1")
    assert r["result"] == "1" and r["antiderivative"] == "(x - 1)*exp(x)"


def test_integrate_improper_gauss():
    assert ok("integrate", "exp(-x^2)", point="-oo,oo") == "sqrt(pi)"


def test_limit():
    assert ok("limit", "sin(x)/x", point="0") == "1"


def test_limit_infinity():
    assert ok("limit", "(1 + 1/x)^x", point="oo") == "E"


def test_limit_one_sided():
    assert ok("limit", "1/x", point="0+") == "oo"
    assert ok("limit", "1/x", point="0-") == "-oo"


def test_series():
    assert ok("series", "exp(x)", order=4) == "1 + x + x**2/2 + x**3/6 + O(x**4)"


def test_summation():
    assert ok("sum", "1/n^2", var="n", point="1,oo") == "pi**2/6"


def test_dsolve():
    assert ok("dsolve", "f(x).diff(x) - f(x)") == "Eq(f(x), C1*exp(x))"


def test_dsolve_second_order_with_equals():
    r = ok("dsolve", "f(x).diff(x,2) + f(x) = 0")
    assert "sin(x)" in r and "cos(x)" in r


# ---------- algebra ----------

def test_simplify():
    assert ok("simplify", "sin(x)^2 + cos(x)^2") == "1"


def test_factor_expand_apart():
    assert ok("factor", "x^2 - 5x + 6") == "(x - 3)*(x - 2)"
    assert ok("expand", "(x+1)^3") == "x**3 + 3*x**2 + 3*x + 1"
    assert ok("apart", "1/(x^2-1)") == "-1/(2*(x + 1)) + 1/(2*(x - 1))"


def test_evaluate_precision():
    assert ok("evaluate", "sqrt(2)*pi").startswith("4.44288293815837")
    assert ok("evaluate", "pi", digits=50) == "3.1415926535897932384626433832795028841971693993751"


def test_matrix_ops():
    assert ok("matrix_det", "[[1,2],[3,4]]") == "-2"
    assert ok("matrix_inv", "[[1,2],[3,4]]") == "Matrix([[-2, 1], [3/2, -1/2]])"
    assert ok("matrix_rank", "[[1,2],[2,4]]") == "1"
    assert "3" in ok("matrix_eigen", "[[2,0],[0,3]]")


def test_number_theory():
    assert ok("factorint", "360") == "{2: 3, 3: 2, 5: 1}"
    assert ok("isprime", "97") == "True"


def test_latex_included():
    r = compute("integrate", "1/(1+x**2)")
    assert r["latex"] == r"\operatorname{atan}{\left(x \right)}"


def test_solve_verifies_by_substitution():
    r = compute("solve", "x^2 - 5x + 6")
    assert r["check"] == "tekshirildi: barcha ildizlar tenglamani qanoatlantiradi"


# ---------- xavfsizlik va xatolar ----------

@pytest.mark.parametrize(
    "bad",
    [
        "__import__('os').system('calc')",
        "x.__class__",
        "eval('1')",
        "open('a.txt')",
        "lambda: 1",
        "getattr(x, 'y')",
        "Symbol('x').func",
        "exec('1')",
    ],
)
def test_dangerous_input_rejected(bad):
    r = compute("simplify", bad)
    assert not r["ok"] and "ruxsat" in r["error"].lower()


def test_syntax_error_is_uzbek():
    r = compute("simplify", "x +* 2")
    assert not r["ok"] and "ifoda" in r["error"].lower()


def test_unknown_task():
    r = compute("yoq", "x")
    assert not r["ok"]


# ---------- asbob (alohida jarayon + timeout) ----------

@pytest.fixture
def call(settings, tmp_path):
    reg = Registry()
    for fn in collect_tools(mathtool):
        reg.add(fn)

    async def approve(n, s):
        return True

    async def emit(e):
        pass

    ctx = ToolContext(settings=settings, workspace=tmp_path, session_id="s", approve=approve, emit=emit)

    async def _call(**args):
        return await reg.call("math_solve", args, ctx)

    return _call


async def test_tool_output_format(call):
    r = await call(task="solve", expr="x^2-5x+6=0")
    assert r.ok
    assert "Natija: [2, 3]" in r.output and "LaTeX:" in r.output


async def test_tool_timeout(call, monkeypatch):
    monkeypatch.setattr(mathtool, "MATH_TIMEOUT", 2)
    t0 = time.time()
    r = await call(task="expand", expr="(x+y+z+w)^300")  # millionlab had — juda sekin
    assert not r.ok and "vaqt" in r.output
    assert time.time() - t0 < 10


# ---------- aniq statistika ----------

def test_mean_exact():
    assert ok("mean", "0.1, 0.2") == "3/20"
    r = compute("mean", "0.1, 0.2")
    assert "0.15" in r["approx"]


def test_median_even():
    assert ok("median", "1 2 3 10") == "5/2"
    assert ok("median", "5, 1, 3") == "3"


def test_mode_multi():
    assert ok("mode", "1 1 2 2 3") == "1, 2"
    assert ok("mode", "4 4 5") == "4"


def test_stdev_sample():
    assert ok("stdev", "2 4 4 4 5 5 7 9") == "sqrt(32/7)"
    assert ok("pstdev", "2 4 4 4 5 5 7 9") == "2"
    assert ok("variance", "2 4 4 4 5 5 7 9") == "32/7"
    assert ok("pvariance", "2 4 4 4 5 5 7 9") == "4"


def test_stats_rejects_non_numbers():
    assert not compute("mean", "1, abc, 3")["ok"]
    assert not compute("mean", "")["ok"]
    assert not compute("stdev", "5")["ok"]


def test_stats_decimal_comma_with_space_or_semicolon_separators():
    assert ok("mean", "0,5; 1,5") == "1"
    assert ok("mean", "0,5 1,5 2,5") == "3/2"
    assert ok("mean", "1,5;2,5;3,5") == "5/2"
    assert ok("mean", "1, 2, 3") == "2"  # vergul-ajratgich eskicha ishlaydi
    assert ok("mean", "2 4 4 5") == "15/4"
