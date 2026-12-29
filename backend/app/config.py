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
        values[key.strip()] = clean(value)
    return values


def clean(value: str) -> str:
    """Drop the spaces, line breaks and quotes that come along when a value is pasted."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1].strip()
    return value


class Settings(BaseModel):
    sarvam_api_key: SecretStr = SecretStr("")
    tavily_api_key: SecretStr = SecretStr("")
    database_url: str = ""
    session_secret: SecretStr = SecretStr("")
    origin_secret: SecretStr = SecretStr("")  # also set on Vercel, which sends it; see app/web.py

    sarvam_base_url: str = "https://api.sarvam.ai"
    sarvam_model: str = "sarvam-105b"
    tavily_base_url: str = "https://api.tavily.com"

    http_timeout_s: float = Field(default=60.0, gt=0)

    # web app limits (each a daily count, India time); see app/limits.py
    visitor_daily_limit: int = Field(default=5, ge=0)
    network_daily_limit: int = Field(default=60, ge=0)  # judges may share one network
    app_daily_limit: int = Field(default=150, ge=0)
    max_parallel_runs: int = Field(default=3, ge=1)
    trust_proxy: bool = False  # True behind a host's proxy: see client_address in app/web.py

    # feature flags (see app/features.py); a feature that isn't built yet stays off
    feature_speak: bool = True
    feature_sort: bool = True
    feature_task_plan: bool = True
    feature_money: bool = True
    feature_check_in: bool = True
    feature_festival: bool = True
    feature_nudge: bool = True
    feature_task_sheet: bool = True
    feature_research: bool = True  # Managed Agents, with its own small daily limits
    feature_voice_agent: bool = False  # also needs the three voice ids below

    # sort (Prism): an item is sorted only when its chosen option has this probability or more
    prism_threshold: float = Field(default=0.80, gt=0, le=1)

    # task plan: Token Factory rescue after two rejected plans; FORCE_RESCUE is local only
    rescue_model: str = "deepseekv4.1-flash-1214"
    force_rescue: bool = False  # read from the environment only; no request can turn it on
    plan_minutes_per_day: int = Field(default=120, ge=60)  # a step can be 60 minutes

    # look it up (Managed Agents): its own daily limits, because one look-up uses many tokens
    research_visitor_daily_limit: int = Field(default=1, ge=0)
    research_network_daily_limit: int = Field(default=3, ge=0)
    research_app_daily_limit: int = Field(default=10, ge=0)

    # talk to your buddy (Voice Agents): ids from server config, never from the browser
    voice_org_id: str = ""
    voice_workspace_id: str = ""
    voice_app_id: str = ""
    voice_max_seconds: int = Field(default=120, ge=10, le=600)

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
            # A host's form keeps whatever was pasted, and a key ending in a line break
            # can't be sent as a header.
            value = clean(os.environ[key].rpartition(f"{key}=")[2])
            if field.endswith("_api_key"):  # keys have no spaces: ignore a second pasted line
                value = clean((value.split() or [""])[0])
            data[field] = value
        elif key in file_values:
            data[field] = file_values[key]
    return Settings(**data)


@lru_cache
def get_settings() -> Settings:
    return load_settings()
