"""SQLite access layer and schema bootstrap for the model configuration module."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import DB_PATH

# SQL statements kept module-level so the schema is easy to inspect at a glance.
SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS model_providers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        provider_type TEXT NOT NULL
            CHECK(provider_type IN ('openai','anthropic','custom_http')),
        base_url TEXT NOT NULL DEFAULT '',
        api_key TEXT NOT NULL DEFAULT '',
        enabled INTEGER NOT NULL DEFAULT 1,
        extra_headers TEXT NOT NULL DEFAULT '{}',
        extra_config TEXT NOT NULL DEFAULT '{}',
        remark TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS model_configs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        provider_id INTEGER NOT NULL,
        name TEXT NOT NULL UNIQUE,
        model_type TEXT NOT NULL
            CHECK(model_type IN ('llm','image','video','audio','embedding','multimodal')),
        model_name TEXT NOT NULL,
        request_path TEXT NOT NULL DEFAULT '',
        enabled INTEGER NOT NULL DEFAULT 1,
        is_default INTEGER NOT NULL DEFAULT 0,
        parameters TEXT NOT NULL DEFAULT '{}',
        extra_config TEXT NOT NULL DEFAULT '{}',
        remark TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(provider_id) REFERENCES model_providers(id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_models_provider ON model_configs(provider_id)",
    "CREATE INDEX IF NOT EXISTS idx_models_type ON model_configs(model_type)",
)


def _ensure_db_file() -> None:
    """Make sure the SQLite file exists before opening a connection."""
    db_file = Path(DB_PATH)
    if not db_file.exists():
        db_file.parent.mkdir(parents=True, exist_ok=True)
        db_file.touch()


def get_connection() -> sqlite3.Connection:
    """Open a new SQLite connection with row factory + foreign keys enabled."""
    _ensure_db_file()
    conn = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    """Context manager that auto-commits on success and closes the connection."""
    conn = get_connection()
    try:
        conn.execute("BEGIN")
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create required tables if they do not already exist."""
    with db_session() as conn:
        for stmt in SCHEMA_STATEMENTS:
            conn.execute(stmt)