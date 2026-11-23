"""Settings read from environment variables."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from .errors import MobiError


def validate_base_url(origin: str) -> None:
    parts = urlsplit(origin)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.path
        or parts.query
        or parts.fragment
    ):
        raise MobiError(
            "MOBI_BASE_URL must be an HTTPS address with no path, e.g. https://school.example."
        )


@dataclass(frozen=True)
class Settings:
    base_url: str
    login: str
    password: str = field(repr=False)
    data_dir: Path = Path("data")
    api_key: str | None = field(default=None, repr=False)
    public_url: str | None = None
    request_delay: float = 0.5  # seconds between requests to the school; tests set 0

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Settings:
        base_url = env.get("MOBI_BASE_URL", "").rstrip("/")
        login = env.get("MOBI_LOGIN")
        password = env.get("MOBI_PASSWORD")
        if not base_url or not login or not password:
            raise MobiError("Set MOBI_BASE_URL, MOBI_LOGIN and MOBI_PASSWORD.")
        validate_base_url(base_url)
        return cls(
            base_url=base_url,
            login=login,
            password=password,
            data_dir=Path(env.get("MOBI_DATA_DIR", "data")),
            api_key=env.get("MOBI_API_KEY") or None,
            public_url=env.get("MOBI_PUBLIC_URL") or None,
        )
