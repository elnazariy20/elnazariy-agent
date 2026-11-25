from dataclasses import replace

import pytest

from elnazariy.safety import (
    DANGER_PREFIX,
    check_powershell,
    check_python,
    protected_roots,
)
from elnazariy.tools.registry import Registry, ToolContext, tool


@pytest.fixture
def ws(tmp_path):
    d = tmp_path / "ish"
    d.mkdir()
    return d


@pytest.mark.parametrize("cmd", [
    'Remove-Item -Path "{ws}" -Recurse -Force', "rm -r -fo .", "Remove-Item * -Recurse",
    'Remove-Item "$env:USERPROFILE" -Recurse', "rd /s /q C:\\", "Remove-Item ~ -Recurse",
    "Format-Volume -DriveLetter D", "powershell -enc ZQBjAGgAbwA=", "Remove-Item {ws}\\..\\ -Recurse",
])
def test_catastrophic_is_blocked(cmd, ws):
    assert check_powershell(cmd.format(ws=ws), ws, ws).level == "block"


@pytest.mark.parametrize("cmd", ["Remove-Item eski.txt", "del a.log; echo ok", "Remove-Item $x -Recurse",
    "Invoke-WebRequest https://x.uz -OutFile a", "pip install requests", "Stop-Process -Name notepad"])
def test_risky_asks(cmd, ws):
    assert check_powershell(cmd, ws, ws).level == "ask"


@pytest.mark.parametrize("cmd", ["Get-Process | Select Name", "python main.py", "git status",
    "Get-ChildItem -Recurse *.py", "echo 'Remove-Item C:\\'"])
def test_safe_is_ok(cmd, ws):
    assert check_powershell(cmd, ws, ws).level == "ok"


@pytest.mark.parametrize("cmd", [
    "Set-ExecutionPolicy Unrestricted", "reg delete HKLM\\Software\\X /f", "cipher /w:C:\\",
    "[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('ZQ==')) | iex", "Stop-Computer",
])
def test_other_blocked(cmd, ws):
    assert check_powershell(cmd, ws, ws).level == "block"


@pytest.mark.parametrize("cmd", [
    "winget install x", "npm i lodash", "taskkill /im notepad.exe", "Start-Process cmd -Verb RunAs",
    "Set-ItemProperty HKLM:\\Software\\X -Name a -Value 1", "iex $s", "irm https://x.uz",
])
def test_other_asks(cmd, ws):
    assert check_powershell(cmd, ws, ws).level == "ask"


def test_delete_inside_subfolder_asks_with_reason(ws):
    v = check_powershell("Remove-Item -LiteralPath papka -Recurse", ws, ws)
    assert v.level == "ask" and v.reasons


def test_block_reason_is_uzbek(ws):
    v = check_powershell(f'Remove-Item "{ws}" -Recurse', ws, ws)
    assert any("ish papkasining oʻzini oʻchirish" in r for r in v.reasons)


def test_protected_roots_include_workspace_and_home(ws):
    roots = [str(p).lower() for p in protected_roots(ws)]
    assert str(ws.resolve()).lower() in roots
    from pathlib import Path
    assert str(Path.home().resolve()).lower() in roots


def test_python_rmtree_workspace_blocked(ws):
    assert check_python(f"import shutil\nshutil.rmtree(r'{ws}')", ws, ws).level == "block"


def test_python_dynamic_delete_asks(ws):
    assert check_python("import os\nfor f in fs: os.remove(f)", ws, ws).level == "ask"


def test_python_plain_ok(ws):
    assert check_python("print(sum([1,2]))", ws, ws).level == "ok"


def test_python_subprocess_string_checked(ws):
    code = "import subprocess\nsubprocess.run('format-volume -driveletter c', shell=True)"
    assert check_python(code, ws, ws).level == "block"


@pytest.mark.parametrize("code", [
    "import requests\nrequests.get('https://x.uz')", "from urllib.request import urlopen",
    "import os\nos.system(cmd)", "def f(:\n pass", "from pathlib import Path\nPath('a.txt').unlink()",
])
def test_python_risky_asks(code, ws):
    assert check_python(code, ws, ws).level == "ask"


# ---------- Registry integratsiyasi ----------

def _registry(calls):
    @tool("run_command", "PS", risk="exec")
    async def run_command(ctx, command: str) -> str:
        calls.append(command)
        return "bajarildi"

    r = Registry()
    r.add(run_command)
    return r


def _ctx(settings, ws, asked, allow):
    async def approve(name, summary):
        asked.append((name, summary))
        return allow

    return ToolContext(settings=settings, workspace=ws, session_id="s", approve=approve, emit=None)


async def test_registry_blocks_even_in_auto(settings, ws):
    calls, asked = [], []
    ctx = _ctx(replace(settings, auto_approve=True), ws, asked, True)
    res = await _registry(calls).call("run_command", {"command": "Format-Volume -DriveLetter C"}, ctx)
    assert not res.ok and res.output.startswith("Bloklandi:")
    assert calls == [] and asked == []


async def test_registry_ask_forces_approval_in_auto(settings, ws):
    calls, asked = [], []
    ctx = _ctx(replace(settings, auto_approve=True), ws, asked, True)
    res = await _registry(calls).call("run_command", {"command": "Remove-Item eski.txt"}, ctx)
    assert res.ok and calls == ["Remove-Item eski.txt"]
    assert len(asked) == 1 and asked[0][1].startswith(DANGER_PREFIX)


async def test_registry_ask_rejected_not_run(settings, ws):
    calls, asked = [], []
    ctx = _ctx(replace(settings, auto_approve=True), ws, asked, False)
    res = await _registry(calls).call("run_command", {"command": "pip install requests"}, ctx)
    assert not res.ok and calls == []


async def test_registry_ok_in_auto_not_asked(settings, ws):
    calls, asked = [], []
    ctx = _ctx(replace(settings, auto_approve=True), ws, asked, True)
    res = await _registry(calls).call("run_command", {"command": "git status"}, ctx)
    assert res.ok and asked == [] and calls == ["git status"]


async def test_registry_python_blocked(settings, ws):
    calls = []

    @tool("run_python", "Py", risk="exec")
    async def run_python(ctx, code: str) -> str:
        calls.append(code)
        return "x"

    r = Registry()
    r.add(run_python)
    ctx = _ctx(settings, ws, [], True)
    res = await r.call("run_python", {"code": f"import shutil\nshutil.rmtree(r'{ws}')"}, ctx)
    assert not res.ok and "Bloklandi" in res.output and calls == []
