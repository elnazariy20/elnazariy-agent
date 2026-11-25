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
    "import shutil\nshutil.copy('a', 'b')\nprint(shutil.which('git'))", "import sys\nprint(sys.argv)\nsys.exit(0)",
    "with open('natija.txt', 'w') as f: f.write('1')", "open('a.txt').read()", "import pandas as pd\npd.DataFrame()",
    "import sys\nsys.stdout.reconfigure(encoding='utf-8')", "import subprocess\nsubprocess.run(['git', 'status'])",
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
    "from pathlib import Path\nPath.home().rename('x')", "import os\nos.makedirs('C:/Windows/yangi')",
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
    "import os\nos.makedirs('out', exist_ok=True)", "import os\nos.rename('a.txt', 'b.txt')",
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
