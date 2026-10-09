"""Local persistent memory, FTS retrieval, and pentest history storage."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import secrets
import sqlite3
import stat
import tempfile
import uuid
try:
    import fcntl
except ImportError:  # pragma: no cover - Windows has no fcntl
    fcntl = None
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


HOME = Path.home() / ".valentina"
MEMORY_ROOT = HOME / "memories"
INDEX_PATH = HOME / "cache" / "memory.sqlite3"
MAX_SOURCE_BYTES = 1_000_000
MAX_CHUNK_CHARS = 2400
MAX_CONVERSATION_MESSAGES = 1000
SUPPORTED_SUFFIXES = {".md", ".txt", ".json"}

_SECRET_RE = re.compile(
    r"(?i)([\"']?(?:authorization|cookie|set-cookie|password|passwd|secret|api[_-]?key|access[_-]?token|token)"
    r"[\"']?\s*[:=]\s*[\"']?)(?:bearer\s+)?[^\"'\s,;}]+"
)
_TOKEN_RE = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{20,})\b")
_HEADING_RE = re.compile(r"(?m)^#{1,6}\s+(.+?)\s*$")


def redact_text(value: str) -> str:
    value = _SECRET_RE.sub(r"\1[REDACTED]", value)
    value = _TOKEN_RE.sub("[REDACTED_TOKEN]", value)
    value = re.sub(r"(?i)(https?://[^\s?]+)\?[^\s]+", r"\1?[REDACTED]", value)
    return value


def _safe_private_dir(path: Path) -> Path:
    if _path_has_symlink(path.expanduser().absolute()):
        raise OSError("Memory storage paths cannot traverse symlinks.")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    resolved = path.resolve(strict=True)
    if not resolved.is_dir() or path.is_symlink():
        raise OSError("Memory directory must be a real directory, not a symlink.")
    if os.name == "posix":
        os.chmod(resolved, 0o700)
    return resolved


def _path_has_symlink(path: Path) -> bool:
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _atomic_private_create(path: Path, content: str) -> None:
    parent = _safe_private_dir(path.parent)
    if path.parent.resolve() != parent or path.exists() or path.is_symlink():
        raise FileExistsError(f"Refusing to overwrite memory file: {path.name}")
    descriptor, temp_name = tempfile.mkstemp(prefix=".valentina-tmp-", dir=parent)
    temp_path = Path(temp_name)
    try:
        if os.name == "posix":
            os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        # A hard link is atomic and fails if another assessment claimed the name.
        os.link(temp_path, path, follow_symlinks=False)
        if os.name == "posix":
            directory_fd = os.open(parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass


def _atomic_private_replace(path: Path, content: str) -> None:
    parent = _safe_private_dir(path.parent)
    if path.parent.resolve() != parent or path.is_symlink() or not path.is_file():
        raise FileNotFoundError(path)
    descriptor, temp_name = tempfile.mkstemp(prefix=".valentina-tmp-", dir=parent)
    temp_path = Path(temp_name)
    try:
        if os.name == "posix":
            os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
        if os.name == "posix":
            os.chmod(path, 0o600)
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass


def _slug(value: str, limit: int = 48) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:limit].strip("-")
    return slug or "memory"


def _split_sections(text: str) -> list[tuple[str, str]]:
    headings = list(_HEADING_RE.finditer(text))
    if not headings:
        return [("Document", text)]
    sections = []
    if text[:headings[0].start()].strip():
        sections.append(("Introduction", text[:headings[0].start()].strip()))
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        body = text[heading.end():end].strip()
        if body:
            sections.append((heading.group(1), body))
    return sections


def _make_chunks(text: str) -> list[tuple[str, str]]:
    chunks = []
    for section, body in _split_sections(text):
        paragraphs = re.split(r"\n\s*\n", body)
        current = []
        size = 0
        for paragraph in paragraphs:
            paragraph = paragraph.strip()
            if not paragraph:
                continue
            if current and size + len(paragraph) + 2 > MAX_CHUNK_CHARS:
                chunks.append((section, "\n\n".join(current)))
                current, size = [], 0
            while len(paragraph) > MAX_CHUNK_CHARS:
                if current:
                    chunks.append((section, "\n\n".join(current)))
                    current, size = [], 0
                chunks.append((section, paragraph[:MAX_CHUNK_CHARS]))
                paragraph = paragraph[MAX_CHUNK_CHARS:]
            if paragraph:
                current.append(paragraph)
                size += len(paragraph) + 2
        if current:
            chunks.append((section, "\n\n".join(current)))
    return chunks


@dataclass(frozen=True)
class MemoryHit:
    source: str
    section: str
    content: str
    modified_at: str
    kind: str


class MemoryStore:
    """Private local memory store with a rebuildable SQLite FTS5 index."""

    def __init__(
        self,
        memory_root: Path = MEMORY_ROOT,
        index_path: Path = INDEX_PATH,
        approved_dirs: Iterable[Path] | None = None,
    ):
        self.memory_root = Path(memory_root).expanduser()
        self.index_path = Path(index_path).expanduser()
        self.approved_dirs = tuple(Path(item).expanduser() for item in (approved_dirs or (self.memory_root,)))
        self._ensure_root()

    def _ensure_root(self) -> Path:
        if _path_has_symlink(self.memory_root.absolute()):
            raise ValueError("Memory root cannot traverse symlinks.")
        root = _safe_private_dir(self.memory_root)
        for directory in self.approved_dirs:
            candidate = directory.expanduser()
            if _path_has_symlink(candidate.absolute()):
                raise ValueError("Approved memory directories cannot be symlinks.")
        return root

    def _connection(self) -> sqlite3.Connection:
        self._ensure_root()
        _safe_private_dir(self.index_path.parent)
        if self.index_path.is_symlink():
            raise OSError("Memory index cannot be a symlink.")
        connection = sqlite3.connect(self.index_path, timeout=10)
        if os.name == "posix":
            os.chmod(self.index_path, 0o600)
        try:
            connection.execute("PRAGMA journal_mode=DELETE")
            connection.execute("PRAGMA foreign_keys=ON")
            connection.executescript(
                """
            CREATE TABLE IF NOT EXISTS sources (
                path TEXT PRIMARY KEY,
                sha256 TEXT NOT NULL,
                modified_at TEXT NOT NULL,
                kind TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY,
                source TEXT NOT NULL,
                section TEXT NOT NULL,
                content TEXT NOT NULL,
                modified_at TEXT NOT NULL,
                kind TEXT NOT NULL,
                FOREIGN KEY(source) REFERENCES sources(path) ON DELETE CASCADE
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                content, section, source UNINDEXED, content='chunks', content_rowid='id'
            );
            CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
                INSERT INTO chunks_fts(rowid, content, section, source)
                VALUES (new.id, new.content, new.section, new.source);
            END;
            CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
                INSERT INTO chunks_fts(chunks_fts, rowid, content, section, source)
                VALUES ('delete', old.id, old.content, old.section, old.source);
            END;
                """
            )
        except sqlite3.DatabaseError:
            connection.close()
            for suffix in ("", "-journal", "-wal", "-shm"):
                candidate = Path(str(self.index_path) + suffix)
                if candidate.exists() and not candidate.is_symlink():
                    candidate.unlink()
            connection = sqlite3.connect(self.index_path, timeout=10)
            if os.name == "posix":
                os.chmod(self.index_path, 0o600)
            connection.execute("PRAGMA journal_mode=DELETE")
            connection.execute("PRAGMA foreign_keys=ON")
            connection.executescript(
                """
                CREATE TABLE sources (path TEXT PRIMARY KEY, sha256 TEXT NOT NULL, modified_at TEXT NOT NULL, kind TEXT NOT NULL);
                CREATE TABLE chunks (id INTEGER PRIMARY KEY, source TEXT NOT NULL, section TEXT NOT NULL, content TEXT NOT NULL,
                    modified_at TEXT NOT NULL, kind TEXT NOT NULL, FOREIGN KEY(source) REFERENCES sources(path) ON DELETE CASCADE);
                CREATE VIRTUAL TABLE chunks_fts USING fts5(content, section, source UNINDEXED, content='chunks', content_rowid='id');
                CREATE TRIGGER chunks_ai AFTER INSERT ON chunks BEGIN
                    INSERT INTO chunks_fts(rowid, content, section, source) VALUES (new.id, new.content, new.section, new.source);
                END;
                CREATE TRIGGER chunks_ad AFTER DELETE ON chunks BEGIN
                    INSERT INTO chunks_fts(chunks_fts, rowid, content, section, source)
                    VALUES ('delete', old.id, old.content, old.section, old.source);
                END;
                """
            )
        return connection

    def _walk_sources(self) -> dict[str, tuple[Path, str, str, list[tuple[str, str]], str]]:
        sources = {}
        root = self._ensure_root()
        for approved in self.approved_dirs:
            approved = approved.resolve(strict=False)
            if not approved.is_dir() or approved.is_symlink():
                continue
            for current, directories, filenames in os.walk(approved, followlinks=False):
                current_path = Path(current)
                directories[:] = [name for name in directories if not (current_path / name).is_symlink()]
                for name in filenames:
                    path = current_path / name
                    if path.suffix.lower() not in SUPPORTED_SUFFIXES or path.is_symlink():
                        continue
                    try:
                        resolved = path.resolve(strict=True)
                        if approved not in resolved.parents or resolved == approved or resolved.stat().st_size > MAX_SOURCE_BYTES:
                            continue
                        raw = resolved.read_bytes()
                        text = raw.decode("utf-8")
                    except (OSError, UnicodeDecodeError):
                        continue
                    relative = resolved.relative_to(approved).as_posix()
                    if approved == root:
                        source_name = relative
                    else:
                        source_name = f"{approved.as_posix()}/{relative}"
                    digest = hashlib.sha256(raw).hexdigest()
                    modified_at = datetime.fromtimestamp(resolved.stat().st_mtime, timezone.utc).isoformat()
                    kind = "pentest" if relative.startswith("pentest_") else "memory"
                    sources[source_name] = (resolved, digest, modified_at, _make_chunks(text), kind)
        return sources

    def reindex(self) -> int:
        """Index approved local sources, updating changed and removing deleted entries."""
        sources = self._walk_sources()
        connection = self._connection()
        try:
            with connection:
                existing = {row[0]: row[1] for row in connection.execute("SELECT path, sha256 FROM sources")}
                for path in set(existing) - set(sources):
                    connection.execute("DELETE FROM sources WHERE path=?", (path,))
                indexed = 0
                for relative, (_, digest, modified_at, chunks, kind) in sources.items():
                    if existing.get(relative) == digest:
                        continue
                    connection.execute("DELETE FROM sources WHERE path=?", (relative,))
                    connection.execute(
                        "INSERT INTO sources(path, sha256, modified_at, kind) VALUES (?, ?, ?, ?)",
                        (relative, digest, modified_at, kind),
                    )
                    connection.executemany(
                        "INSERT INTO chunks(source, section, content, modified_at, kind) VALUES (?, ?, ?, ?, ?)",
                        ((relative, section, redact_text(content), modified_at, kind) for section, content in chunks),
                    )
                    indexed += 1
            return indexed
        finally:
            connection.close()

    def search(self, query: str, limit: int = 5, kind: str | None = None) -> list[MemoryHit]:
        terms = re.findall(r"[\w.-]+", query, flags=re.UNICODE)[:16]
        if not terms:
            return []
        self.reindex()
        fts_query = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
        connection = self._connection()
        try:
            sql = (
                "SELECT c.source, c.section, c.content, c.modified_at, c.kind "
                "FROM chunks_fts JOIN chunks c ON chunks_fts.rowid=c.id "
                "WHERE chunks_fts MATCH ?"
            )
            params: list[object] = [fts_query]
            if kind:
                sql += " AND c.kind=?"
                params.append(kind)
            sql += " ORDER BY bm25(chunks_fts), c.source LIMIT ?"
            params.append(max(1, min(int(limit), 20)))
            rows = connection.execute(sql, params).fetchall()
            return [MemoryHit(*row) for row in rows]
        except sqlite3.DatabaseError:
            connection.close()
            self.rebuild_index()
            return []
        finally:
            try:
                connection.close()
            except sqlite3.Error:
                pass

    def rebuild_index(self) -> None:
        if self.index_path.exists() and not self.index_path.is_symlink():
            self.index_path.unlink()
        for suffix in ("-journal", "-wal", "-shm"):
            Path(str(self.index_path) + suffix).unlink(missing_ok=True)
        self.reindex()

    def remember(self, text: str, memory_id: str | None = None) -> str:
        content = redact_text(text.strip())
        if not content:
            raise ValueError("Memory text cannot be empty.")
        normalized = " ".join(content.split()).casefold()
        for _, filename, _ in self.list_memories():
            try:
                existing = (self.memory_root / filename).read_text(encoding="utf-8").split("# Memory", 1)[-1]
            except OSError:
                continue
            if " ".join(existing.split()).casefold() == normalized:
                raise ValueError("An identical memory already exists; use /memory edit to change it.")
        memory_id = memory_id or uuid.uuid4().hex[:12]
        if not re.fullmatch(r"[a-f0-9]{12}", memory_id):
            raise ValueError("Invalid memory ID.")
        path = self.memory_root / f"memory_{memory_id}_{_slug(content)}.md"
        created_at = datetime.now(timezone.utc).isoformat()
        body = f"<!-- valentina-memory id={memory_id} created_at={created_at} -->\n# Memory\n\n{content}\n"
        _atomic_private_create(path, body)
        return memory_id

    def _memory_path(self, memory_id: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{12}", memory_id):
            raise ValueError("Invalid memory ID.")
        matches = list(self.memory_root.glob(f"memory_{memory_id}_*.md"))
        if len(matches) != 1 or matches[0].is_symlink():
            raise FileNotFoundError(f"Memory {memory_id} was not found.")
        return matches[0]

    def edit(self, memory_id: str, text: str) -> None:
        content = redact_text(text.strip())
        if not content:
            raise ValueError("Memory text cannot be empty.")
        path = self._memory_path(memory_id)
        previous = path.read_text(encoding="utf-8")
        header = previous.splitlines()[0]
        _atomic_private_replace(path, f"{header}\n# Memory\n\n{content}\n")
        self._invalidate_source(path)

    def forget(self, memory_id: str) -> None:
        path = self._memory_path(memory_id)
        path.unlink()
        self._invalidate_source(path)

    def _invalidate_source(self, path: Path) -> None:
        relative = path.resolve().relative_to(self._ensure_root()).as_posix()
        connection = self._connection()
        try:
            with connection:
                connection.execute("DELETE FROM sources WHERE path=?", (relative,))
        finally:
            connection.close()

    def list_memories(self) -> list[tuple[str, str, str]]:
        result = []
        for path in sorted(self.memory_root.glob("memory_*.md")):
            if path.is_symlink() or not path.is_file():
                continue
            match = re.match(r"memory_([a-f0-9]{12})_", path.name)
            if not match:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            preview = next((line.strip() for line in text.splitlines() if line.strip() and not line.startswith(("<!--", "#"))), "")
            result.append((match.group(1), path.name, preview[:180]))
        return result

    def load_conversation(self, limit: int = 20) -> list[dict[str, str]]:
        conversation_path = self.memory_root / "conversations.jsonl"
        try:
            lines = conversation_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        messages = []
        for line in lines[-max(limit * 2, 2):]:
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if item.get("role") in {"user", "assistant"} and isinstance(item.get("content"), str):
                messages.append({"role": item["role"], "content": item["content"][:12000]})
        return messages[-limit:]

    def append_conversation_turn(self, user_text: str, assistant_text: str) -> None:
        parent = _safe_private_dir(self.memory_root)
        path = parent / "conversations.jsonl"
        if path.is_symlink():
            raise OSError("Conversation history cannot be a symlink.")
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags, 0o600)
        try:
            if os.name == "posix":
                if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                    raise OSError("Conversation history is not a regular file.")
                os.fchmod(descriptor, 0o600)
                if fcntl is not None:
                    fcntl.flock(descriptor, fcntl.LOCK_EX)
            with os.fdopen(descriptor, "r+", encoding="utf-8") as stream:
                existing = stream.read().splitlines()[-(MAX_CONVERSATION_MESSAGES - 2):]
                new_records = [
                    json.dumps({"role": role, "content": redact_text(content)[:12000], "timestamp": datetime.now(timezone.utc).isoformat()}, ensure_ascii=False)
                    for role, content in (("user", user_text), ("assistant", assistant_text))
                ]
                stream.seek(0)
                stream.truncate()
                stream.write("\n".join((*existing, *new_records)) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        except Exception:
            try:
                os.close(descriptor)
            except OSError:
                pass
            raise

    def write_pentest(self, plan, report, assessment_id: str, started_at: str, status: str | None = None,
                      failure_note: str | None = None) -> Path:
        """Persist a terminal scan record, based on structured scanner evidence only."""
        if not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}", assessment_id):
            raise ValueError("Invalid assessment ID.")
        target = plan.target.normalized
        completed_at = getattr(report, "completed_at", datetime.now(timezone.utc).isoformat())
        results = list(getattr(report, "results", ()))
        report_cancelled = bool(getattr(report, "cancelled", False))
        if status is None:
            attempted = [item for item in results if item.status not in {"not-run", "stopped"}]
            if report_cancelled:
                status = "cancelled"
            elif results and all(item.status == "completed" for item in results) and not plan.missing_tools:
                status = "completed"
            elif attempted and all(item.status in {"failed", "timeout"} for item in attempted):
                status = "failed"
            else:
                status = "partial"
        if status not in {"completed", "partial", "failed", "cancelled"}:
            raise ValueError("Invalid terminal assessment status.")
        metadata = {
            "assessment_id": assessment_id,
            "started_at": started_at,
            "completed_at": completed_at,
            "target": target,
            "target_type": "IP" if plan.target.is_ip else "hostname",
            "authorization_status": "confirmed",
            "status": status,
            "resolved_ips": list(plan.target.resolved_ips),
            "missing_tools": list(plan.missing_tools),
            "planned_tools": [
                {"name": step.name, "arguments": [redact_text(str(arg)) for arg in step.argv]}
                for step in getattr(plan, "steps", ())
            ],
            "checks": [
                {"name": result.name, "status": result.status, "return_code": result.return_code, "note": redact_text(result.note)[:300], "arguments": [redact_text(str(arg)) for arg in result.argv]}
                for result in results
            ],
            "findings": [redact_text(item)[:500] for item in getattr(report, "findings", ())],
        }
        lines = [
            "# Penetration Test Memory",
            "",
            f"<!-- valentina-pentest: {json.dumps(metadata, ensure_ascii=False, separators=(',', ':'))} -->",
            "",
            "## Assessment Information",
            f"- Assessment ID: {assessment_id}",
            f"- Started At: {started_at}",
            f"- Completed At: {completed_at}",
            f"- Target: {target}",
            f"- Target Type: {metadata['target_type']}",
            "- Authorization Status: Confirmed for this assessment only",
            f"- Status: {status.title()}",
            "",
            "## Approved Scope",
            f"- Normalized target: {target}",
            f"- Resolved addresses at confirmation: {', '.join(plan.target.resolved_ips)}",
            "- Scope restriction: one confirmed host and origin; no subdomain expansion",
            "",
            "## Execution Plan",
            "- Tools and approved arguments:",
        ]
        if metadata["planned_tools"]:
            for step in metadata["planned_tools"]:
                rendered = " ".join(step["arguments"])
                lines.append(f"  - {step['name']}: `{rendered}`")
        else:
            lines.append("  - No available scanner command was planned.")
        if plan.missing_tools:
            lines.extend(("", "## Incomplete Checks and Errors"))
            lines.extend(f"- {redact_text(tool)}: unavailable before execution." for tool in plan.missing_tools)
        if failure_note:
            if "## Incomplete Checks and Errors" not in lines:
                lines.extend(("", "## Incomplete Checks and Errors"))
            lines.append(f"- Assessment execution error: {redact_text(failure_note)[:500]}")
        lines.extend(("", "## Checks Performed"))
        if results:
            for result in results:
                lines.append(f"- {result.name}: {result.status}. {redact_text(result.note)}".rstrip())
        else:
            lines.append("- No checks completed.")
        lines.extend(("", "## Findings"))
        findings = metadata["findings"]
        if findings:
            for index, finding in enumerate(findings, 1):
                lines.extend((f"### Scanner output summary {index}", f"- Evidence summary: {finding}"))
        else:
            lines.append("- No findings were extracted. This does not establish that the target is secure.")
        lines.extend(("", "## Assessment Summary", f"- Status: {status}", f"- Checks unavailable: {', '.join(plan.missing_tools) if plan.missing_tools else 'None reported.'}", "- Raw scanner output is not included in this memory record.", "", "## Notes", "- This is a historical assessment record.", "- Findings may be outdated.", "- This record does not authorize future testing."))
        slug = _slug(target)
        path = self.memory_root / f"pentest_{assessment_id}_{slug}.md"
        _atomic_private_create(path, redact_text("\n".join(lines)) + "\n")
        return path

    def list_pentests(self, month: str | None = None) -> list[dict]:
        records = []
        root = self._ensure_root()
        for path in root.glob("pentest_*.md"):
            if path.is_symlink() or not path.is_file():
                continue
            metadata = _read_pentest_metadata(path)
            if metadata:
                metadata["source"] = path.name
                records.append(metadata)
        records.extend(_read_legacy_pentests(root / "pentest_scans.jsonl", root))
        if month:
            records = [item for item in records if str(item.get("started_at", item.get("completed_at", ""))).startswith(month)]
        return sorted(records, key=lambda item: str(item.get("started_at", item.get("completed_at", ""))), reverse=True)

    def find_pentest(self, assessment_id: str) -> dict:
        for record in self.list_pentests():
            if record.get("assessment_id") == assessment_id:
                return record
        raise FileNotFoundError(f"Pentest assessment {assessment_id} was not found.")

    def read_pentest(self, assessment_id: str) -> str:
        record = self.find_pentest(assessment_id)
        if record.get("legacy"):
            return json.dumps(record, ensure_ascii=False, indent=2)
        source = record.get("source", "")
        if not isinstance(source, str) or Path(source).name != source or not source.startswith("pentest_"):
            raise OSError("Assessment source path is invalid.")
        path = self.memory_root / source
        if path.is_symlink() or path.resolve().parent != self._ensure_root():
            raise OSError("Assessment source is outside the memory directory.")
        return path.read_text(encoding="utf-8")

    def search_pentests(self, query: str = "", target: str | None = None, date_from: str | None = None,
                        date_to: str | None = None, status: str | None = None,
                        severity: str | None = None, tool: str | None = None) -> list[dict]:
        records = self.list_pentests()
        if target:
            normalized = _normalize_target(target)
            records = [item for item in records if _normalize_target(str(item.get("target", ""))) == normalized]
        if date_from:
            records = [item for item in records if str(item.get("started_at", item.get("completed_at", "")))[:10] >= date_from]
        if date_to:
            records = [item for item in records if str(item.get("started_at", item.get("completed_at", "")))[:10] <= date_to]
        if status:
            records = [item for item in records if str(item.get("status", "")).lower() == status.lower()]
        query_terms = {word.lower() for word in re.findall(r"[\w.-]+", query)}
        selected = []
        for item in records:
            checks = item.get("checks", [])
            findings = item.get("findings", [])
            if severity and not any(severity.lower() in str(finding).lower() for finding in findings):
                continue
            if tool and not any(tool.lower() in str(check.get("name", check)) .lower() for check in checks):
                continue
            haystack = json.dumps(item, ensure_ascii=False).lower()
            if query_terms and not any(term in haystack for term in query_terms):
                continue
            selected.append(item)
        return selected

    def compare_pentests(self, earlier_id: str, later_id: str) -> dict:
        earlier = self.find_pentest(earlier_id)
        later = self.find_pentest(later_id)
        first_findings = set(earlier.get("findings", ()))
        second_findings = set(later.get("findings", ()))
        first_checks = {item.get("name"): item.get("status") for item in earlier.get("checks", []) if isinstance(item, dict)}
        second_checks = {item.get("name"): item.get("status") for item in later.get("checks", []) if isinstance(item, dict)}
        same_scope = _normalize_target(str(earlier.get("target", ""))) == _normalize_target(str(later.get("target", "")))
        shared_checks = set(first_checks) & set(second_checks)
        comparable = same_scope and bool(shared_checks) and all(first_checks.get(name) == "completed" and second_checks.get(name) == "completed" for name in shared_checks)
        return {
            "earlier": earlier,
            "later": later,
            "present_in_both": sorted(first_findings & second_findings),
            "only_earlier": sorted(first_findings - second_findings),
            "only_later": sorted(second_findings - first_findings),
            "inconclusive": not comparable or set(first_checks) != set(second_checks),
        }


def _normalize_target(value: str) -> str:
    value = value.strip().lower().rstrip("/")
    if not value:
        return value
    try:
        from urllib.parse import urlsplit
        parsed = urlsplit(value if "://" in value else "https://" + value)
        host = parsed.hostname or value
        try:
            host = ipaddress.ip_address(host).compressed
            if ":" in host:
                host = f"[{host}]"
        except ValueError:
            host = host.encode("idna").decode("ascii").lower()
        port = parsed.port
        scheme = parsed.scheme or "https"
        default_port = 443 if scheme == "https" else 80
        return f"{scheme}://{host}" + (f":{port}" if port and port != default_port else "")
    except (ValueError, UnicodeError):
        return value


def _read_pentest_metadata(path: Path) -> dict | None:
    try:
        first_lines = path.read_text(encoding="utf-8")[:12000].splitlines()
    except OSError:
        return None
    for line in first_lines[:8]:
        match = re.fullmatch(r"<!-- valentina-pentest: (.+) -->", line)
        if match:
            try:
                metadata = json.loads(match.group(1))
                return metadata if isinstance(metadata, dict) else None
            except json.JSONDecodeError:
                return None
    return None


def _read_legacy_pentests(path: Path, memory_root: Path) -> list[dict]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    records = []
    for line in lines:
        try:
            old = json.loads(line)
        except json.JSONDecodeError:
            continue
        completed = str(old.get("completed_at", "unknown"))
        digest = hashlib.sha256((str(old.get("target", "")) + completed).encode()).hexdigest()[:8]
        records.append({
            "assessment_id": f"legacy-{digest}",
            "started_at": completed,
            "completed_at": completed,
            "target": old.get("target", ""),
            "status": old.get("status", "unknown"),
            "authorization_status": "confirmed" if old.get("authorization_confirmed") else "unknown",
            "checks": old.get("tools", []),
            "findings": re.findall(r"(?m)^- (.+)$", str(old.get("summary", ""))),
            "source": str(path.name),
            "legacy": True,
        })
    return records


def new_assessment_id() -> tuple[str, str]:
    started = datetime.now(timezone.utc)
    assessment_id = started.strftime("%Y%m%dT%H%M%SZ-") + secrets.token_hex(4)
    return assessment_id, started.isoformat()
