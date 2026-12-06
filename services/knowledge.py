from core.rag import KnowledgeBase, RetrievedChunk


class KnowledgeService:
    """Application-facing operations for the local RAG knowledge base."""

    def __init__(self, knowledge_base: KnowledgeBase | None = None) -> None:
        self.knowledge_base = knowledge_base or KnowledgeBase.from_environment()

    def index(self) -> int:
        """Index or update files under the configured knowledge directory."""
        return self.knowledge_base.sync_directory()

    def search(self, query: str, limit: int | None = None) -> list[RetrievedChunk]:
        return self.knowledge_base.retrieve(query, limit=limit)
