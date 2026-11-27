import pytest

from elnazariy.config import load_settings


@pytest.fixture
def settings(tmp_path):
    return load_settings(env={}, home=tmp_path / "home")
