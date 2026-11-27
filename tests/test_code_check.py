import shutil
from pathlib import Path

import pytest

from elnazariy.tools import code_check
from elnazariy.tools.registry import Registry, ToolContext, collect_tools

FIXTURE = Path(__file__).parent / "fixtures" / "zaif_loyiha"


@pytest.fixture
def ws(tmp_path):
    w = tmp_path / "loyiha"
    shutil.copytree(FIXTURE, w)
    return w


@pytest.fixture
def call(settings, ws):
    reg = Registry()
    for fn in collect_tools(code_check):
        reg.add(fn)
    settings.auto_approve = True

    async def approve(n, s):
        return True

    async def emit(e):
        pass

    ctx = ToolContext(settings=settings, workspace=ws, session_id="s", approve=approve, emit=emit)

    async def _call(name, **args):
        return await reg.call(name, args, ctx)

    return _call


async def test_security_scan_finds_bandit_issues(call):
    r = await call("security_scan")
    assert r.ok, r.output
    for code in ("B307", "B602", "B105"):
        assert code in r.output
    assert "app.py:" in r.output


async def test_security_scan_finds_secret_and_masks_it(call):
    r = await call("security_scan")
    assert "Telegram" in r.output
    assert "AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsawZ" not in r.output  # qiymat yashirilgan


async def test_security_scan_high_first(call):
    r = await call("security_scan")
    lines = [l for l in r.output.splitlines() if l.startswith("[")]
    order = {"[HIGH]": 0, "[MEDIUM]": 1, "[LOW]": 2}
    ranks = [order[l.split()[0]] for l in lines]
    assert ranks == sorted(ranks)


async def test_secret_in_env_file(call, ws):
    (ws / ".env").write_text("GROQ_API_KEY=gsk_abcdefghijklmnopqrstuvwxyz0123456789ABCD\n", encoding="utf-8")
    r = await call("security_scan")
    assert ".env:1" in r.output and "gsk_abcdefghijklmnop" not in r.output


async def test_lint_finds_bugs(call):
    r = await call("lint")
    assert r.ok, r.output
    for code in ("F401", "E711", "B006"):
        assert code in r.output


async def test_lint_clean_project(call, ws):
    for f in ws.iterdir():
        f.unlink()
    (ws / "toza.py").write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
    r = await call("lint")
    assert r.ok and "muammo topilmadi" in r.output.lower()


async def test_tool_not_installed(call, monkeypatch):
    monkeypatch.setattr(code_check, "_module_available", lambda name: False)
    r = await call("lint")
    assert not r.ok and "oʻrnatilmagan" in r.output and "pip install ruff" in r.output


async def test_deps_audit_without_manifest(call, ws):
    r = await call("deps_audit")
    assert not r.ok and "requirements.txt" in r.output


async def test_deps_audit_offline_message(call, ws, monkeypatch):
    (ws / "requirements.txt").write_text("requests==2.0.0\n", encoding="utf-8")

    async def fake_run(args, cwd, timeout):
        return 1, "", "ConnectionError: Max retries exceeded with url: /pypi/requests/json"

    monkeypatch.setattr(code_check, "run_process", fake_run)
    r = await call("deps_audit")
    assert not r.ok and "Internet" in r.output


async def test_run_tests_pass_and_fail(call, ws):
    (ws / "test_ok.py").write_text("def test_a():\n    assert 1 + 1 == 2\n", encoding="utf-8")
    r = await call("run_tests", args="test_ok.py")
    assert r.ok and "1 passed" in r.output
    (ws / "test_bad.py").write_text("def test_b():\n    assert 1 == 2\n", encoding="utf-8")
    r = await call("run_tests", args="test_bad.py")
    assert not r.ok and "1 failed" in r.output


async def test_path_outside_workspace_refused(call, tmp_path):
    r = await call("lint", path=str(tmp_path.parent))
    assert not r.ok and "Ruxsat" in r.output
