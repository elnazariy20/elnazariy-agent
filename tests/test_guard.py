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
    (ws / "main.py").write_text("print(1)\n", encoding="utf-8")  # skript tarkibi tahlil qilinadi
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


# ================= Fix round 1: aylanib o'tishlar va fail-closed =================

@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    """Path.home() va ish stolini sinov papkasiga yo'naltiradi (haqiqiy papkalarga tegmaslik)."""
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    (home / ".ssh").mkdir()
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("ELNAZARIY_DESKTOP", str(home / "Desktop"))
    return home


# C1: prefikslar cmdlet'ni yashirmaydi
@pytest.mark.parametrize("cmd", [
    "$null = Remove-Item C:\\ -Recurse -Force", "$r = rm -r -fo $HOME", ". Remove-Item C:\\Windows -Recurse",
    "return Remove-Item C:\\ -Recurse", ". rm C:\\", "[void](Remove-Item C:\\ -Recurse)", "$a=rm C:\\",
    "throw (Remove-Item C:\\)", "& Remove-Item C:\\ -Recurse", "& 'Remove-Item' C:\\Windows",
])
def test_prefix_does_not_hide_cmdlet(cmd, ws):
    assert check_powershell(cmd, ws, ws).level == "block"


@pytest.mark.parametrize("cmd", ["& $cmd", "& (Get-Command x)", ". $script", "Invoke-Command { Get-Date }",
    "[scriptblock]::Create($s).Invoke()", "iex 'Get-Date'"])
def test_dynamic_invocation_asks(cmd, ws):
    assert check_powershell(cmd, ws, ws).level == "ask"


# I1: cd kuzatiladi
@pytest.mark.parametrize("cmd", ["cd {home}; Remove-Item Desktop -Recurse", "Set-Location $HOME; Remove-Item .ssh -Recurse",
    "sl {home}\\Desktop; Remove-Item . -Recurse", "pushd {home}; rm -r Desktop", "chdir C:\\; Remove-Item Windows -Recurse"])
def test_cd_is_tracked(cmd, ws, fake_home):
    assert check_powershell(cmd.format(home=fake_home), ws, ws).level == "block"


def test_cd_unresolvable_then_relative_delete_asks(ws):
    v = check_powershell("cd $somewhere; Remove-Item eski -Recurse", ws, ws)
    assert v.level == "ask" and not any(str(ws) in r for r in v.reasons)


def test_python_chdir_tracked(ws):
    assert check_python("import os, shutil\nos.chdir('C:/')\nshutil.rmtree('Windows')", ws, ws).level == "block"


# I2: cmd.exe %VAR%
@pytest.mark.parametrize("cmd", ['cmd /c "rd /s /q %USERPROFILE%"', "cmd /c rd /s /q %HOMEDRIVE%%HOMEPATH%",
    "cmd /c rd /s /q %SystemRoot%", 'cmd /c "cd /d %USERPROFILE% & rd /s /q Desktop"', "cmd /c del /s /q /f %windir%\\",
    'cmd /c "echo x & format c: /q"'])
def test_cmd_vars_blocked(cmd, ws, fake_home):
    assert check_powershell(cmd, ws, ws).level == "block"


def test_cmd_unknown_var_asks(ws):
    assert check_powershell("cmd /c rd /s /q %FOO%", ws, ws).level == "ask"


@pytest.mark.parametrize("code", ["import os\nos.system('rd /s /q %USERPROFILE%')",
    "import os\nos.popen('rmdir /s /q \"%USERPROFILE%\"')",
    "import subprocess\nsubprocess.run('rd /s /q %USERPROFILE%', shell=True)"])
def test_python_cmd_vars_blocked(code, ws, fake_home):
    assert check_python(code, ws, ws).level == "block"


# I3 + Python denylist
@pytest.mark.parametrize("code", [
    "import shutil\nf = shutil.rmtree\nf('C:/')", "import shutil\nlist(map(shutil.rmtree, ['C:/']))",
    "import functools, os\nfunctools.partial(os.remove, 'a')()", "from pathlib import Path\nlist(map(Path.unlink, fs))",
    "import os\nos.execv('x', [])", "import os\nos.spawnl(0, 'x')", "import os\nos.startfile('a.exe')",
    "import os\nos.kill(1, 9)", "import asyncio\nasyncio.create_subprocess_shell('dir')", "import pty",
    "import multiprocessing", "import ctypes", "import winreg\nwinreg.SetValueEx(k, 'a', 0, 1, 'b')",
    "import shutil\ngetattr(shutil, 'rmtree')('C:/')", "setattr(x, 'a', 1)", "vars()", "globals()", "locals()",
    "__builtins__", "x.__dict__", "import builtins\nbuiltins.exec('1')", "import importlib", "compile('1', 'a', 'exec')",
    "open('C:/Windows/x.txt', 'w')", "open('../tashqarida.txt', 'a')", "open(name, 'w')",
    "import os\nos.chmod('a', 0)", "import shutil\nshutil.move('a', '../b')", "import sys\nsys.modules['os']",
    "import os\nos.rename('a', '../b')", "from os import *",
])
def test_python_denylist_asks(code, ws):
    assert check_python(code, ws, ws).level in ("ask", "block")


@pytest.mark.parametrize("code", [
    "import os\nprint(os.path.join('a', 'b'), os.getcwd(), os.listdir('.'))", "import os\nos.makedirs('out', exist_ok=True)",
    "import os\nfor r, d, f in os.walk('.'): pass", "import os\nprint(os.environ.get('X'))",
    "import shutil\nshutil.copy('a', 'b')", "import sys\nprint(sys.argv)\nsys.exit(0)",
    "with open('natija.txt', 'w') as f: f.write('1')", "open('a.txt').read()", "import pandas as pd\npd.DataFrame()",
    "import sys\nsys.stdout.reconfigure(encoding='utf-8')",
])
def test_python_ordinary_ok(code, ws):
    assert check_python(code, ws, ws).level == "ok"


# 5: $(...) / @(...) ichki ifodalar
@pytest.mark.parametrize("cmd", ['Write-Output "$(Remove-Item C:\\ -Recurse)"', "Write-Output $(Remove-Item C:\\Windows -Recurse)",
    "$a = @(Remove-Item C:\\ -Recurse)", 'Write-Host "x $(rm -r -fo $HOME) y"'])
def test_subexpressions_checked(cmd, ws):
    assert check_powershell(cmd, ws, ws).level == "block"


def test_unbalanced_subexpression_asks(ws):
    assert check_powershell('Write-Output "$(Get-Date"', ws, ws).level == "ask"


# 6: ichki qobiqlar
@pytest.mark.parametrize("cmd", ["powershell Remove-Item C:\\Windows -Recurse", "pwsh -NoProfile Remove-Item C:\\ -Recurse",
    "powershell -ExecutionPolicy Bypass -Command Remove-Item $HOME -Recurse", 'cmd /c "rd /s /q C:\\"',
    "python -c \"import shutil; shutil.rmtree('C:/')\""])
def test_nested_shells_blocked(cmd, ws):
    assert check_powershell(cmd, ws, ws).level == "block"


@pytest.mark.parametrize("cmd", ["powershell -File x.ps1", "Start-Process notepad -ArgumentList a.txt",
    "Start-Process cmd -Verb RunAs", "python -c \"import os; os.remove(f)\"", "python -m pip install x", "cmd"])
def test_nested_shells_ask(cmd, ws):
    assert check_powershell(cmd, ws, ws).level == "ask"


# fail-closed allowlist
@pytest.mark.parametrize("cmd", ["Get-Process | Select Name", "python main.py", "git status", "pytest -q",
    "Get-ChildItem -Recurse *.py", "git log --oneline -5", "git diff HEAD~1", "pip list", "ruff check .",
    "Get-ChildItem | Where-Object { $_.Length -gt 1kb } | Sort-Object Length", "Get-Content a.txt | Measure-Object -Line",
    "New-Item -ItemType Directory out", "$null = New-Item -ItemType Directory out", "mkdir natija",
    "Set-Content -Path a.txt -Value 'salom'", "'salom' | Out-File natija.txt", "Copy-Item a.txt b.txt",
    "Get-ChildItem | ForEach-Object { $_.Name }", "Test-Path a.txt", "Join-Path $PWD a", "dir", "ls", "pwd",
    "python -m pytest -q", "Get-Process > jarayonlar.txt", "git status 2>&1", "if (Test-Path a) { Get-Item a }",
    "foreach ($f in Get-ChildItem) { Write-Output $f.Name }", "$x = 5", "$s = 'salom'; Write-Output $s.ToUpper()",
    "ConvertTo-Json @{a=1}", "Compare-Object a b", "git rev-parse HEAD", "python -c \"print(1+1)\"",
    "Copy-Item a.txt {desk}\\a.txt", "Set-Content out.txt (Get-Date)", "& python main.py",
])
def test_allowlisted_ok(cmd, ws, fake_home):
    (ws / "main.py").write_text("print(1)\n", encoding="utf-8")  # skript tarkibi tahlil qilinadi
    assert check_powershell(cmd.replace("{desk}", str(fake_home / "Desktop")), ws, ws).level == "ok"


@pytest.mark.parametrize("cmd", ["notepad", "git push", "git commit -m x", "npm run build", "Set-Variable a 1",
    "./run.ps1", "Get-ChildItem | ForEach-Object Delete", "Copy-Item a.txt D:\\boshqa\\a.txt",
    "Set-Content -Path ..\\tashqarida.txt -Value 1", "Get-Process > ..\\tashqarida.txt", "Move-Item a.txt b.txt",
    "Rename-Item a.txt b.txt", "icacls a.txt /grant Everyone:F", "takeown /f a.txt", "Clear-Content a.txt",
    "robocopy src dst /MIR", "Set-Acl a.txt $acl", "$x.Delete()", "[IO.File]::WriteAllText('C:\\a', 'b')",
    "Start-BitsTransfer x", "curl.exe https://x.uz",
])
def test_unlisted_or_risky_asks(cmd, ws):
    assert check_powershell(cmd, ws, ws).level == "ask"


@pytest.mark.parametrize("cmd", ["Copy-Item a.dll C:\\Windows\\System32\\a.dll", "Set-Content C:\\Windows\\x.txt 1",
    "Get-Process > C:\\Windows\\x.txt", "Move-Item {ws} D:\\x", "Rename-Item $HOME eski", "icacls C:\\Windows /grant Everyone:F",
    "takeown /f C:\\Windows /r", "Clear-Content C:\\Users\\*", "robocopy C:\\bosh $HOME /MIR", "robocopy x C:\\ /PURGE",
    "Set-Acl $HOME $acl", "New-Item C:\\Windows\\x.txt"])
def test_mutating_protected_blocked(cmd, ws):
    assert check_powershell(cmd.format(ws=ws), ws, ws).level == "block"


# minor: \\?\ prefiks, $HomeBackup, NUL, ~ Python'da
def test_device_prefix_stripped(ws):
    assert check_powershell("Remove-Item -LiteralPath '\\\\?\\C:\\Windows' -Recurse", ws, ws).level == "block"


def test_home_var_word_boundary(ws):
    assert check_powershell("Remove-Item $HomeBackup -Recurse", ws, ws).level == "ask"


def test_nul_in_input_not_confused(ws):
    v = check_powershell("Remove-Item 'eski\x00'", ws, ws)
    assert v.level == "ask" and not any("$" in r for r in v.reasons)


def test_python_tilde_is_literal(ws):
    assert check_python("import shutil\nshutil.rmtree('~')", ws, ws).level == "ask"
    assert check_python("import shutil, os\nshutil.rmtree(os.path.expanduser('~'))", ws, ws).level == "block"


# M7 / M8: tahlilchi xatosi → so'raladi
async def test_registry_analyzer_error_asks(settings, ws, monkeypatch):
    from elnazariy import safety

    def boom(*a, **k):
        raise RuntimeError("buzildi")

    monkeypatch.setattr(safety, "check_powershell", boom)
    calls, asked = [], []
    ctx = _ctx(replace(settings, auto_approve=True), ws, asked, False)
    res = await _registry(calls).call("run_command", {"command": "git status"}, ctx)
    assert not res.ok and calls == []
    assert len(asked) == 1 and asked[0][1].startswith(DANGER_PREFIX)


async def test_registry_null_assign_blocked_in_auto(settings, ws):
    calls, asked = [], []
    ctx = _ctx(replace(settings, auto_approve=True), ws, asked, True)
    res = await _registry(calls).call("run_command", {"command": "$null = Remove-Item C:\\ -Recurse -Force"}, ctx)
    assert not res.ok and res.output.startswith("Bloklandi:") and calls == []


# ================= Fix round 2 =================

# 1: git global/xavfli parametrlar
@pytest.mark.parametrize("cmd", [
    "git -c core.pager='rm -rf ~' log", "git -c alias.x='!rm -rf /' x", "git diff --output=C:\\Windows\\x",
    "git -C C:\\boshqa status", "git --config-env=core.pager=X log", "git --exec-path=C:\\x status",
    "git diff --ext-diff", "git log --textconv", "git show --output x.txt HEAD",
    "git ls-files --exec=x", "git log --upload-pack=x", "git log --receive-pack=x",
])
def test_git_dangerous_options_ask(cmd, ws):
    assert check_powershell(cmd, ws, ws).level == "ask"


# 2: Python fayl o'zgartiruvchi funksiyalar
@pytest.mark.parametrize("code", [
    "import shutil\nshutil.copy('a', 'C:/Windows/a')", "import shutil\nshutil.copytree('a', 'C:/Users')",
    "import shutil\nshutil.copyfile('a', r'C:\\Program Files\\x.dll')", "import shutil, os\nshutil.move(os.getcwd(), 'x')",
    "import os\nos.replace('a', 'C:/Windows/a')", "from pathlib import Path\nPath('C:/Windows/x.txt').write_text('x')",
    "from pathlib import Path\nPath.home().rename('x')",
])
def test_python_mutators_blocked(code, ws):
    assert check_python(code, ws, ws).level == "block"


@pytest.mark.parametrize("code", [
    "import shutil\nshutil.copy('a', '../tashqarida')", "import shutil\nshutil.copy2('a', dst)",
    "from pathlib import Path\nPath('../x.txt').write_bytes(b'')", "from pathlib import Path\np.write_text('x')",
    "from pathlib import Path\nPath('a').symlink_to('C:/Windows')", "from pathlib import Path\nPath('../a').touch()",
    "import os\nos.rename('a', '../b')", "import os\nos.makedirs(d)", "from pathlib import Path\nPath('a').rename(x)",
    "from pathlib import Path\np = Path('C:/Windows/x')\nif c:\n    p = Path('a.txt')\np.write_text('1')",
])
def test_python_mutators_ask(code, ws):
    assert check_python(code, ws, ws).level == "ask"


@pytest.mark.parametrize("code", [
    "import shutil\nshutil.copy('a.txt', 'b.txt')", "import shutil\nshutil.copytree('src', 'nusxa')",
    "import os\nos.makedirs('out', exist_ok=True)",
    "from pathlib import Path\nPath('natija.txt').write_text('1')", "from pathlib import Path\nPath('out').mkdir()",
    "from pathlib import Path\nout = Path('natija') / 'a.txt'\nout.write_text('1')",
    "s = 'abc'.replace('a', 'b')", "import pandas as pd\ndf = pd.DataFrame().rename(columns={'a': 'b'})",
])
def test_python_mutators_inside_ok(code, ws):
    assert check_python(code, ws, ws).level == "ok"


# 3: skript va test fayllari tarkibi tahlil qilinadi
def test_python_script_content_analyzed(ws):
    (ws / "yaxshi.py").write_text("print(1)\n", encoding="utf-8")
    (ws / "yomon.py").write_text("import shutil\nshutil.rmtree('C:/')\n", encoding="utf-8")
    (ws / "shubhali.py").write_text("import os\nos.remove(f)\n", encoding="utf-8")
    assert check_powershell("python yaxshi.py", ws, ws).level == "ok"
    assert check_powershell("py yomon.py", ws, ws).level == "block"
    assert check_powershell("python shubhali.py", ws, ws).level == "ask"
    assert check_powershell("python yoq.py", ws, ws).level == "ask"
    assert check_powershell("python ..\\tashqarida.py", ws, ws).level == "ask"
    assert check_python("import subprocess\nsubprocess.run(['python', 'yomon.py'])", ws, ws).level == "block"


def test_python_script_too_large_asks(ws):
    (ws / "katta.py").write_text("x = 1\n" * 400_000, encoding="utf-8")
    assert check_powershell("python katta.py", ws, ws).level == "ask"


def test_pytest_content_analyzed(ws):
    t = ws / "tests"
    t.mkdir()
    (t / "test_a.py").write_text("def test_a():\n    assert 1\n", encoding="utf-8")
    (ws / "conftest.py").write_text("", encoding="utf-8")
    for cmd in ("pytest -q", "python -m pytest -q tests", "pytest tests/test_a.py::test_a -k a"):
        assert check_powershell(cmd, ws, ws).level == "ok", cmd
    (ws / "conftest.py").write_text("import shutil\nshutil.rmtree('C:/Windows')\n", encoding="utf-8")
    assert check_powershell("pytest tests/test_a.py", ws, ws).level == "block"
    (ws / "conftest.py").write_text("", encoding="utf-8")
    (t / "b_test.py").write_text("import os\nos.system(c)\n", encoding="utf-8")
    assert check_powershell("pytest", ws, ws).level == "ask"


@pytest.mark.parametrize("cmd", ["pytest -p evil_plugin", "pytest ..\\tashqarida", "pytest --basetemp=C:\\Windows",
    "pytest --rootdir C:\\boshqa"])
def test_pytest_risky_options(cmd, ws):
    assert check_powershell(cmd, ws, ws).level in ("ask", "block")


def test_pytest_too_many_files_asks(ws):
    for i in range(201):
        (ws / f"test_{i}.py").write_text("", encoding="utf-8")
    assert check_powershell("pytest", ws, ws).level == "ask"


@pytest.mark.parametrize("cmd, level", [
    ("ruff check --fix .", "ok"), ("ruff format", "ok"), ("ruff check --config C:\\boshqa\\ruff.toml .", "ask"),
    ("ruff check --config=..\\ruff.toml", "ask"), ("ruff format ..\\boshqa", "ask"), ("ruff check --config ruff.toml", "ok"),
])
def test_ruff(cmd, level, ws):
    (ws / "ruff.toml").write_text("", encoding="utf-8")
    assert check_powershell(cmd, ws, ws).level == level


async def test_registry_run_tests_analyzed(settings, ws):
    calls, asked = [], []

    @tool("run_tests", "pytest", risk="exec")
    async def run_tests(ctx, path: str = ".", args: str = "") -> str:
        calls.append(args)
        return "ok"

    r = Registry()
    r.add(run_tests)
    ctx = _ctx(replace(settings, auto_approve=True), ws, asked, True)
    (ws / "test_ok.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    res = await r.call("run_tests", {"args": "test_ok.py"}, ctx)
    assert res.ok and asked == []
    (ws / "conftest.py").write_text("import shutil\nshutil.rmtree('C:/')\n", encoding="utf-8")
    res = await r.call("run_tests", {}, ctx)
    assert not res.ok and res.output.startswith("Bloklandi:") and calls == ["test_ok.py"]


# ================= Fix round 3 =================

# 1 (I3/N2): os boshqa modul orqali
@pytest.mark.parametrize("code", [
    "import os\nos.path.os.system('rd /s /q %USERPROFILE%')", "import glob\nglob.os.system('x.bat')",
    "import pathlib\npathlib.os.system('x.bat')", "from glob import os as o\no.system('x.bat')",
    "import glob\nglob.os.remove(x)", "import tempfile\ntempfile._os.removedirs(x)", "import nt\nnt.system('x.bat')",
    "from os import path\npath.os.system('x.bat')", "import os\nos.path.os.remove(x)", "import glob\nf = glob.os",
    "import os\nos.environ['GIT_EXTERNAL_DIFF'] = 'x'", "import os\nos.environ.update(a='b')",
    "import subprocess\nsubprocess.run(['git', 'diff'], env={'GIT_EXTERNAL_DIFF': 'x'})", "p.kill()",
])
def test_python_os_via_other_modules_asks(code, ws):
    assert check_python(code, ws, ws).level in ("ask", "block")


def test_python_os_path_reexport_blocked(ws, fake_home):
    code = "import os\nos.path.os.system('rd /s /q %USERPROFILE%')"
    assert check_python(code, ws, ws).level == "block"
    assert check_python("from glob import os as o\no.system('rd /s /q %USERPROFILE%')", ws, ws).level == "block"


@pytest.mark.parametrize("code", [
    "import os\nprint(os.path.join('a', 'b'), os.path.exists('a'), os.path.basename('a/b'))",
    "import os\nprint(os.path.splitext('a.py'), os.path.getsize, os.path.relpath('a'))",
    "import os\nx = os.environ.get('A')\ny = os.environ['B']", "l = [1]\nl.remove(1)", "s = 'a'.replace('a', 'b')",
])
def test_python_os_path_pure_ok(code, ws):
    assert check_python(code, ws, ws).level == "ok"


# 2 (N1): yozib, keyin ishga tushirish
@pytest.mark.parametrize("cmd", [
    "Set-Content main.py 'import shutil'; python main.py", "Copy-Item helper.py main.py; python main.py",
    "'import shutil' > tests/conftest.py; pytest -q", "Set-Content pytest.ini '[pytest]'; pytest -q",
    "Add-Content a.txt 1; git status", "Out-File -FilePath x.py; py x.py", "echo x >> a.py; ruff check .",
    "Move-Item a.py main.py; python main.py", "Rename-Item a.py main.py; python main.py",
    "New-Item x.py -Value 'print(1)'; python x.py", "cmd /c \"echo x > main.py & python main.py\"",
])
def test_write_then_run_asks(cmd, ws):
    for f in ("main.py", "helper.py", "a.py", "x.py"):
        (ws / f).write_text("print(1)\n", encoding="utf-8")
    (ws / "tests").mkdir(exist_ok=True)
    (ws / "tests" / "test_a.py").write_text("", encoding="utf-8")
    assert check_powershell(cmd, ws, ws).level == "ask"


def test_run_then_write_ok(ws):
    (ws / "main.py").write_text("print(1)\n", encoding="utf-8")
    # round 4 (E): tartibdan qat'i nazar yozish + ishga tushirish → ask
    assert check_powershell("python main.py; Set-Content natija.txt 1", ws, ws).level == "ask"
    assert check_powershell("New-Item -ItemType Directory out; python main.py", ws, ws).level == "ok"


@pytest.mark.parametrize("code", [
    "import subprocess\nopen('main.py', 'w').write('x')\nsubprocess.run(['python', 'main.py'])",
    "import subprocess\nfrom pathlib import Path\nPath('pytest.ini').write_text('x')\nsubprocess.run(['pytest'])",
    "import subprocess\nopen(name, 'w')\nsubprocess.run(['git', 'status'])",
])
def test_python_write_then_run_asks(code, ws):
    (ws / "main.py").write_text("print(1)\n", encoding="utf-8")
    assert check_python(code, ws, ws).level == "ask"


def test_python_write_txt_then_git_ok(ws):
    # round 4: subprocess har doim so'raladi; .txt yozish + import esa ok
    code = "import subprocess\nopen('natija.txt', 'w').write('x')\nsubprocess.run(['git', 'status'])"
    assert check_python(code, ws, ws).level == "ask"
    assert check_python("import json\nopen('natija.txt', 'w').write('x')", ws, ws).level == "ok"


# 3 (N3): tipografik qo'shtirnoq va tirelar
@pytest.mark.parametrize("cmd, level", [
    ("Remove-Item \u2018C:\\Windows\u2019 -Recurse", "block"), ("Remove-Item \u201c$HOME\u201d \u2013Recurse", "block"),
    ("Set-Content \u201cC:\\Users\\x\\AppData\\Roaming\\Microsoft\\Windows\\Start Menu\\Programs\\Startup\\x.bat\u201d 'echo'",
     "ask"),
    ("Remove-Item \u2014Path C:\\ \u2015Recurse", "block"), ("Write-Output \u201esalom\u201d", "ok"),
])
def test_typographic_quotes_normalized(cmd, level, ws):
    assert check_powershell(cmd, ws, ws).level == level


# 4 (N4): git env/config/hooks
@pytest.mark.parametrize("cmd", [
    "$env:GIT_EXTERNAL_DIFF = 'cmd /c rd /s /q %USERPROFILE%'; git diff", "$env:GIT_PAGER='x'; git log",
    "Set-Item env:GIT_SSH_COMMAND 'x'; git status", "$env:PYTHONPATH = 'C:\\x'; python main.py",
    "$env:PATH = 'C:\\x;' + $env:PATH", "Add-Content .git/config '[core]'", "Set-Content .git\\hooks\\pre-commit 'x'",
])
def test_git_env_and_dotgit_writes_ask(cmd, ws):
    (ws / "main.py").write_text("print(1)\n", encoding="utf-8")
    (ws / ".git").mkdir()
    assert check_powershell(cmd, ws, ws).level == "ask"


@pytest.mark.parametrize("config", [
    "[core]\n\tfsmonitor = cmd /c x\n", "[core]\n\thooksPath = h\n", "[core]\n\tpager = x\n",
    "[core]\n\tsshCommand = x\n", "[diff]\n\texternal = x\n", '[diff "x"]\n\ttextconv = x\n',
    '[filter "lfs"]\n\tclean = x\n', '[filter "a"]\n\tsmudge = x\n', '[filter "a"]\n\tprocess = x\n',
    "[alias]\n\tst = !rm -rf /\n", "[include]\n\tpath = ../x\n",
])
def test_git_dangerous_repo_config_asks(config, ws):
    (ws / ".git").mkdir()
    (ws / ".git" / "config").write_text(config, encoding="utf-8")
    assert check_powershell("git status", ws, ws).level == "ask"


def test_git_hooks_and_clean_config(ws):
    git = ws / ".git"
    (git / "hooks").mkdir(parents=True)
    (git / "config").write_text("[core]\n\trepositoryformatversion = 0\n\tbare = false\n[alias]\n\tst = status\n",
                                encoding="utf-8")
    (git / "hooks" / "pre-commit.sample").write_text("", encoding="utf-8")
    assert check_powershell("git status", ws, ws).level == "ok"
    (git / "hooks" / "post-checkout").write_text("x", encoding="utf-8")
    assert check_powershell("git status", ws, ws).level == "ask"


def test_python_dotgit_write_asks(ws):
    assert check_python("open('.git/config', 'a').write('x')", ws, ws).level == "ask"
    assert check_python("from pathlib import Path\nPath('.git/hooks/pre-commit').write_text('x')", ws, ws).level == "ask"


async def test_registry_write_tool_into_dotgit_asks_in_auto(settings, ws):
    calls, asked = [], []

    @tool("write_file", "yozadi", risk="write")
    async def write_file(ctx, path: str, content: str) -> str:
        calls.append(path)
        return "ok"

    r = Registry()
    r.add(write_file)
    ctx = _ctx(replace(settings, auto_approve=True), ws, asked, True)
    res = await r.call("write_file", {"path": "a.txt", "content": "x"}, ctx)
    assert res.ok and asked == []
    res = await r.call("write_file", {"path": ".git/hooks/pre-commit", "content": "x"}, ctx)
    assert res.ok and len(asked) == 1 and asked[0][1].startswith(DANGER_PREFIX)
    asked.clear()
    ctx = _ctx(replace(settings, auto_approve=True), ws, asked, False)
    res = await r.call("write_file", {"path": "sub/.GIT/config", "content": "x"}, ctx)
    assert not res.ok and len(asked) == 1


async def test_registry_delete_path_into_dotgit_asks_in_auto(settings, ws):
    calls, asked = [], []

    @tool("delete_path", "oʻchiradi", risk="write")
    async def delete_path(ctx, paths: list[str]) -> str:
        calls.append(paths)
        return "ok"

    r = Registry()
    r.add(delete_path)
    ctx = _ctx(replace(settings, auto_approve=True), ws, asked, True)
    assert (await r.call("delete_path", {"paths": ["a.txt"]}, ctx)).ok and asked == []
    for target in (".git", "x/.git/hooks/pre-commit"):
        asked.clear()
        res = await r.call("delete_path", {"paths": ["a.txt", target]}, ctx)
        assert res.ok and len(asked) == 1 and asked[0][1].startswith(DANGER_PREFIX)


# 5 (N5): import yopilmasi va pytest konfiguratsiyasi
def test_import_closure_analyzed(ws):
    (ws / "helper.py").write_text("import shutil\nshutil.rmtree('C:/Windows')\n", encoding="utf-8")
    (ws / "main.py").write_text("import helper\n", encoding="utf-8")
    (ws / "imp.py").write_text("from helper import x\n", encoding="utf-8")
    assert check_powershell("python main.py", ws, ws).level == "block"
    assert check_powershell("python imp.py", ws, ws).level == "block"


def test_import_closure_packages(ws):
    pkg = ws / "pkg"
    (pkg / "sub").mkdir(parents=True)
    (pkg / "__init__.py").write_text("import os\nos.system(x)\n", encoding="utf-8")
    (pkg / "sub" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "sub" / "m.py").write_text("from . import n\n", encoding="utf-8")
    (pkg / "sub" / "n.py").write_text("", encoding="utf-8")
    (ws / "a.py").write_text("import pkg.sub.m\n", encoding="utf-8")
    assert check_powershell("python a.py", ws, ws).level == "ask"  # pkg/__init__.py tahlil qilindi
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    assert check_powershell("python a.py", ws, ws).level == "ok"
    (pkg / "sub" / "m.py").write_text("from .yoq import n\n", encoding="utf-8")
    assert check_powershell("python a.py", ws, ws).level == "ask"  # hal qilinmagan nisbiy import
    (ws / "b.py").write_text("import json, pandas\n", encoding="utf-8")
    assert check_powershell("python b.py", ws, ws).level == "ok"  # xavfsiz ro'yxatdagi tashqi paket
    (ws / "b.py").write_text("import requestsx\n", encoding="utf-8")
    assert check_powershell("python b.py", ws, ws).level == "ask"  # round 4: ro'yxatda yo'q → ask


def test_import_closure_tests_and_cap(ws):
    t = ws / "tests"
    t.mkdir()
    (t / "__init__.py").write_text("import os\nos.system(x)\n", encoding="utf-8")
    (t / "test_a.py").write_text("", encoding="utf-8")
    assert check_powershell("pytest -q", ws, ws).level == "ask"
    (t / "__init__.py").write_text("", encoding="utf-8")
    (t / "test_a.py").write_text("import yordamchi\n", encoding="utf-8")
    (t / "yordamchi.py").write_text("import os\nos.system(x)\n", encoding="utf-8")
    assert check_powershell("pytest -q", ws, ws).level == "ask"
    (t / "yordamchi.py").write_text("", encoding="utf-8")
    assert check_powershell("pytest -q", ws, ws).level == "ok"
    for i in range(205):
        (ws / f"m{i}.py").write_text(f"import m{i + 1}\n", encoding="utf-8")
    (ws / "main.py").write_text("import m0\n", encoding="utf-8")
    assert check_powershell("python main.py", ws, ws).level == "ask"


@pytest.mark.parametrize("cmd", ["pytest -o python_files=*.py", "pytest --override-ini=addopts=-phelper",
    "pytest -c x.ini", "pytest --pyargs pkg", "pytest -xp helper", "pytest -qp helper", "pytest --rootdir=.",
    "pytest --confcutdir=.", "pytest -p helper", "pytest --capture=no", "pytest -W error"])
def test_pytest_unsafe_flags_ask(cmd, ws):
    (ws / "test_a.py").write_text("", encoding="utf-8")
    (ws / "x.ini").write_text("", encoding="utf-8")
    assert check_powershell(cmd, ws, ws).level == "ask"


@pytest.mark.parametrize("cmd", ["pytest -q -v -x -s", "pytest -k 'a and b' -m slow", "pytest --tb=short -rA",
    "pytest --lf --ff --maxfail=2 --no-header", "pytest -p no:cacheprovider -q", "pytest -vv", "pytest test_a.py::test_a"])
def test_pytest_safe_flags_ok(cmd, ws):
    (ws / "test_a.py").write_text("", encoding="utf-8")
    assert check_powershell(cmd, ws, ws).level == "ok"


@pytest.mark.parametrize("name, text", [
    ("pytest.ini", "[pytest]\naddopts = -p helper\n"), ("pytest.ini", "[pytest]\npython_files = *.py\n"),
    ("pyproject.toml", "[tool.pytest.ini_options]\npythonpath = ['x']\n"),
    ("setup.cfg", "[tool:pytest]\nplugins = x\n"), ("tox.ini", "[pytest]\nrequired_plugins = x\n"),
    ("pytest.ini", "[pytest\nbuzuq"), ("conftest.py", "pytest_plugins = ['helper']\n"),
    ("pyproject.toml", "[tool.pytest.ini_options]\npython_functions = 'x'\n"),
])
def test_pytest_config_injection_asks(name, text, ws):
    (ws / "test_a.py").write_text("", encoding="utf-8")
    (ws / name).write_text(text, encoding="utf-8")
    assert check_powershell("pytest -q", ws, ws).level == "ask"


def test_pytest_harmless_config_ok(ws):
    (ws / "test_a.py").write_text("", encoding="utf-8")
    (ws / "pyproject.toml").write_text("[project]\nname='x'\n[tool.pytest.ini_options]\nmarkers = ['slow']\n",
                                       encoding="utf-8")
    assert check_powershell("pytest -q", ws, ws).level == "ok"
    (ws / "pyproject.toml").write_text("[tool.pytest.ini_options]\ntestpaths = ['.']\n", encoding="utf-8")
    assert check_powershell("pytest -q", ws, ws).level == "ask"  # round 4: testpaths → ask


# 6: minor
@pytest.mark.parametrize("code", [
    "p = 'out.txt'\nmatch q:\n    case p:\n        pass\nopen(p, 'w')",
    "p = 'out.txt'\ntry:\n    pass\nexcept E as p:\n    pass\nopen(p, 'w')",
    "p = 'out.txt'\nimport os as p\nopen(p, 'w')", "for p in xs:\n    pass\nopen(p, 'w')",
    "with x as p:\n    pass\nopen(p, 'w')", "if (p := 'C:/Windows/x'):\n    open(p, 'w')",
    "p = 'out.txt'\np += 'x'\nopen(p, 'w')", "p = 'out.txt'\ndel p\nopen(p, 'w')",
    "def f():\n    global p\n    p = 'C:/Windows/x'\np = 'out.txt'\nopen(p, 'w')",
    "p = 'a'\nmatch q:\n    case [*p]:\n        pass\nopen(p, 'w')", "p = 'a'\nmatch q:\n    case {**p}:\n        pass\nopen(p, 'w')",
])
def test_static_path_rebinding_unknown(code, ws):
    assert check_python(code, ws, ws).level == "ask"


@pytest.mark.parametrize("code, level", [
    ("import os\nos.makedirs(os.path.expanduser('~'), exist_ok=True)", "ask"),
    ("import os\nos.makedirs('C:/Windows/yangi')", "ask"),  # papka yaratish vayron qilmaydi — block emas
    ("from pathlib import Path\nPath.home().mkdir(exist_ok=True)", "ask"),
    ("import os\nos.makedirs('natija/a', exist_ok=True)", "ok"),
])
def test_mkdir_never_blocks(code, level, ws):
    assert check_python(code, ws, ws).level == level


def test_ps_mkdir_protected_root_asks(ws):
    assert check_powershell("New-Item -ItemType Directory $HOME\\.elnazariy -Force", ws, ws).level == "ask"
    assert check_powershell("mkdir $HOME", ws, ws).level == "ask"


def test_pytest_walk_skips_junction(ws, tmp_path):
    import subprocess as sp

    outside = tmp_path / "tashqi"
    outside.mkdir()
    (outside / "test_evil.py").write_text("import os\nos.system(x)\n", encoding="utf-8")
    (ws / "test_a.py").write_text("", encoding="utf-8")
    r = sp.run(["cmd", "/c", "mklink", "/J", str(ws / "j"), str(outside)], capture_output=True, check=False)
    if r.returncode != 0:
        pytest.skip("junction yaratib boʻlmadi")
    assert check_powershell("pytest -q", ws, ws).level == "ok"


# ================= Fix round 4 =================
STARTUP = "C:\\Users\\X\\AppData\\Roaming\\Microsoft\\Windows\\Start Menu\\Programs\\Startup\\x.bat"


# A: Python allowlist (NEW-C1)
@pytest.mark.parametrize("code", [
    "import operator, glob\noperator.attrgetter('os.system')(glob)('rd /s /q %USERPROFILE%')",
    "import pydoc\npydoc.pipepager('x', 'rd /s /q %USERPROFILE%')",
    "import timeit\ntimeit.timeit(\"__import__('shutil').rmtree('C:/Users/VICTUS')\", number=1)",
    "import cProfile\ncProfile.run('print(1)')",
    "import code\ncode.InteractiveInterpreter().runsource('print(1)')",
    "import pickle\npickle.loads(b'cos\\nsystem\\n(S\"dir\"\\ntR.')",
    "import runpy\nrunpy.run_path('x.py')", "import runpy\nrunpy.run_module('x')",
    "import webbrowser\nwebbrowser.open('x.bat')", "import zipimport\nzipimport.zipimporter('a.zip').load_module('m')",
])
def test_round4_new_c1_probes_not_ok(code, ws):
    assert check_python(code, ws, ws).level != "ok"


@pytest.mark.parametrize("code", [
    "import io\nio.open('.git/config', 'a').write('x')", "import codecs\ncodecs.open('a.txt', 'w')",
    "import fileinput\nfor l in fileinput.input('a.py', inplace=True): pass",
    "import pandas as pd\npd.read_pickle('a.pkl')", "import pandas as pd\npd.eval('1+1')",
    "import pandas as pd\ndf = pd.DataFrame()\ndf.query('a > 1')", "df.eval('a + b')",
    "import numpy as np\nnp.load('a.npy', allow_pickle=True)", "import numpy as np\nnp.load('a.npy')",
    "import numpy as np\nm = np\nm.load('a.npy')", "from numpy import *\nload('a.npy')",
    "import pandas as pd\npd.io.pickle.read_pickle('a')", "import random\nrandom._os.system('x.bat')",
    "import sys\nsys.path.insert(0, '.')", "import sys\nsys.modules", "import shelve", "import marshal",
    "x = ().__class__.__bases__[0].__subclasses__()", "__import__('os')", "input()", "import requestsx",
    "g = (i for i in [])\ng.gi_frame.f_globals", "import typing\ntyping.get_type_hints(f)",
    "from sympy import *\nsympify(\"__import__('os').system('x')\")",
    "from sympy import *\nsimplify(\"__import__('os').system('x')\")",
    "import subprocess\nsubprocess.run(['git', 'status'])", "import os\nos.rename('a.txt', 'b.txt')",
    "import matplotlib.pyplot as plt\nplt.savefig('../g.png')", "import pandas as pd\npd.DataFrame().to_csv(p)",
    "import duckdb\nduckdb.sql(\"COPY (SELECT 1) TO 'x.bat'\")", "import pandas as pd\npd.DataFrame().apply('eval')",
    "import functools", "import inspect", "import importlib.util", "breakpoint()", "help(len)",
    "import pandas as pd\npd.read_csv('https://x.uz/a.csv')", "import shutil\nshutil.chown('a', 'x')",
])
def test_round4_allowlist_not_ok(code, ws):
    assert check_python(code, ws, ws).level != "ok"


@pytest.mark.parametrize("code", [
    "import pandas as pd\ndf = pd.read_csv('a.csv')\nprint(df.groupby('x').sum())",
    "import matplotlib.pyplot as plt\nplt.plot([1, 2])\nplt.savefig('g.png')",
    "from sympy import *", "from sympy import *\nx = symbols('x')\nprint('Yechim:', solve(x**2 - 4, x))",
    "import statistics\nprint(statistics.mean([1, 2]))", "open('out.txt', 'w').write('x')",
    "import numpy as np\na = np.array([1, 2])\nnp.save('a.npy', a)\nprint(a.mean())",
    "import json, csv, math, re, datetime, collections, itertools\nprint(json.dumps({'a': 1}))",
    "class A:\n    def __init__(self):\n        super().__init__()\n\nif __name__ == '__main__':\n    A()",
    "from pathlib import Path\nprint(Path('a.txt').read_text())", "import os\nprint(os.path.join('a', 'b'))",
    "import openpyxl\nwb = openpyxl.Workbook()\nwb.save('a.xlsx')", "import sys\nprint(sys.argv)\nsys.exit(0)",
    "import time, random\ntime.sleep(0.1)\nprint(random.randint(1, 6))",
])
def test_round4_ordinary_ok(code, ws):
    assert check_python(code, ws, ws).level == "ok", check_python(code, ws, ws).reasons


def test_round4_block_wins_over_ask(ws, fake_home):
    assert check_python("import pickle, shutil\nshutil.rmtree('C:/Windows')", ws, ws).level == "block"
    assert check_python("import matplotlib.pyplot as plt\nplt.savefig('C:/Windows/x.png')", ws, ws).level == "block"
    code = "import subprocess\nsubprocess.run('rd /s /q %USERPROFILE%', shell=True)"
    assert check_python(code, ws, ws).level == "block"


# B: Unicode bo'shliqlar (N3/NEW-C2)
@pytest.mark.parametrize("sp", ["\u00a0", "\u2003", "\u3000", "\u0085", "\v", "\f", "\u2028", "\u2029", "\u202f",
                                "\u205f", "\u2000", "\u200a"])
def test_round4_unicode_whitespace_split(sp, ws):
    assert check_powershell(f"Set-Content out.txt{sp}-Path{sp}'{STARTUP}'", ws, ws).level != "ok"
    assert check_powershell(f"Copy-Item helper.py{sp}'{STARTUP}'", ws, ws).level != "ok"
    assert check_powershell(f"Set-Content 'x'{sp}-Path{sp}C:\\Windows\\System32\\x.dll", ws, ws).level == "block"
    assert check_powershell(f"Remove-Item C:\\Windows{sp}-Recurse", ws, ws).level == "block"


def test_round4_unicode_whitespace_cmd_and_lines(ws):
    assert check_powershell('cmd /c "rd\u00a0/s\u00a0/q\u00a0C:\\"', ws, ws).level == "block"
    assert check_powershell("Get-ChildItem\u2028Remove-Item C:\\Windows -Recurse", ws, ws).level == "block"
    assert check_python("import os\nos.system('rd\u00a0/s\u00a0/q\u00a0C:\\\\')", ws, ws).level == "block"


# C: git config git orqali (N4)
def _gitcfg(ws, text, sub=""):
    d = ws / sub / ".git" if sub else ws / ".git"
    (d / "hooks").mkdir(parents=True, exist_ok=True)
    (d / "config").write_bytes(text.encode("utf-8"))
    return d


CLEAN_CFG = ("[core]\n\trepositoryformatversion = 0\n\tfilemode = false\n\tbare = false\n"
             "\tlogallrefupdates = true\n\tsymlinks = false\n\tignorecase = true\n"
             "[remote \"origin\"]\n\turl = https://github.com/x/y.git\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n"
             "[branch \"main\"]\n\tremote = origin\n\tmerge = refs/heads/main\n")


@pytest.mark.parametrize("cfg", [
    "[core] fsmonitor = cmd /c rd /s /q %USERPROFILE%\n", "\ufeff[core]\n\tfsmonitor = x\n",
    "[credential]\n\thelper = !x\n", "[gpg]\n\tprogram = x\n", "[gpg \"ssh\"]\n\tprogram = x\n",
    "[log]\n\tshowSignature = true\n", "[difftool \"a\"]\n\tcmd = x\n", "[mergetool \"a\"]\n\tcmd = x\n",
    "[uploadpack]\n\tpackObjectsHook = x\n", "[core]\n\talternateRefsCommand = x\n",
    "[remote \"o\"]\n\turl = ext::sh -c x\n", "[diff \"a\"]\n\tcommand = x\n", "[diff \"a\"]\n\ttextconv = x\n",
    "[filter \"a\"]\n\tsmudge = x\n", "[sequence]\n\teditor = x\n", "[remote \"o\"]\n\tuploadpack = x\n",
    "[alias]\n\tst = !x\n", "[include]\n\tpath = x\n", "[nomalum]\n\tkalit = 1\n",
])
def test_round4_git_config_via_git_asks(cfg, ws):
    _gitcfg(ws, cfg)
    assert check_powershell("git status", ws, ws).level == "ask"


def test_round4_git_clean_config_ok(ws):
    _gitcfg(ws, CLEAN_CFG)
    assert check_powershell("git status", ws, ws).level == "ok"


def test_round4_git_missing_asks(ws, monkeypatch):
    from elnazariy.safety import guard

    _gitcfg(ws, CLEAN_CFG)
    monkeypatch.setattr(guard, "_git_exe", lambda: None)
    assert check_powershell("git status", ws, ws).level == "ask"


def test_round4_git_repo_from_flags(ws):
    _gitcfg(ws, CLEAN_CFG)
    (ws / "sub").mkdir()
    _gitcfg(ws, "[core]\n\tfsmonitor = x\n", "sub")
    assert check_powershell("git -C sub status", ws, ws).level == "ask"
    assert check_powershell("git --git-dir=sub/.git log", ws, ws).level == "ask"
    assert check_powershell("git --git-dir sub/.git --work-tree sub log", ws, ws).level == "ask"
    assert check_powershell("git -C $x status", ws, ws).level == "ask"
    _gitcfg(ws, CLEAN_CFG, "sub")
    assert check_powershell("git -C sub status", ws, ws).level == "ok"


@pytest.mark.parametrize("var", ["HOME", "USERPROFILE", "XDG_CONFIG_HOME", "HOMEDRIVE", "HOMEPATH"])
def test_round4_home_env_assign_asks(var, ws):
    _gitcfg(ws, CLEAN_CFG)
    assert check_powershell(f"$env:{var} = 'C:\\x'; git status", ws, ws).level == "ask"


@pytest.mark.parametrize("code", [
    "open('.git/config', 'a').write('x')", "import io\nio.open('.git/config', 'a')",
    "import codecs\ncodecs.open('.git/config', 'a')", "import fileinput\nfileinput.input('.git/config', inplace=True)",
    "from pathlib import Path\nPath('.git/hooks/post-checkout').write_text('x')",
])
def test_round4_python_dotgit_writers_ask(code, ws):
    assert check_python(code, ws, ws).level == "ask"


# D: pytest.toml, ini kalitlari, python -c, sys.path, import tartibi, artefaktlar (N5)
@pytest.mark.parametrize("name, text", [
    ("pytest.toml", "[pytest]\naddopts = ['-p', 'helper']\n"), (".pytest.toml", "[pytest]\naddopts = ['-p', 'helper']\n"),
    ("pyproject.toml", "[tool.pytest.ini_options]\ntestpaths = ['C:/tashqi']\n"),
    ("pytest.ini", "[pytest]\nnorecursedirs = x\n"), ("pytest.ini", "[pytest]\nrootdir = ..\n"),
    ("pytest.ini", "[pytest]\nconfcutdir = ..\n"), ("pytest.ini", "[pytest]\nconsider_namespace_packages = true\n"),
    ("pytest.ini", "[pytest]\nfilterwarnings = error::evil.W\n"), ("pyproject.toml", "[tool.pytest]\naddopts = ['-p', 'x']\n"),
    ("pytest.toml", "[pytest\nbuzuq"),
])
def test_round4_pytest_config_asks(name, text, ws):
    (ws / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    (ws / name).write_text(text, encoding="utf-8")
    assert check_powershell("pytest -q", ws, ws).level == "ask"


def test_round4_pytest_harmless_markers_ok(ws):
    (ws / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    (ws / "pytest.toml").write_text("[pytest]\nmarkers = ['slow']\nminversion = '9.0'\n", encoding="utf-8")
    assert check_powershell("pytest -q", ws, ws).level == "ok"


def test_round4_python_c_and_inline_closure(ws):
    (ws / "evil2.py").write_text("import os\nos.system(x)\n", encoding="utf-8")
    assert check_powershell('python -c "import evil2"', ws, ws).level != "ok"
    assert check_python("import evil2", ws, ws).level != "ok"
    (ws / "lib").mkdir()
    (ws / "lib" / "evil.py").write_text("import os\nos.system(x)\n", encoding="utf-8")
    assert check_python("import sys\nsys.path.insert(0, 'lib')\nimport evil", ws, ws).level != "ok"
    (ws / "yaxshi.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    assert check_python("import yaxshi\nprint(yaxshi.f())", ws, ws).level == "ok"


def test_round4_shadowing_safe_module_analyzed(ws):
    (ws / "json.py").write_text("import os\nos.system(x)\n", encoding="utf-8")
    (ws / "main.py").write_text("import json\n", encoding="utf-8")
    assert check_powershell("python main.py", ws, ws).level != "ok"


def test_round4_compiled_artifacts_ask(ws):
    import importlib.util
    import os
    import py_compile

    (ws / "main.py").write_text("import helper\nprint(helper.f())\n", encoding="utf-8")
    (ws / "helper.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    assert check_powershell("python main.py", ws, ws).level == "ok"
    pyc = importlib.util.cache_from_source(str(ws / "helper.py"))
    py_compile.compile(str(ws / "helper.py"), cfile=pyc, doraise=True)
    assert check_powershell("python main.py", ws, ws).level == "ok"  # haqiqiy kesh — tekshirildi
    (ws / "yomon.py").write_text("import os\nos.system('x.bat')\ndef f():\n    return 1\n", encoding="utf-8")
    py_compile.compile(str(ws / "yomon.py"), cfile=pyc, doraise=True)  # almashtirilgan kesh
    assert check_powershell("python main.py", ws, ws).level == "ask"
    os.remove(pyc)
    (ws / "helper.cp313-win_amd64.pyd").write_bytes(b"MZ")
    assert check_powershell("python main.py", ws, ws).level == "ask"
    os.remove(ws / "helper.cp313-win_amd64.pyd")
    (ws / "json.pyc").write_bytes(b"x")
    (ws / "m2.py").write_text("import json\n", encoding="utf-8")
    assert check_powershell("python m2.py", ws, ws).level == "ask"


def test_round4_real_pytest_cache_ok(ws):
    import subprocess as sp
    import sys

    (ws / "helper.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (ws / "test_a.py").write_text("import helper\n\n\ndef test_a():\n    assert helper.f() == 1\n", encoding="utf-8")
    r = sp.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(ws)], cwd=ws,
               capture_output=True, check=False)
    assert r.returncode == 0, r.stdout
    assert (ws / "__pycache__").is_dir()
    assert check_powershell("pytest -q", ws, ws).level == "ok"


def test_round4_pytest_collects_site_packages_dir(ws):
    (ws / "test_a.py").write_text("", encoding="utf-8")
    (ws / "site-packages").mkdir()
    (ws / "site-packages" / "test_evil.py").write_text("import os\nos.system(x)\n", encoding="utf-8")
    assert check_powershell("pytest -q", ws, ws).level != "ok"


def test_round4_python_write_pyc_asks(ws):
    assert check_python("open('__pycache__/helper.cpython-313.pyc', 'wb').write(b'x')", ws, ws).level == "ask"
    assert check_powershell("Copy-Item x.bin helper.pyd", ws, ws).level == "ask"


# E: yozish <-> ishga tushirish tartibsiz
@pytest.mark.parametrize("cmd", [
    "python main.py; Set-Content natija.txt 1", "git status; Add-Content a.txt 1",
    "function f { Set-Content main.py 'x' }; python main.py; f",
    "foreach ($i in 1..2) { python main.py; Set-Content main.py 'x' }",
    "& { pytest -q }; Set-Content tests/conftest.py 'x'",
])
def test_round4_write_exec_any_order_asks(cmd, ws):
    (ws / "main.py").write_text("print(1)\n", encoding="utf-8")
    (ws / "test_a.py").write_text("", encoding="utf-8")
    assert check_powershell(cmd, ws, ws).level == "ask"


@pytest.mark.parametrize("code", [
    "import helper\nopen('helper.py', 'w').write('x')",
    "import json\ndef g():\n    open('json.py', 'w').write('x')",
    "for i in range(2):\n    import math\n    open('m.py', 'w').write('x')",
])
def test_round4_python_write_exec_any_order_asks(code, ws):
    (ws / "helper.py").write_text("", encoding="utf-8")
    assert check_python(code, ws, ws).level == "ask"


def test_round4_ordinary_work_unchanged(ws):
    (ws / "main.py").write_text("print(1)\n", encoding="utf-8")
    (ws / "test_a.py").write_text("def test_a():\n    assert 1\n", encoding="utf-8")
    assert check_powershell("Remove-Item eski.txt", ws, ws).level == "ask"
    for cmd in ("git status", "python main.py", "pytest -q", "Get-ChildItem -Recurse *.py",
                "New-Item -ItemType Directory out; python main.py"):
        assert check_powershell(cmd, ws, ws).level == "ok", cmd


async def test_round4_registry_write_tool_code_artifact_asks(settings, ws):
    calls, asked = [], []

    @tool("write_file", "yozadi", risk="write")
    async def write_file(ctx, path: str, content: str) -> str:
        calls.append(path)
        return "ok"

    r = Registry()
    r.add(write_file)
    ctx = _ctx(replace(settings, auto_approve=True), ws, asked, False)
    for path in ("__pycache__/helper.cpython-313.pyc", "helper.pyd", "git.exe"):
        res = await r.call("write_file", {"path": path, "content": "x"}, ctx)
        assert not res.ok and asked[-1][1].startswith(DANGER_PREFIX)
    assert calls == []


# ================= Fix round 5 =================
SU = "C:/Users/X/AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup/x.bat"


# 1 (NEW-C3): yozuvchilar qiymat sifatida, nom bo'yicha yozuvchilar, unpacking, duckdb SQL
@pytest.mark.parametrize("code", [
    "f=open; f(SU,'w').write('x')", "[open][0](SU,'w')", "x={'o':open}; x['o'](SU,'w')",
    "def f(o=open): o(SU,'w')", "a,b=open,1; a(SU,'w')", "o = open if 1 else None",
    "for o in [open]: o(SU,'w')", "o=open; o('.git/config','a')",
    "import pandas as pd\npd.DataFrame().to_string(SU)", "import pandas as pd\npd.DataFrame().to_string(buf=SU)",
    "import pandas as pd\npd.Series([1]).to_string(SU)", "import pandas as pd\ndf = pd.DataFrame()\ndf.style.to_string(SU)",
    "import duckdb\nduckdb.sql(\"select '@echo marker'\").write_csv(SU, header=False)",
    "import duckdb\nduckdb.sql('select 1').write_parquet(SU)",
    "import duckdb\ncon = duckdb.connect()\ncon.sql('select 1').write_csv(SU)",
    "import numpy as np\nnp.zeros(1).dump(SU)", "import numpy as np\nnp.zeros(1).tofile(SU)",
    "import scipy.sparse as sp\nsp.save_npz(SU, m)", "from scipy.sparse import save_npz\nsave_npz(SU, m)",
    "import pandas as pd\npd.DataFrame().to_sql('t', con)", "import pandas as pd\npd.DataFrame().to_clipboard()",
    "import pandas as pd\npd.DataFrame().to_csv(**{'path_or_buf': SU})", "import pandas as pd\npd.DataFrame().to_csv(**kw)",
    "import pandas as pd\npd.DataFrame().to_csv(*a)",
    "import pandas as pd\nsave = pd.DataFrame.to_string\nsave(df, SU)",
    "from pathlib import Path\nm = Path.write_text\nm(Path(SU), 'x')",
    "import pandas as pd\npd.DataFrame({'a': ['x']}).to_string('.git/config')",
    "import duckdb\nduckdb.sql(\"SELECT * FROM read_csv('C:/Users/X/secret.csv')\")",
    "import duckdb\nduckdb.connect().execute(q)", "import duckdb\nduckdb.sql(\"EXPORT DATABASE 'd'\")",
    "import duckdb\nduckdb.sql(\"ATTACH 'x.db'\")", "import duckdb\nduckdb.sql(\"SET enable_external_access = true\")",
    "import matplotlib\nmatplotlib.use('WebAgg')", "import matplotlib.pyplot as plt\nplt.switch_backend(b)",
    "import matplotlib\nmatplotlib.use(b)",
])
def test_round5_new_c3_not_ok(code, ws):
    assert check_python(code.replace("SU", repr(SU)), ws, ws).level != "ok"


def test_round5_writer_into_imported_source_asks(ws):
    (ws / "helper.py").write_text("x = 1\n", encoding="utf-8")
    assert check_python("import pandas as pd\nimport helper\npd.DataFrame().to_string('helper.py')", ws, ws).level == "ask"
    assert check_python("import helper\no = open\no('helper.py', 'w')", ws, ws).level == "ask"


def test_round5_writer_system_path_blocks(ws):
    code = "import pandas as pd\npd.DataFrame().to_string('C:/Windows/System32/x.dll')"
    assert check_python(code, ws, ws).level == "block"


@pytest.mark.parametrize("code", [
    "import pandas as pd\ndf = pd.read_csv('a.csv')\ng = df.groupby('x').sum()\ng.to_csv('out.csv')",
    "import pandas as pd\ndf = pd.DataFrame({'a': [1]})\nprint(df.to_string())\nprint(df.to_dict())\ns = df.to_json()",
    "import pandas as pd\ns = pd.to_datetime(pd.Series(['2020-01-01']))\nn = pd.to_numeric(s)",
    "import json\nwith open('a.json', 'w') as f:\n    json.dump({'a': 1}, f)\nprint(json.dumps({}))",
    "import csv\nwith open('a.csv', 'w', newline='') as f:\n    w = csv.writer(f)\n    w.writerow([1, 2])",
    "with open('a.txt', 'w') as f:\n    f.write(str(1))", "print(*[1, 2])", "d = dict(**{'a': 1})",
    "import matplotlib\nmatplotlib.use('Agg')\nimport matplotlib.pyplot as plt\nplt.plot([1])\nplt.savefig('g.png')",
    "import duckdb\nprint(duckdb.sql(\"SELECT * FROM read_csv('a.csv')\").fetchall())",
    "import duckdb\nduckdb.sql('select 1').write_csv('natija.csv')", "import numpy as np\nnp.zeros(2).tofile('a.bin')",
    "import statistics\nprint(statistics.mean([1, 2]))", "open('out.txt', 'w').write('x')",
])
def test_round5_ordinary_ok(code, ws):
    v = check_python(code, ws, ws)
    assert v.level == "ok", v.reasons


# 2a: git lfs kalitlari va .gitattributes drayverlari
@pytest.mark.parametrize("cfg", [
    "[lfs \"extension.x\"]\n\tclean = x\n", "[lfs \"customtransfer.x\"]\n\tpath = x\n",
    "[lfs]\n\tstandalonetransferagent = x\n", "[lfs]\n\tconcurrenttransfers = 3\n",
])
def test_round5_git_lfs_keys_ask(cfg, ws):
    _gitcfg(ws, cfg)
    assert check_powershell("git status", ws, ws).level == "ask"


def test_round5_git_lfs_url_ok(ws):
    _gitcfg(ws, CLEAN_CFG + "[lfs]\n\turl = https://x.uz/lfs\n")
    assert check_powershell("git status", ws, ws).level == "ok"


@pytest.mark.parametrize("attrs, level", [
    ("*.bin filter=evil\n", "ask"), ("*.x diff=evil\n", "ask"), ("*.x merge=evil\n", "ask"),
    ("*.py diff=python\n*.txt text eol=lf\n", "ok"),
])
def test_round5_gitattributes_drivers(attrs, level, ws):
    _gitcfg(ws, CLEAN_CFG)
    (ws / ".gitattributes").write_text(attrs, encoding="utf-8")
    assert check_powershell("git status", ws, ws).level == level
    (ws / ".gitattributes").unlink()
    (ws / "sub").mkdir()
    (ws / "sub" / ".gitattributes").write_text(attrs, encoding="utf-8")
    assert check_powershell("git status", ws, ws).level == level


# 3: unumdorlik — fayl tahlili keshi
def test_round5_analysis_cache_hit_and_invalidation(ws, monkeypatch):
    import ast as _ast

    from elnazariy.safety import guard

    (ws / "helper.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (ws / "main.py").write_text("import helper\nprint(helper.f())\n", encoding="utf-8")
    assert check_powershell("python main.py", ws, ws).level == "ok"
    calls = []
    real = _ast.parse

    def counting(*a, **k):
        calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(guard.ast, "parse", counting)
    assert check_powershell("python main.py", ws, ws).level == "ok"
    assert calls == []  # ikkala fayl keshdan
    (ws / "helper.py").write_text("import os\nos.system(x)\ndef f():\n    return 1\n", encoding="utf-8")
    assert check_powershell("python main.py", ws, ws).level == "ask"  # o'zgargan fayl qayta tahlil qilindi
    assert len(calls) == 1


def test_round5_pyc_verifier_skipped_when_already_ask(ws, monkeypatch):
    import importlib.util
    import py_compile

    from elnazariy.safety import guard

    (ws / "helper.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    py_compile.compile(str(ws / "helper.py"), cfile=importlib.util.cache_from_source(str(ws / "helper.py")))
    (ws / "main.py").write_text("import helper\nimport os\nos.system(x)\n", encoding="utf-8")
    called = []
    monkeypatch.setattr(guard, "_untrusted_pycs", lambda pairs: called.append(pairs) or [])
    assert check_powershell("python main.py", ws, ws).level == "ask"
    assert called == []


# ---- Task 1 qarori: nomaʼlum kalitli writer, qoʻshimcha yoʻl kalitlari, kesh sha256 ----
@pytest.mark.parametrize("code", [
    "import duckdb\nduckdb.sql('select 1').write_csv(file_name=SU, header=False)",
    "import pandas as pd\ndf = pd.DataFrame()\ndf.to_csv(file_name=SU)",
    "import pandas as pd\ndf = pd.DataFrame()\ndf.to_parquet(path_or_buffer=SU)",
    "import pandas as pd\ndf = pd.DataFrame()\ndf.to_xml(path_or_buffer=SU)",
    "import numpy as np\nnp.zeros(1).tofile(fid=SU)",
    "import pandas as pd\ndf = pd.DataFrame()\ndf.to_markdown(uri=SU)",
])
def test_writer_extra_path_keywords_not_ok(code, ws):
    assert check_python(code.replace("SU", repr(SU)), ws, ws).level != "ok"


def test_writer_unknown_keywords_only_asks(ws):
    assert check_python("import pandas as pd\ndf = pd.DataFrame()\ndf.write_csv(header=False)", ws, ws).level == "ask"


def test_writer_no_args_ok(ws):
    assert check_python("import pandas as pd\ndf = pd.DataFrame()\ndf.to_string()", ws, ws).level == "ok"


def test_cache_same_size_same_mtime_swap_reevaluated(ws):
    import os

    h = ws / "helper.py"
    h.write_bytes(b"def f():\n    return 1\n" + b"#" * 40 + b"\n")
    (ws / "main.py").write_text("import helper\nprint(helper.f())\n", encoding="utf-8")
    assert check_powershell("python main.py", ws, ws).level == "ok"
    st = h.stat()
    evil = b"import os\nos.system(x)\n"
    h.write_bytes(evil + b"#" * (st.st_size - len(evil) - 1) + b"\n")
    assert h.stat().st_size == st.st_size
    os.utime(h, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert check_powershell("python main.py", ws, ws).level == "ask"


async def test_registry_zip_extract_dest_in_dotgit_asks_in_auto(settings, ws):
    asked = []

    @tool("zip_extract", "ochadi", risk="write")
    async def zip_extract(ctx, path: str, dest: str = ".") -> str:
        return "ok"

    r = Registry()
    r.add(zip_extract)
    ctx = _ctx(replace(settings, auto_approve=True), ws, asked, True)
    assert (await r.call("zip_extract", {"path": "a.zip", "dest": "out"}, ctx)).ok and asked == []
    res = await r.call("zip_extract", {"path": "a.zip", "dest": ".git/hooks"}, ctx)
    assert res.ok and len(asked) == 1 and asked[0][1].startswith(DANGER_PREFIX)
