"""Purpose-specific Groq configuration for the CTF challenge workflows."""

import os
from pathlib import Path

from dotenv import load_dotenv


# Load the project-level .env regardless of the process's working directory.
_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(dotenv_path=_ENV_FILE, override=False)

_API_KEY_ENV_BY_PURPOSE = {
    "recon": "GROQ_API_KEY_RECON",
    "scanning": "GROQ_API_KEY_SCANNING",
    "gaining_access": "GROQ_API_KEY_GAINING_ACCESS",
    "maintain_access": "GROQ_API_KEY_MAINTAIN_ACCESS",
    "report": "GROQ_API_KEY_REPORT",
}


def get_api_key(purpose: str) -> str:
    """Return the Groq API key assigned to a CTF workflow purpose."""
    normalized_purpose = purpose.strip().lower().replace("-", "_").replace(" ", "_")
    try:
        env_name = _API_KEY_ENV_BY_PURPOSE[normalized_purpose]
    except KeyError as exc:
        choices = ", ".join(_API_KEY_ENV_BY_PURPOSE)
        raise ValueError(f"Unknown API key purpose {purpose!r}. Choose one of: {choices}.") from exc

    api_key = os.getenv(env_name)
    if not api_key:
        raise RuntimeError(f"Missing {env_name}; set it in the project .env file.")
    return api_key


def get_groq_config(purpose: str) -> dict[str, str | int]:
    """Return the Groq settings for a workflow, including its dedicated key."""
    api_key = get_api_key(purpose)
    normalized_purpose = purpose.strip().lower().replace("-", "_").replace(" ", "_")
    key_env = _API_KEY_ENV_BY_PURPOSE[normalized_purpose]
    return {
        "api_key": api_key,
        "api_key_env": key_env,
        "base_url": os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
        "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
        "timeout": int(os.getenv("GROQ_TIMEOUT", "120")),
    }


def get_rag_config() -> dict[str, str | int]:
    """Return local retrieval settings. Knowledge retrieval requires no API key."""
    project_root = Path(__file__).resolve().parents[1]
    knowledge_dir = Path(os.getenv("RAG_KNOWLEDGE_DIR", "knowledge")).expanduser()
    if not knowledge_dir.is_absolute():
        knowledge_dir = project_root / knowledge_dir
    return {
        "knowledge_dir": str(knowledge_dir),
        "database_path": str(get_database_path()),
        "chunk_words": int(os.getenv("RAG_CHUNK_WORDS", "220")),
        "chunk_overlap_words": int(os.getenv("RAG_CHUNK_OVERLAP_WORDS", "40")),
        "top_k": int(os.getenv("RAG_TOP_K", "4")),
    }


def get_database_path() -> Path:
    """Resolve the shared application and RAG SQLite database path."""
    project_root = Path(__file__).resolve().parents[1]
    database_path = Path(
        os.getenv("DATABASE_PATH", os.getenv("RAG_DATABASE_PATH", ".data/valentina.sqlite3"))
    ).expanduser()
    return database_path if database_path.is_absolute() else project_root / database_path
