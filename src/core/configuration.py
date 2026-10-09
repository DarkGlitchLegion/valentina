from pathlib import Path


env_content = """#APPLICATION
VALENTINA_NAME=Valentina
VALENTINA_ENV=development
VALENTINA_LOG=info

#AI PROVIDER
AI_PROVIDER=ollama
AI_BASE_URL=https://ollama.com/v1
AI_API_KEY=api_key
AI_MODEL=gpt-oss:120b

#AGENT BEHAVIOR
AGENT_MAX_STEPS=10
AGENT_TIMEOUT=120
AGENT_ENABLE_TOOL_CALLING=true

#MEMORY
MEMORY_ENABLED=true
MEMORY_PATH=~/.valentina/memories/
MEMORY_APPROVED_DIRS=~/.valentina/memories/
MEMORY_INDEX_PATH=~/.valentina/cache/memory.sqlite3
MEMORY_TOP_K=5
MEMORY_CONTEXT_CHARS=6000
# Persistent context stays out of remote AI requests unless explicitly enabled.
MEMORY_ALLOW_EXTERNAL_CONTEXT=false

#SKILL
SKILL_ENABLED=true
SKILL_PATH=~/.valentina/skills/

#LOGS
LOG_DIR=~/.valentina/logs/

#SECURITY
AGENT_REQUIRE_APPROVAL=true
AGENT_ALLOW_SHELL=false
"""


def create_configuration():
    target_dir = Path.home() / ".valentina"
    subfolders = ["logs", "memories", "skills", "cache"]

    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        for folder in subfolders:
            target_path = target_dir / folder
            target_path.mkdir(parents=True, exist_ok=True)
            print("Created folder: ", target_path)

        env_file = target_dir / ".env"
        if not env_file.exists():
            env_file.write_text(env_content, encoding="utf-8")
            env_file.chmod(0o600)
            print(f"Created file: {env_file}")
        else:
            print(f".env already exists: {env_file}")

    except PermissionError as e:
        print("Error: You do not have permission to write a directory. ", e)
