"""SQLite persistence for CTF authoring runs and their stage results."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from core.artificial_intelligence import get_database_path


class SQLiteDatabase:
    """Persist challenge runs and per-stage inputs/outputs in the app SQLite file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @classmethod
    def from_environment(cls) -> "SQLiteDatabase":
        return cls(get_database_path())

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS challenge_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_type TEXT NOT NULL,
                    brief TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'running'
                        CHECK (status IN ('running', 'completed', 'failed')),
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                    finished_at TEXT
                );

                CREATE TABLE IF NOT EXISTS stage_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id INTEGER NOT NULL REFERENCES challenge_runs(id) ON DELETE CASCADE,
                    position INTEGER NOT NULL,
                    stage TEXT NOT NULL,
                    request_text TEXT NOT NULL,
                    output_text TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'running'
                        CHECK (status IN ('running', 'completed', 'failed')),
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                    UNIQUE (run_id, position)
                );

                CREATE INDEX IF NOT EXISTS idx_challenge_runs_created_at
                    ON challenge_runs(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_stage_results_run_position
                    ON stage_results(run_id, position);
                """
            )

    def create_run(self, run_type: str, brief: str) -> int:
        if not run_type.strip() or not brief.strip():
            raise ValueError("run_type and brief must not be empty")
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO challenge_runs(run_type, brief) VALUES (?, ?)",
                (run_type, brief.strip()),
            )
            return int(cursor.lastrowid)

    def start_stage(self, run_id: int, position: int, stage: str, request_text: str) -> int:
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO stage_results(run_id, position, stage, request_text)
                VALUES (?, ?, ?, ?)
                """,
                (run_id, position, stage, request_text),
            )
            return int(cursor.lastrowid)

    def finish_stage(self, stage_result_id: int, output_text: str, status: str = "completed") -> None:
        if status not in {"completed", "failed"}:
            raise ValueError("stage status must be completed or failed")
        with self._connect() as connection:
            connection.execute(
                "UPDATE stage_results SET output_text = ?, status = ? WHERE id = ?",
                (output_text, status, stage_result_id),
            )

    def finish_run(self, run_id: int, status: str) -> None:
        if status not in {"completed", "failed"}:
            raise ValueError("run status must be completed or failed")
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE challenge_runs
                SET status = ?, finished_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE id = ?
                """,
                (status, run_id),
            )

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        if limit <= 0:
            raise ValueError("limit must be positive")
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, run_type, brief, status, created_at, finished_at
                FROM challenge_runs
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_run(self, run_id: int) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, run_type, brief, status, created_at, finished_at
                FROM challenge_runs WHERE id = ?
                """,
                (run_id,),
            ).fetchone()
            if row is None:
                return None
            run = dict(row)
            stages = connection.execute(
                """
                SELECT position, stage, request_text, output_text, status, created_at
                FROM stage_results WHERE run_id = ? ORDER BY position
                """,
                (run_id,),
            ).fetchall()
            run["stages"] = [dict(stage) for stage in stages]
            return run
