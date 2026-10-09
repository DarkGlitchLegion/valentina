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
    
    @property
    def get_api_key(self):
        return self.api_key

    @property
    def get_model(self):
        return self.model

    @property
    def get_provider(self):
        return self.provider

    @property
    def get_base_url(self):
        return self.base_url

    @property
    def get_max_step(self):
        return self.max_step

    @property
    def get_max_timeout(self):
        return self.max_timeout


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigurationError(f"{name} must be set.")
    return value


def get_settings() -> Settings:
    api_key = required("AI_API_KEY")
    model = required("AI_MODEL")
    provider: required("AI_PROVIDER")
    base_url: required("AI_BASE_URL")
    max_step = required("AGENT_MAX_STEP")
    max_timeout = required("AGENT_MAX_TIMEOUT")
