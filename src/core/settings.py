from __future__ import annotations
import os
import logging
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv(os.path.expanduser("~/.valentina/.env"))


class ConfigurationError(ValueError):
    """Raise an Error"""

@dataclass(frozen=True)
class Settings():
    api_key: str
    model: str
    provider: str
    base_url: str
    max_step: int
    max_timeout: int


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigurationError(f"{name} must be set.")
    return value


def get_settings() -> Settings:
    api_key = required("AI_API_KEY")
    model = required("AI_MODEL")
    provider = required("AI_PROVIDER")
    base_url = required("AI_BASE_URL")
    max_step = required("AGENT_MAX_STEP")
    max_timeout = required("AGENT_MAX_TIMEOUT")

    return Settings(
        api_key=api_key,
        model=model,
        provider=provider,
        base_url=base_url,
        max_step=int(max_step),
        max_timeout=int(max_timeout)
    )
