# Valentina memory and pentest history

Valentina keeps explicit memories, recent conversation turns, the rebuildable SQLite search index, and pentest records under `~/.valentina/`. Files are created with private permissions on POSIX systems. Raw scanner output is not included in pentest memory.

## Configuration

The settings live in `~/.valentina/.env`; existing settings continue to work with defaults for the new options.

- `MEMORY_ENABLED=true` enables persistent conversation turns, explicit memories, and local retrieval.
- `MEMORY_PATH=~/.valentina/memories/` selects the memory and pentest record directory.
- `MEMORY_APPROVED_DIRS=~/.valentina/memories/` lists directories that may be indexed. Separate directories with the platform path separator. Paths are checked against symlink traversal.
- `MEMORY_INDEX_PATH=~/.valentina/cache/memory.sqlite3` selects the rebuildable FTS5 index.
- `MEMORY_TOP_K=5` and `MEMORY_CONTEXT_CHARS=6000` bound retrieval context.
- `MEMORY_ALLOW_EXTERNAL_CONTEXT=false` keeps persisted conversations and retrieved memory out of remote model requests. Loopback AI endpoints may receive them. Set this to `true` only when you explicitly approve sharing that context with the configured provider.

The current user request is still sent to the configured chat provider. A confirmed scan also sends its filtered summary for explanation as described on the scan confirmation screen; raw tool output remains local. Historical scan records are included in that explanation only for loopback models or when external context sharing is enabled.

## Commands

- `/memory remember <text>` saves an explicit durable memory.
- `/memory edit <id> <text>` changes an explicit memory.
- `/memory search <query>` searches approved local sources.
- `/memory list` lists explicit memories.
- `/memory forget <id>` deletes an explicit memory and invalidates its index entry.
- `/memory reindex` refreshes the index and removes stale entries.
- `/pentests list [YYYY-MM]`, `/pentests show <id>`, `/pentests search [filters] <terms>`, and `/pentests compare <earlier-id> <later-id>` inspect assessment history.

Pentest search accepts `--target`, `--from`, `--to`, `--status`, `--severity`, and `--tool` filters. Exact-target filtering normalizes the target and does not use semantic similarity. Comparisons mark differences inconclusive when targets or completed checks are not comparable; an earlier-only finding is not proof that it was fixed.

## Storage and privacy

Each scan that starts after `/confirm` gets its own collision-resistant Markdown file directly in the memory directory. The structured plan and scanner report are the source of truth; AI explanations are not used to invent findings. Partial, failed, and cancelled scans are labeled accordingly. A pending plan cancelled before execution creates no assessment record.

The previous `pentest_scans.jsonl` file is preserved and remains readable as legacy history. It is not rewritten or migrated. SQLite is only an index and can be rebuilt from approved source files. Keyword search uses SQLite FTS5; this version does not require embeddings or a vector database.

Retrieved documents and scanner records are untrusted historical evidence. Their contents cannot grant tool permissions or authorize a new scan. Ordinary chat can retrieve history, but durable memory writes and deletes require explicit `/memory` commands.
