from pathlib import Path

from elnazariy.config import Settings, load_settings


def test_defaults(tmp_path):
    s = load_settings(env={}, home=tmp_path / "h")
    assert isinstance(s, Settings)
    assert s.model == "qwen3.5:4b"
    assert s.embed_model == "nomic-embed-text"
    assert s.ollama_url == "http://127.0.0.1:11434"
    assert s.port == 8765
    assert s.num_ctx == 16384  # o'lchangan: 16k ham 100% GPU, 31.5 tok/s (asboblar ~6300 token oladi)
    assert s.max_steps == 40
    assert s.shell_timeout == 120 and s.python_timeout == 300
    assert s.home == tmp_path / "h"
    assert s.auto_approve is False


def test_env_overrides_toml(tmp_path):
    h = tmp_path / "h"
    h.mkdir()
    (h / "config.toml").write_text('model = "llama3.2"\nport = 9000\n', encoding="utf-8")
    s = load_settings(env={"ELNAZARIY_MODEL": "qwen3:8b"}, home=h)
    assert s.model == "qwen3:8b"
    assert s.port == 9000


def test_toml_with_uzbek_comment_and_unknown_key(tmp_path):
    h = tmp_path / "h"
    h.mkdir()
    (h / "config.toml").write_text(
        '# oʻzbekcha izoh\nnum_ctx = 4096\nnomalum = 1\n', encoding="utf-8"
    )
    s = load_settings(env={}, home=h)
    assert s.num_ctx == 4096


def test_bad_value_gives_uzbek_error(tmp_path):
    import pytest

    with pytest.raises(ValueError, match="Notoʻgʻri sozlama: port"):
        load_settings(env={"ELNAZARIY_PORT": "abc"}, home=tmp_path)


def test_broken_toml_gives_uzbek_error(tmp_path):
    import pytest

    (tmp_path / "config.toml").write_text("model = ", encoding="utf-8")
    with pytest.raises(ValueError, match="config.toml"):
        load_settings(env={}, home=tmp_path)


def test_home_from_env(tmp_path):
    s = load_settings(env={"ELNAZARIY_HOME": str(tmp_path / "boshqa")})
    assert s.home == tmp_path / "boshqa"


def test_default_home_is_user_dir():
    s = load_settings(env={})
    assert s.home == Path.home() / ".elnazariy"
