"""Centralized application settings loaded from .env / environment variables."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")


def _resolve_db_path(raw: str) -> str:
    """Resolve a DB path that may be relative to the backend directory."""
    path = Path(raw)
    if not path.is_absolute():
        path = BACKEND_DIR / raw
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def _resolve_storage_dir(raw: str) -> str:
    """Resolve the novel storage directory and make sure it exists."""
    path = Path(raw)
    if not path.is_absolute():
        path = BACKEND_DIR / raw
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


HOST: str = os.getenv("HOST", "0.0.0.0")
PORT: int = int(os.getenv("PORT", "8000"))
DB_PATH: str = _resolve_db_path(os.getenv("DB_PATH", "app.db"))

# ---------------------------------------------------------------------------
# Novel module configuration
# ---------------------------------------------------------------------------
NOVEL_STORAGE_DIR: str = _resolve_storage_dir(
    os.getenv("NOVEL_STORAGE_DIR", "data/novels")
)
NOVEL_MAX_MB: int = int(os.getenv("NOVEL_MAX_MB", "50"))
NOVEL_IMPORT_ENABLED: bool = _env_bool("NOVEL_IMPORT_ENABLED", True)

# ---------------------------------------------------------------------------
# 提取模块 / 使用模块 configuration
# ---------------------------------------------------------------------------
MATERIAL_STORAGE_DIR: str = _resolve_storage_dir(
    os.getenv("MATERIAL_STORAGE_DIR", "data/materials")
)
EXTRACTION_CHUNK_CHARS: int = int(os.getenv("EXTRACTION_CHUNK_CHARS", "50000"))
EXTRACTION_OVERLAP_CHARS: int = int(os.getenv("EXTRACTION_OVERLAP_CHARS", "800"))
EXTRACTION_MAX_BLOCKS: int = int(os.getenv("EXTRACTION_MAX_BLOCKS", "0"))  # 0=不限制
EXTRACTION_DEFAULT_MODEL_ID: int = int(os.getenv("EXTRACTION_DEFAULT_MODEL_ID", "0"))
# 提取阶段对 LLM 的并发度（建议 2~8，过高会触发限流）
EXTRACTION_CONCURRENCY: int = max(1, int(os.getenv("EXTRACTION_CONCURRENCY", "4")))
# 任务级 checkpoint 续跑：分块已有 result_json 时直接跳过
EXTRACTION_RESUME_ENABLED: bool = _env_bool("EXTRACTION_RESUME_ENABLED", True)
SKILL_DEFAULT_MODEL_ID: int = int(os.getenv("SKILL_DEFAULT_MODEL_ID", "0"))
LLM_REQUEST_TIMEOUT: float = float(os.getenv("LLM_REQUEST_TIMEOUT", "120"))