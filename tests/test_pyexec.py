import time

import pytest

from elnazariy.tools import pyexec
from elnazariy.tools.registry import Registry, ToolContext, collect_tools


@pytest.fixture
def call(settings, tmp_path):
    reg = Registry()
    for fn in collect_tools(pyexec):
        reg.add(fn)
    settings.auto_approve = True

    async def approve(n, s):
        return True

    async def emit(e):
        pass

    ctx = ToolContext(settings=settings, workspace=tmp_path, session_id="s", approve=approve, emit=emit)

    async def _call(**args):
        return await reg.call("run_python", args, ctx)

    return _call


async def test_big_sum(call):
    r = await call(code="print(sum(range(10**6)))")
    assert r.ok and "499999500000" in r.output


async def test_uzbek_output(call):
    r = await call(code="print('oʻzbek gʻisht ш 😀')")
    assert "oʻzbek gʻisht ш 😀" in r.output


async def test_runs_in_workspace_and_reports_new_files(call, tmp_path):
    code = (
        "import matplotlib.pyplot as plt\n"
        "plt.plot([1, 2, 3], [1, 4, 9])\n"
        "plt.savefig('g.png')\n"
        "open('natija/a.txt', 'w').write('x') if __import__('os').makedirs('natija', exist_ok=True) is None else None\n"
    )
    r = await call(code=code)
    assert r.ok, r.output
    assert (tmp_path / "g.png").is_file()
    assert sorted(r.files) == ["g.png", "natija/a.txt"]


async def test_modified_file_reported(call, tmp_path):
    (tmp_path / "d.csv").write_text("a\n1\n", encoding="utf-8")
    time.sleep(0.05)
    r = await call(code="open('d.csv', 'a').write('2\\n')")
    assert r.files == ["d.csv"]


async def test_libraries_available(call):
    r = await call(code="import pandas, numpy, sympy, duckdb, openpyxl, docx; print('ok')")
    assert r.ok and "ok" in r.output


async def test_timeout(call):
    t0 = time.time()
    r = await call(code="while True: pass", timeout=1)
    assert not r.ok and "vaqt tugadi" in r.output
    assert time.time() - t0 < 10


async def test_exception_has_traceback(call):
    r = await call(code="x = 1\n1 / 0\n")
    assert not r.ok and "ZeroDivisionError" in r.output and "line 2" in r.output


async def test_matplotlib_error_line_numbers_exact(call):
    r = await call(code="import matplotlib.pyplot as plt\nraise ValueError('q')\n")
    assert "line 2" in r.output and "<kod>" in r.output


async def test_script_file_not_left_in_workspace(call, tmp_path):
    await call(code="print(1)")
    assert list(tmp_path.iterdir()) == []
