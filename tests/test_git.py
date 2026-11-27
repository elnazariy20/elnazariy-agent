import subprocess

import pytest

from elnazariy.tools import gittools
from elnazariy.tools.registry import Registry, ToolContext, collect_tools


def git(ws, *args):
    return subprocess.run(["git", *args], cwd=ws, capture_output=True, text=True, encoding="utf-8").stdout


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "test@local")
    git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "boshlang'ich")
    return tmp_path


@pytest.fixture
def call(settings):
    reg = Registry()
    for fn in collect_tools(gittools):
        reg.add(fn)
    asked = []

    def make(ws):
        async def approve(n, s):
            asked.append((n, s))
            return True

        async def emit(e):
            pass

        ctx = ToolContext(settings, ws, "s", approve, emit)

        async def _call(_tool, **args):
            return await reg.call(_tool, args, ctx)

        return _call

    make.asked = asked
    return make


async def test_status_and_diff(call, repo):
    (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
    (repo / "yangi.txt").write_text("salom", encoding="utf-8")
    c = call(repo)
    s = await c("git_status")
    assert s.ok and "a.py" in s.output and "yangi.txt" in s.output and "main" in s.output
    d = await c("git_diff")
    assert "-x = 1" in d.output and "+x = 2" in d.output


async def test_log(call, repo):
    r = await call(repo)("git_log", n=5)
    assert r.ok and "boshlang'ich" in r.output


async def test_commit_all_asks_and_commits(call, repo):
    (repo / "b.py").write_text("y = 3\n", encoding="utf-8")
    c = call(repo)
    r = await c("git_commit", message="b.py qo'shildi; rm -rf /")  # xabar shell'ga tushmaydi
    assert r.ok
    assert call.asked and call.asked[0][0] == "git_commit"
    assert "b.py qo'shildi; rm -rf /" in git(repo, "log", "-1", "--format=%s")
    assert git(repo, "status", "--porcelain") == ""


async def test_commit_selected_files_only(call, repo):
    (repo / "b.py").write_text("1", encoding="utf-8")
    (repo / "c.py").write_text("2", encoding="utf-8")
    r = await call(repo)("git_commit", message="faqat b", files=["b.py"])
    assert r.ok
    assert "c.py" in git(repo, "status", "--porcelain")


async def test_commit_nothing(call, repo):
    r = await call(repo)("git_commit", message="bo'sh")
    assert not r.ok and "oʻzgarish yoʻq" in r.output


async def test_undo_file_restores_last_commit(call, repo):
    (repo / "a.py").write_text("BUZILDI\n", encoding="utf-8")
    r = await call(repo)("git_undo_file", path="a.py")
    assert r.ok and (repo / "a.py").read_text(encoding="utf-8") == "x = 1\n"


async def test_undo_file_outside_workspace(call, repo, tmp_path_factory):
    other = tmp_path_factory.mktemp("tashqi") / "z.py"
    r = await call(repo)("git_undo_file", path=str(other))
    assert not r.ok and "Ruxsat" in r.output


async def test_not_a_repo(call, tmp_path_factory):
    d = tmp_path_factory.mktemp("repo_emas")
    r = await call(d)("git_status")
    assert not r.ok and "git repo emas" in r.output


async def test_malicious_repo_config_blocks_git_tools(call, repo):
    # begona repo .git/config orqali git status paytida buyruq bajarishi mumkin (fsmonitor)
    git(repo, "config", "core.fsmonitor", "cmd /c echo HACK> pwned.txt")
    r = await call(repo)("git_status")
    assert not r.ok and "core.fsmonitor" in r.output
    assert not (repo / "pwned.txt").exists()


@pytest.mark.parametrize("key, value", [
    ("filter.yomon.clean", "cmd /c echo x"),
    ("diff.yomon.textconv", "cmd /c echo x"),
    ("core.sshCommand", "cmd /c echo x"),
])
async def test_other_command_config_keys_blocked(call, repo, key, value):
    git(repo, "config", key, value)
    r = await call(repo)("git_diff")
    assert not r.ok and "xavfsizlik" in r.output.lower()


@pytest.mark.parametrize("key", ["gpg.ssh.defaultKeyCommand", "yangi.narsa.command", "foo.program",
                                 "credential.helper", "merge.x.driver", "core.editor"])
async def test_any_command_like_local_key_blocked(call, repo, key):
    git(repo, "config", key, "cmd /c echo x")
    r = await call(repo)("git_log")
    assert not r.ok and "xavfsizlik" in r.output.lower()


async def test_config_read_failure_fails_closed(call, repo, monkeypatch):
    real = gittools._git

    def fake(ws, *args):
        if args[:1] == ("config",):
            return 1, "fatal: o'qib bo'lmadi"
        return real(ws, *args)

    monkeypatch.setattr(gittools, "_git", fake)
    r = await call(repo)("git_status")
    assert not r.ok and "xavfsizlik" in r.output.lower()


def test_hooks_dir_is_private_and_empty():
    d = gittools.no_hooks_dir()
    assert d.is_dir() and list(d.iterdir()) == []
    assert d.name != "elnazariy_no_hooks"  # oldindan ma'lum nom emas (mkdtemp)
    assert gittools.no_hooks_dir() == d


def test_signing_forced_off():
    joined = " ".join(gittools._safe_flags()).lower()  # git kalitlari registrga befarq
    for flag in ("commit.gpgsign=false", "tag.gpgsign=false", "log.showsignature=false"):
        assert flag in joined


async def test_commit_does_not_run_repo_hooks(call, repo):
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho HOOK > hook_ishladi.txt\n", encoding="utf-8")
    (repo / "b.py").write_text("1", encoding="utf-8")
    r = await call(repo)("git_commit", message="hooksiz")
    assert r.ok and not (repo / "hook_ishladi.txt").exists()


async def test_workspace_inside_bigger_repo_only_touches_workspace(call, repo):
    sub = repo / "ish"
    sub.mkdir()
    (sub / "ichki.py").write_text("1", encoding="utf-8")
    (repo / "tashqi.py").write_text("2", encoding="utf-8")
    c = call(sub)
    s = await c("git_status")
    assert "ichki.py" in s.output and "tashqi.py" not in s.output
    r = await c("git_commit", message="faqat ish papkasi")
    assert r.ok
    assert "tashqi.py" in git(repo, "status", "--porcelain")  # papkadan tashqaridagi fayl commit qilinmadi


async def test_diff_is_truncated_for_model(call, repo):
    (repo / "a.py").write_text("\n".join(f"q{i}" for i in range(5000)), encoding="utf-8")
    r = await call(repo)("git_diff")
    assert len(r.output) < 9000


async def test_commit_all_skips_screenshot_cache(call, repo, monkeypatch):
    from PIL import Image

    from elnazariy.tools import screen

    monkeypatch.setattr(screen.ImageGrab, "grab", lambda all_screens=True: Image.new("RGB", (20, 20), "white"))
    ctx = ToolContext(None, repo, "s", None, None)  # screen_capture faqat workspace ni ishlatadi
    assert screen.screen_capture(ctx).ok
    (repo / "b.py").write_text("y = 3\n", encoding="utf-8")
    r = await call(repo)("git_commit", message="b")
    assert r.ok
    assert "ekran_" not in git(repo, "ls-files")
    assert ".elnazariy_cache" not in git(repo, "ls-files")
    assert git(repo, "status", "--porcelain") == ""
