"""FastAPI backend entry point.

Run with: uv run main.py
"""
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

# Load environment variables from .env (located next to this file)
BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(BACKEND_DIR / ".env")

PORT = int(os.getenv("PORT", "8000"))
HOST = os.getenv("HOST", "0.0.0.0")


def _resolve_db_path(raw: str) -> str:
    path = Path(raw)
    if not path.is_absolute():
        path = BACKEND_DIR / raw
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


DB_PATH = _resolve_db_path(os.getenv("DB_PATH", "app.db"))

# Local imports happen after env loading so core modules see the same values.
from core.config import DB_PATH as CORE_DB_PATH  # noqa: E402
from core.db import get_connection, init_db  # noqa: E402
from api.model_configs import router as models_router  # noqa: E402
from api.novels import router as novels_router  # noqa: E402
from api.extraction import router as extraction_router  # noqa: E402
from api.skills import router as skills_router  # noqa: E402
from api.chat import router as chat_router  # noqa: E402
from api.generation import router as generation_router  # noqa: E402
from api.story import router as story_router  # noqa: E402


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="xnovel Backend", version="0.1.0", lifespan=lifespan)

# Permissive CORS for local frontend development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount the model-configuration router at the root so it remains
# compatible with the Vite /api → '' rewrite used by the dev server.
app.include_router(models_router)

# Mount the novel module router (upload, chapter parsing, reading, edit, search).
app.include_router(novels_router)

# 提取模块（ETL 流程：小说 → MD 素材库）
app.include_router(extraction_router)

# 使用模块（Skills 引擎：素材库 → 创作输出）
app.include_router(skills_router)

# Ad-hoc chat（供 AIPanel 直接调 LLM，不走 Skills 体系）
app.include_router(chat_router)

# 创作模块（AI 章节生成：outline + 多章正文 + 增量素材）
app.include_router(generation_router)

# Prompt Pack / Workflow Pack（oh-story 等外部技能 → 项目级资产）
app.include_router(story_router)


class HealthResponse(BaseModel):
    status: str
    service: str
    timestamp: str
    port: int


class DbCheckResponse(BaseModel):
    status: str
    database: str
    reachable: bool
    tables: list[str]
    last_check: str | None = None
    error: str | None = None


@app.get("/", tags=["root"])
def root() -> dict[str, str]:
    return {"message": "xnovel backend is running", "docs": "/docs"}


@app.get("/health", response_model=HealthResponse, tags=["health"])
def health() -> HealthResponse:
    """Liveness probe for the backend service."""
    return HealthResponse(
        status="ok",
        service="xnovel-backend",
        timestamp=datetime.now(timezone.utc).isoformat(),
        port=PORT,
    )


@app.get("/db-check", response_model=DbCheckResponse, tags=["health"])
def db_check() -> DbCheckResponse:
    """Verify SQLite connectivity and report schema information."""
    try:
        conn = get_connection()
        try:
            cursor = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )
            tables = [row["name"] for row in cursor.fetchall()]

            cursor = conn.execute("SELECT COUNT(*) AS cnt FROM health_check")
            count = cursor.fetchone()["cnt"]

            # Record this health probe so the row count grows over time
            now_iso = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "INSERT INTO health_check (checked_at) VALUES (?)", (now_iso,)
            )
            conn.commit()

            return DbCheckResponse(
                status="ok",
                database=str(CORE_DB_PATH),
                reachable=True,
                tables=tables,
                last_check=now_iso,
            )
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001 - surface the error to the client
        raise HTTPException(status_code=500, detail=f"Database error: {exc}") from exc


if __name__ == "__main__":
    uvicorn.run("main:app", host=HOST, port=PORT, reload=False)