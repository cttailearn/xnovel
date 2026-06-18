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


HOST: str = os.getenv("HOST", "0.0.0.0")
PORT: int = int(os.getenv("PORT", "8000"))
DB_PATH: str = _resolve_db_path(os.getenv("DB_PATH", "app.db"))