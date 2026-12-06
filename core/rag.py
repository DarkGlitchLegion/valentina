"""Local, source-aware retrieval for CTF challenge reference material.

The index uses SQLite FTS5, so documents remain on the machine and no embedding
provider or additional API key is needed. Results are keyword ranked.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from core.artificial_intelligence import get_rag_config


SUPPORTED_SUFFIXES = {".md", ".txt", ".rst", ".py", ".json", ".yaml", ".yml"}


@dataclass(frozen=True)
class RetrievedChunk:
    source: str
    content: str
    score: float


class KnowledgeBase:
    """Index local challenge docs and retrieve relevant excerpts with FTS5."""

    def __init__(
        self,
        database_path: str | Path,
        knowledge_dir: str | Path,
        chunk_words: int = 220,
        overlap_words: int = 40,
        top_k: int = 4,
    ) -> None:
        self.database_path = Path(database_path).expanduser()
        self.knowledge_dir = Path(knowledge_dir).expanduser()
        if chunk_words <= 0:
            raise ValueError("chunk_words must be positive")
        if overlap_words < 0 or overlap_words >= chunk_words:
            raise ValueError("overlap_words must be non-negative and less than chunk_words")
        if top_k <= 0:
            raise ValueError("top_k must be positive")
        self.chunk_words = chunk_words
        self.overlap_words = overlap_words
        self.top_k = top_k
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @classmethod
    def from_environment(cls) -> "KnowledgeBase":
        config = get_rag_config()
        return cls(
            database_path=str(config["database_path"]),
            knowledge_dir=str(config["knowledge_dir"]),
            chunk_words=int(config["chunk_words"]),
            overlap_words=int(config["chunk_overlap_words"]),
            top_k=int(config["top_k"]),
        )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        try:
            with self._connect() as connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS documents (
                        source TEXT PRIMARY KEY,
                        digest TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS chunks (
                        id INTEGER PRIMARY KEY,
                        source TEXT NOT NULL,
                        content TEXT NOT NULL
                    );
                    CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                        source, content, tokenize='porter unicode61'
                    );
                    """
                )
        except sqlite3.OperationalError as exc:
            if "fts5" in str(exc).lower():
                raise RuntimeError("This Python SQLite build does not include FTS5") from exc
            raise

    def _split(self, text: str) -> list[str]:
        words = text.split()
        if not words:
            return []
        step = self.chunk_words - self.overlap_words
        chunks = []
        for start in range(0, len(words), step):
            chunk = " ".join(words[start : start + self.chunk_words]).strip()
            if chunk:
                chunks.append(chunk)
            if start + self.chunk_words >= len(words):
                break
        return chunks

    def sync_directory(self) -> int:
        """Index changed supported files and remove chunks for deleted files.

        Returns the number of files newly indexed or updated.
        """
        root = self.knowledge_dir.resolve()
        root.mkdir(parents=True, exist_ok=True)
        discovered: dict[str, tuple[str, list[str]]] = {}
        for path in root.rglob("*"):
            if path.is_symlink() or not path.is_file() or path.suffix.lower() not in SUPPORTED_SUFFIXES:
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            source = path.relative_to(root).as_posix()
            digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
            discovered[source] = (digest, self._split(content))

        updated = 0
        with self._connect() as connection:
            existing = {
                row["source"]: row["digest"]
                for row in connection.execute("SELECT source, digest FROM documents")
            }
            for source in existing.keys() - discovered.keys():
                self._delete_source(connection, source)
            for source, (digest, chunks) in discovered.items():
                if existing.get(source) == digest:
                    continue
                self._delete_source(connection, source)
                connection.execute(
                    "INSERT INTO documents(source, digest) VALUES (?, ?)", (source, digest)
                )
                for content in chunks:
                    cursor = connection.execute(
                        "INSERT INTO chunks(source, content) VALUES (?, ?)",
                        (source, content),
                    )
                    connection.execute(
                        "INSERT INTO chunks_fts(rowid, source, content) VALUES (?, ?, ?)",
                        (cursor.lastrowid, source, content),
                    )
                updated += 1
        return updated

    @staticmethod
    def _delete_source(connection: sqlite3.Connection, source: str) -> None:
        rows = connection.execute("SELECT id FROM chunks WHERE source = ?", (source,)).fetchall()
        for row in rows:
            connection.execute("DELETE FROM chunks_fts WHERE rowid = ?", (row["id"],))
        connection.execute("DELETE FROM chunks WHERE source = ?", (source,))
        connection.execute("DELETE FROM documents WHERE source = ?", (source,))

    def retrieve(self, query: str, limit: int | None = None) -> list[RetrievedChunk]:
        """Return ranked local excerpts relevant to a natural-language query."""
        self.sync_directory()
        terms = list(dict.fromkeys(re.findall(r"[\w.-]+", query.lower(), flags=re.UNICODE)))[:64]
        if not terms:
            return []
        # Quote terms and bind the whole expression so user text cannot become FTS syntax.
        fts_query = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
        result_limit = limit if limit is not None else self.top_k
        if result_limit <= 0:
            raise ValueError("limit must be positive")
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT chunks.source, chunks.content, bm25(chunks_fts) AS score
                FROM chunks_fts
                JOIN chunks ON chunks.id = chunks_fts.rowid
                WHERE chunks_fts MATCH ?
                ORDER BY score ASC
                LIMIT ?
                """,
                (fts_query, result_limit),
            ).fetchall()
        return [
            RetrievedChunk(source=row["source"], content=row["content"], score=row["score"])
            for row in rows
        ]
