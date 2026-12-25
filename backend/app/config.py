"""Settings loaded from the environment, with `.env` as a fallback.

Secrets live only here and in `.env`. Never log a Settings object.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field, SecretStr

# resolute/backend/app/config.py -> resolute/.env
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def read_env_file(path: Path) -> dict[str, str]:
    """Parse simple KEY=VALUE lines. Ignores blanks, comments and malformed lines."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


class Settings(BaseModel):
    sarvam_api_key: SecretStr = SecretStr("")
    tavily_api_key: SecretStr = SecretStr("")
    database_url: str = ""
    session_secret: SecretStr = SecretStr("")

    sarvam_base_url: str = "https://api.sarvam.ai"
    sarvam_model: str = "sarvam-105b"
    tavily_base_url: str = "https://api.tavily.com"

    http_timeout_s: float = Field(default=60.0, gt=0)

    # web app limits (each a daily count, India time); see app/limits.py
    visitor_daily_limit: int = Field(default=5, ge=0)
    network_daily_limit: int = Field(default=15, ge=0)
    app_daily_limit: int = Field(default=150, ge=0)
    max_parallel_runs: int = Field(default=3, ge=1)
    trust_proxy: bool = False  # True behind a host's proxy: read the visitor's address from X-Forwarded-For

    def require(self, *names: str) -> None:
        """Fail early, by name, when a needed key is empty. Never prints values."""
        missing = []
        for name in names:
            value = getattr(self, name)
            raw = value.get_secret_value() if isinstance(value, SecretStr) else value
            if not raw:
                missing.append(name.upper())
        if missing:
            raise RuntimeError(f"Missing in .env: {', '.join(missing)}")


def load_settings(env_file: Path = ENV_FILE) -> Settings:
    """Real environment variables win over `.env`."""
    file_values = read_env_file(env_file)
    data = {}
    for field in Settings.model_fields:
        key = field.upper()
        if key in os.environ:
            data[field] = os.environ[key]
        elif key in file_values:
            data[field] = file_values[key]
    return Settings(**data)


@lru_cache
def get_settings() -> Settings:
    return load_settings()
