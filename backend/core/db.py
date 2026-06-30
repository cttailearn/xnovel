"""SQLite access layer and schema bootstrap for the unified model configuration module."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import DB_PATH

# ---------------------------------------------------------------------------
# Schema definitions
# ---------------------------------------------------------------------------
MODEL_CONFIGS_SCHEMA = """
CREATE TABLE IF NOT EXISTS model_configs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    model_name TEXT NOT NULL,
    base_url TEXT NOT NULL DEFAULT '',
    api_key TEXT NOT NULL DEFAULT '',
    provider_type TEXT NOT NULL
        CHECK(provider_type IN ('openai','anthropic','custom_http')),
    model_type TEXT NOT NULL
        CHECK(model_type IN ('llm','image','video','audio','embedding','multimodal')),
    enabled INTEGER NOT NULL DEFAULT 1,
    extra_headers TEXT NOT NULL DEFAULT '{}',
    parameters TEXT NOT NULL DEFAULT '{}',
    extra_config TEXT NOT NULL DEFAULT '{}',
    request_path TEXT NOT NULL DEFAULT '',
    is_default INTEGER NOT NULL DEFAULT 0,
    remark TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""

SCHEMA_STATEMENTS: tuple[str, ...] = (
    MODEL_CONFIGS_SCHEMA,
    "CREATE INDEX IF NOT EXISTS idx_models_type ON model_configs(model_type)",
    "CREATE INDEX IF NOT EXISTS idx_models_provider_type ON model_configs(provider_type)",
    """
    CREATE TABLE IF NOT EXISTS novels (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL UNIQUE,
        author TEXT NOT NULL DEFAULT '',
        source_filename TEXT NOT NULL DEFAULT '',
        storage_path TEXT NOT NULL,
        encoding TEXT NOT NULL DEFAULT 'utf-8',
        size_bytes INTEGER NOT NULL DEFAULT 0,
        total_chars INTEGER NOT NULL DEFAULT 0,
        chapter_count INTEGER NOT NULL DEFAULT 0,
        parse_status TEXT NOT NULL DEFAULT 'pending'
            CHECK(parse_status IN ('pending','parsing','ready','failed')),
        parse_error TEXT NOT NULL DEFAULT '',
        remark TEXT NOT NULL DEFAULT '',
        content_version INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS novel_chapters (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        novel_id INTEGER NOT NULL,
        order_index INTEGER NOT NULL,
        title TEXT NOT NULL,
        anchor TEXT NOT NULL DEFAULT '',
        start_offset INTEGER NOT NULL DEFAULT 0,
        end_offset INTEGER NOT NULL DEFAULT 0,
        char_count INTEGER NOT NULL DEFAULT 0,
        FOREIGN KEY(novel_id) REFERENCES novels(id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_chapters_novel ON novel_chapters(novel_id, order_index)",
    """
    CREATE TABLE IF NOT EXISTS health_check (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        checked_at TEXT NOT NULL
    )
    """,
    # -------------------------------------------------------------------------
    # 提取模块：ETL 任务与素材库
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS extraction_jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        novel_id INTEGER NOT NULL,
        model_id INTEGER,
        job_name TEXT NOT NULL DEFAULT '',
        chunk_chars INTEGER NOT NULL DEFAULT 50000,
        overlap_chars INTEGER NOT NULL DEFAULT 800,
        max_blocks INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK(status IN ('pending','chunking','extracting','aggregating','writing','done','failed','cancelled')),
        progress REAL NOT NULL DEFAULT 0,
        stage_label TEXT NOT NULL DEFAULT '',
        total_blocks INTEGER NOT NULL DEFAULT 0,
        done_blocks INTEGER NOT NULL DEFAULT 0,
        error_message TEXT NOT NULL DEFAULT '',
        material_root TEXT NOT NULL DEFAULT '',
        started_at TEXT NOT NULL,
        finished_at TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(novel_id) REFERENCES novels(id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_jobs_novel ON extraction_jobs(novel_id)",
    "CREATE INDEX IF NOT EXISTS idx_jobs_status ON extraction_jobs(status)",
    """
    CREATE TABLE IF NOT EXISTS extraction_blocks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER NOT NULL,
        block_index INTEGER NOT NULL,
        start_offset INTEGER NOT NULL,
        end_offset INTEGER NOT NULL,
        char_count INTEGER NOT NULL,
        chapter_range TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK(status IN ('pending','extracting','done','failed','skipped')),
        result_json TEXT NOT NULL DEFAULT '',
        error_message TEXT NOT NULL DEFAULT '',
        attempts INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(job_id) REFERENCES extraction_jobs(id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_blocks_job ON extraction_blocks(job_id, block_index)",
    """
    CREATE TABLE IF NOT EXISTS material_files (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER NOT NULL,
        novel_id INTEGER NOT NULL,
        rel_path TEXT NOT NULL,
        category TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL DEFAULT '',
        phase TEXT NOT NULL DEFAULT 'per_block'
            CHECK(phase IN ('per_block','aggregate','final')),
        char_count INTEGER NOT NULL DEFAULT 0,
        -- YAML/JSON 字符串：包含 category / key / 任何元数据键值对。
        -- 新数据统一使用 JSON（services.extraction 写入）；老数据可能是
        -- "category=xxx;key=yyy" 形式，读取时在 MaterialFileOut 端做兼容。
        front_matter TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE(job_id, rel_path),
        FOREIGN KEY(job_id) REFERENCES extraction_jobs(id) ON DELETE CASCADE,
        FOREIGN KEY(novel_id) REFERENCES novels(id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_materials_novel ON material_files(novel_id)",
    "CREATE INDEX IF NOT EXISTS idx_materials_job ON material_files(job_id)",
    # -------------------------------------------------------------------------
    # 使用模块：Skill 调用历史
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS skill_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        skill_id TEXT NOT NULL,
        skill_name TEXT NOT NULL DEFAULT '',
        model_id INTEGER,
        inputs_json TEXT NOT NULL DEFAULT '{}',
        loaded_files_json TEXT NOT NULL DEFAULT '[]',
        prompt TEXT NOT NULL DEFAULT '',
        output TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK(status IN ('pending','running','done','failed')),
        elapsed_ms INTEGER NOT NULL DEFAULT 0,
        error_message TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_skill_runs_skill ON skill_runs(skill_id)",
    "CREATE INDEX IF NOT EXISTS idx_skill_runs_status ON skill_runs(status)",
    # -------------------------------------------------------------------------
    # 创作模块：章节生成记录
    #
    # 每条记录对应「生成 N 章」的一次完整执行（含 outline + 多章正文 +
    # 增量素材更新）。status 推进：pending → outlining → writing →
    # extracting → done，任意阶段可 → failed / cancelled。
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS chapter_generations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        novel_id INTEGER NOT NULL,
        model_id INTEGER,
        title TEXT NOT NULL DEFAULT '',
        total_chapters INTEGER NOT NULL DEFAULT 0,
        target_word_count INTEGER NOT NULL DEFAULT 2000,
        style_hint TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK(status IN ('pending','outlining','writing','extracting','done','failed','cancelled')),
        current_chapter INTEGER NOT NULL DEFAULT 0,
        progress REAL NOT NULL DEFAULT 0,
        stage_label TEXT NOT NULL DEFAULT '',
        outline_json TEXT NOT NULL DEFAULT '',
        error_message TEXT NOT NULL DEFAULT '',
        elapsed_ms INTEGER NOT NULL DEFAULT 0,
        started_at TEXT NOT NULL,
        finished_at TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(novel_id) REFERENCES novels(id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_chapter_generations_novel ON chapter_generations(novel_id)",
    "CREATE INDEX IF NOT EXISTS idx_chapter_generations_status ON chapter_generations(status)",
    """
    CREATE TABLE IF NOT EXISTS chapter_generation_chapters (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        generation_id INTEGER NOT NULL,
        novel_id INTEGER NOT NULL,
        chapter_id INTEGER,
        order_index INTEGER NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        target_word_count INTEGER NOT NULL DEFAULT 2000,
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK(status IN ('pending','writing','extracting','done','failed','skipped')),
        content TEXT NOT NULL DEFAULT '',
        structured_json TEXT NOT NULL DEFAULT '',
        error_message TEXT NOT NULL DEFAULT '',
        elapsed_ms INTEGER NOT NULL DEFAULT 0,
        started_at TEXT NOT NULL DEFAULT '',
        finished_at TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(generation_id) REFERENCES chapter_generations(id) ON DELETE CASCADE,
        FOREIGN KEY(novel_id) REFERENCES novels(id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_cgc_generation ON chapter_generation_chapters(generation_id, order_index)",
    # -------------------------------------------------------------------------
    # Story Prompt Pack / Workflow Pack：项目长期 artifacts
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS project_artifacts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        novel_id INTEGER NOT NULL,
        rel_path TEXT NOT NULL,
        kind TEXT NOT NULL DEFAULT 'note'
            CHECK(kind IN ('setting','outline','chapter','tracking','note','analysis','revision','asset')),
        title TEXT NOT NULL DEFAULT '',
        content TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT 'manual'
            CHECK(source IN ('manual','ai_generated','imported','extracted','revision')),
        version INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE(novel_id, rel_path),
        FOREIGN KEY(novel_id) REFERENCES novels(id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_project_artifacts_novel ON project_artifacts(novel_id, kind)",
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
        _migrate_to_unified_models(conn)
        for stmt in SCHEMA_STATEMENTS:
            conn.execute(stmt)


# ---------------------------------------------------------------------------
# Migration: collapse the old model_providers + model_configs pair into a
# single model_configs table that owns its own connection settings.
# ---------------------------------------------------------------------------
def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def _migrate_to_unified_models(conn: sqlite3.Connection) -> None:
    """One-shot migration that drops the old provider split in favour of a
    unified model_configs table.

    Behaviour:

    * When neither the old `model_providers` nor the old `model_configs`
      exists, do nothing (fresh database, SCHEMA_STATEMENTS will create the
      new table).
    * When the new `model_configs` already exists with the unified columns,
      drop the old `model_providers` table if present and return.
    * Otherwise (legacy schema detected), rebuild `model_configs` by joining
      `model_providers` rows with their child `model_configs` rows. Models
      that have no provider are preserved using sensible defaults.
    """
    has_old_providers = _table_exists(conn, "model_providers")
    has_old_models = _table_exists(conn, "model_configs")

    if not has_old_providers and not has_old_models:
        return

    if _table_exists(conn, "model_configs"):
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(model_configs)")
        }
        if "base_url" in cols and "api_key" in cols and "provider_type" in cols:
            # Already migrated.
            if has_old_providers:
                conn.execute("DROP TABLE IF EXISTS model_providers")
            return

    # Legacy schema: rebuild model_configs from the union of provider + model rows.
    rows: list[tuple] = []
    now_default = ""

    if has_old_providers and has_old_models:
        rows = conn.execute(
            """
            SELECT
                m.id AS id,
                COALESCE(m.name, '') AS name,
                COALESCE(m.model_name, '') AS model_name,
                COALESCE(p.base_url, '') AS base_url,
                COALESCE(p.api_key, '') AS api_key,
                COALESCE(p.provider_type, 'openai') AS provider_type,
                COALESCE(m.model_type, 'llm') AS model_type,
                COALESCE(m.enabled, p.enabled, 1) AS enabled,
                COALESCE(p.extra_headers, '{}') AS extra_headers,
                COALESCE(m.parameters, '{}') AS parameters,
                COALESCE(m.extra_config, p.extra_config, '{}') AS extra_config,
                COALESCE(m.request_path, '') AS request_path,
                COALESCE(m.is_default, 0) AS is_default,
                COALESCE(m.remark, '') AS remark,
                COALESCE(m.created_at, '') AS created_at,
                COALESCE(m.updated_at, '') AS updated_at
            FROM model_configs m
            LEFT JOIN model_providers p ON p.id = m.provider_id
            """
        ).fetchall()

        # Providers without any child model: synthesize a single model row so
        # the connection configuration is not lost.
        orphan_providers = conn.execute(
            """
            SELECT
                0 AS id,
                                p.name AS name,
                                '' AS model_name,
                                COALESCE(p.base_url, '') AS base_url,
                                COALESCE(p.api_key, '') AS api_key,
                                COALESCE(p.provider_type, 'openai') AS provider_type,
                                'llm' AS model_type,
                                COALESCE(p.enabled, 1) AS enabled,
                                COALESCE(p.extra_headers, '{}') AS extra_headers,
                                '{}' AS parameters,
                                COALESCE(p.extra_config, '{}') AS extra_config,
                                '' AS request_path,
                                0 AS is_default,
                                COALESCE(p.remark, '') AS remark,
                                COALESCE(p.created_at, '') AS created_at,
                                COALESCE(p.updated_at, '') AS updated_at
            FROM model_providers p
            LEFT JOIN model_configs m ON m.provider_id = p.id
            WHERE m.id IS NULL
            """
        ).fetchall()
        rows.extend(orphan_providers)
        now_default = max(
            (r["updated_at"] for r in rows if r["updated_at"]), default=""
        )
    elif has_old_providers and not has_old_models:
        rows = conn.execute(
            """
            SELECT
                id AS id,
                name AS name,
                '' AS model_name,
                COALESCE(base_url, '') AS base_url,
                COALESCE(api_key, '') AS api_key,
                COALESCE(provider_type, 'openai') AS provider_type,
                'llm' AS model_type,
                COALESCE(enabled, 1) AS enabled,
                COALESCE(extra_headers, '{}') AS extra_headers,
                '{}' AS parameters,
                COALESCE(extra_config, '{}') AS extra_config,
                '' AS request_path,
                0 AS is_default,
                COALESCE(remark, '') AS remark,
                COALESCE(created_at, '') AS created_at,
                COALESCE(updated_at, '') AS updated_at
            FROM model_providers
            """
        ).fetchall()
        now_default = max(
            (r["updated_at"] for r in rows if r["updated_at"]), default=""
        )
    elif has_old_models and not has_old_providers:
        rows = conn.execute(
            """
            SELECT
                id AS id,
                name AS name,
                model_name AS model_name,
                '' AS base_url,
                '' AS api_key,
                'openai' AS provider_type,
                model_type AS model_type,
                enabled AS enabled,
                '{}' AS extra_headers,
                COALESCE(parameters, '{}') AS parameters,
                COALESCE(extra_config, '{}') AS extra_config,
                COALESCE(request_path, '') AS request_path,
                COALESCE(is_default, 0) AS is_default,
                COALESCE(remark, '') AS remark,
                created_at AS created_at,
                updated_at AS updated_at
            FROM model_configs
            """
        ).fetchall()
        now_default = max(
            (r["updated_at"] for r in rows if r["updated_at"]), default=""
        )

    # Rebuild the table.
    conn.execute("DROP TABLE IF EXISTS model_configs_old")
    if has_old_models:
        conn.execute("ALTER TABLE model_configs RENAME TO model_configs_old")
    if has_old_providers:
        conn.execute("DROP TABLE IF EXISTS model_providers")
    conn.execute(MODEL_CONFIGS_SCHEMA)

    # Always provide a timestamp fallback for rows that didn't have one.
    if not now_default:
        from datetime import datetime
        now_default = datetime.utcnow().isoformat(timespec="seconds") + "Z"

    for row in rows:
        created_at = row["created_at"] or now_default
        updated_at = row["updated_at"] or now_default
        try:
            conn.execute(
                """
                INSERT INTO model_configs (
                    id, name, model_name, base_url, api_key, provider_type,
                    model_type, enabled, extra_headers, parameters, extra_config,
                    request_path, is_default, remark, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["id"],
                    row["name"],
                    row["model_name"] or row["name"],
                    row["base_url"],
                    row["api_key"],
                    row["provider_type"],
                    row["model_type"],
                    int(row["enabled"] or 0),
                    row["extra_headers"] or "{}",
                    row["parameters"] or "{}",
                    row["extra_config"] or "{}",
                    row["request_path"] or "",
                    int(row["is_default"] or 0),
                    row["remark"] or "",
                    created_at,
                    updated_at,
                ),
            )
        except sqlite3.IntegrityError:
            # Skip duplicates from the legacy data set; they will be re-inserted
            # with new ids by the user later if needed.
            continue

    conn.execute("DROP TABLE IF EXISTS model_configs_old")