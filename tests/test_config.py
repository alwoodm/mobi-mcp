import pytest

from mobidziennik.config import Settings
from mobidziennik.errors import MobiError

ENV = {
    "MOBI_BASE_URL": "https://szkola.example/",
    "MOBI_LOGIN": "fake-login",
    "MOBI_PASSWORD": "fake-password",
}


def test_config_reads_environment() -> None:
    settings = Settings.from_env(ENV)
    assert settings.base_url == "https://szkola.example"
    assert settings.data_dir.name == "data"
    assert settings.api_key is None


def test_config_rejects_non_https_base_url() -> None:
    with pytest.raises(MobiError, match="MOBI_BASE_URL must be an HTTPS address"):
        Settings.from_env(ENV | {"MOBI_BASE_URL": "http://szkola.example"})


def test_config_rejects_base_url_with_path() -> None:
    with pytest.raises(MobiError):
        Settings.from_env(ENV | {"MOBI_BASE_URL": "https://szkola.example/dziennik"})


def test_config_requires_credentials() -> None:
    with pytest.raises(MobiError, match="Set MOBI_BASE_URL, MOBI_LOGIN and MOBI_PASSWORD"):
        Settings.from_env({"MOBI_BASE_URL": "https://szkola.example"})


def test_password_is_not_in_repr() -> None:
    assert "fake-password" not in repr(Settings.from_env(ENV))
