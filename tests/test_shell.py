import time

import pytest

from elnazariy.tools import shell
from elnazariy.tools.registry import Registry, ToolContext, collect_tools


@pytest.fixture
def call(settings, tmp_path):
    reg = Registry()
    for fn in collect_tools(shell):
        reg.add(fn)
    settings.auto_approve = True

    async def approve(n, s):
        return True

    async def emit(e):
        pass

    ctx = ToolContext(settings=settings, workspace=tmp_path, session_id="s", approve=approve, emit=emit)

    async def _call(**args):
        return await reg.call("run_command", args, ctx)

    return _call


async def test_echo(call):
    r = await call(command="echo salom")
    assert r.ok and r.output.startswith("[kod 0]") and "salom" in r.output


async def test_runs_in_workspace(call, tmp_path):
    r = await call(command="(Get-Location).Path")
    assert str(tmp_path) in r.output


async def test_uzbek_and_cyrillic_output(call):
    r = await call(command="Write-Output 'oʻzbek gʻisht ш Ўзбек'")
    assert "oʻzbek gʻisht ш Ўзбек" in r.output


async def test_nonzero_exit_and_stderr(call):
    r = await call(command="Write-Error 'yomon'; exit 3")
    assert not r.ok and r.output.startswith("[kod 3]") and "yomon" in r.output


async def test_timeout_kills(call):
    t0 = time.time()
    r = await call(command="Start-Sleep 30", timeout=1)
    assert not r.ok and "vaqt tugadi" in r.output
    assert time.time() - t0 < 10


async def test_interactive_prompt_does_not_hang(call):
    t0 = time.time()
    r = await call(command="Read-Host 'ism'", timeout=20)
    assert time.time() - t0 < 15
    assert "vaqt tugadi" not in r.output


async def test_python_child_outputs_utf8(call):
    r = await call(command="python -c \"print('oʻzbek ш')\"")
    assert "oʻzbek ш" in r.output
