from __future__ import annotations
import os
import logging
from dataclasses import dataclass
from pathlib import Path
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
    memory_enabled: bool = True
    memory_path: Path = Path.home() / ".valentina" / "memories"
    memory_index_path: Path = Path.home() / ".valentina" / "cache" / "memory.sqlite3"
    memory_approved_dirs: tuple[Path, ...] = (Path.home() / ".valentina" / "memories",)
    memory_top_k: int = 5
    memory_context_chars: int = 6000
    memory_allow_external_context: bool = False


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
    max_step = required("AGENT_MAX_STEPS")
    max_timeout = required("AGENT_TIMEOUT")

    memory_path = Path(os.getenv("MEMORY_PATH", "~/.valentina/memories")).expanduser()
    index_path = Path(os.getenv("MEMORY_INDEX_PATH", "~/.valentina/cache/memory.sqlite3")).expanduser()
    approved_value = os.getenv("MEMORY_APPROVED_DIRS", str(memory_path)).strip()
    approved_dirs = tuple(Path(value).expanduser() for value in approved_value.split(os.pathsep) if value.strip()) or (memory_path,)

    def bounded_int(name: str, default: int, minimum: int, maximum: int) -> int:
        try:
            return max(minimum, min(int(os.getenv(name, str(default))), maximum))
        except ValueError:
            return default

    return Settings(
        api_key=api_key,
        model=model,
        provider=provider,
        base_url=base_url,
        max_step=int(max_step),
        max_timeout=int(max_timeout),
        memory_enabled=os.getenv("MEMORY_ENABLED", "true").lower() in {"1", "true", "yes", "on"},
        memory_path=memory_path,
        memory_index_path=index_path,
        memory_approved_dirs=approved_dirs,
        memory_top_k=bounded_int("MEMORY_TOP_K", 5, 1, 20),
        memory_context_chars=bounded_int("MEMORY_CONTEXT_CHARS", 6000, 500, 20000),
        memory_allow_external_context=os.getenv("MEMORY_ALLOW_EXTERNAL_CONTEXT", "false").lower() in {"1", "true", "yes", "on"},
    )
