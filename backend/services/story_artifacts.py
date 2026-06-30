"""Project artifacts：xnovel 项目的长期 Markdown 文件存储。"""
from __future__ import annotations

import sqlite3
from typing import Any

from core.db import db_session, get_connection
from core.id_types import make_material, make_novel
from schemas import ProjectArtifactCreate, ProjectArtifactOut, ProjectArtifactUpdate, utcnow_iso
from services.novels import get_novel


class ProjectArtifactNotFound(LookupError):
    pass


class ProjectArtifactInvalid(ValueError):
    pass


def _validate_rel_path(rel_path: str) -> str:
    rel = (rel_path or "").strip().replace("\\", "/")
    if not rel or rel.startswith("/") or ".." in rel.split("/"):
        raise ProjectArtifactInvalid("非法 artifact 路径")
    return rel


def _row_to_artifact(row: sqlite3.Row) -> ProjectArtifactOut:
    return ProjectArtifactOut(
        id=make_material(row["id"]),
        novel_id=make_novel(row["novel_id"]),
        rel_path=row["rel_path"],
        kind=row["kind"],
        title=row["title"] or "",
        content=row["content"] or "",
        source=row["source"] or "manual",
        version=row["version"] or 1,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_artifacts(novel_id: int, kind: str | None = None) -> list[ProjectArtifactOut]:
    get_novel(novel_id)
    sql = "SELECT * FROM project_artifacts WHERE novel_id = ?"
    params: list[Any] = [novel_id]
    if kind:
        sql += " AND kind = ?"
        params.append(kind)
    sql += " ORDER BY rel_path ASC"
    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_artifact(r) for r in rows]


def get_artifact(novel_id: int, rel_path: str) -> ProjectArtifactOut:
    rel = _validate_rel_path(rel_path)
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM project_artifacts WHERE novel_id = ? AND rel_path = ?",
            (novel_id, rel),
        ).fetchone()
    if row is None:
        raise ProjectArtifactNotFound(f"artifact {rel} 不存在")
    return _row_to_artifact(row)


def upsert_artifact(novel_id: int, payload: ProjectArtifactCreate) -> ProjectArtifactOut:
    get_novel(novel_id)
    rel = _validate_rel_path(payload.rel_path)
    title = payload.title or rel.rsplit("/", 1)[-1].replace(".md", "")
    now = utcnow_iso()
    with db_session() as conn:
        old = conn.execute(
            "SELECT id, version FROM project_artifacts WHERE novel_id = ? AND rel_path = ?",
            (novel_id, rel),
        ).fetchone()
        if old:
            conn.execute(
                "UPDATE project_artifacts SET kind=?, title=?, content=?, source=?, "
                "version=version+1, updated_at=? WHERE id=?",
                (payload.kind, title, payload.content, payload.source, now, old["id"]),
            )
        else:
            conn.execute(
                "INSERT INTO project_artifacts (novel_id, rel_path, kind, title, content, source, version, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)",
                (novel_id, rel, payload.kind, title, payload.content, payload.source, now, now),
            )
    return get_artifact(novel_id, rel)


def update_artifact(novel_id: int, rel_path: str, payload: ProjectArtifactUpdate) -> ProjectArtifactOut:
    current = get_artifact(novel_id, rel_path)
    data = payload.model_dump(exclude_unset=True)
    if not data:
        return current
    fields: list[str] = []
    params: list[Any] = []
    for key in ("kind", "title", "content", "source"):
        if key in data and data[key] is not None:
            fields.append(f"{key} = ?")
            params.append(data[key])
    fields.append("version = version + 1")
    fields.append("updated_at = ?")
    params.append(utcnow_iso())
    params.extend([novel_id, _validate_rel_path(rel_path)])
    with db_session() as conn:
        conn.execute(
            f"UPDATE project_artifacts SET {', '.join(fields)} WHERE novel_id = ? AND rel_path = ?",
            params,
        )
    return get_artifact(novel_id, rel_path)


def delete_artifact(novel_id: int, rel_path: str) -> None:
    rel = _validate_rel_path(rel_path)
    with db_session() as conn:
        cur = conn.execute(
            "DELETE FROM project_artifacts WHERE novel_id = ? AND rel_path = ?",
            (novel_id, rel),
        )
        if cur.rowcount == 0:
            raise ProjectArtifactNotFound(f"artifact {rel} 不存在")


__all__ = (
    "ProjectArtifactNotFound",
    "ProjectArtifactInvalid",
    "list_artifacts",
    "get_artifact",
    "upsert_artifact",
    "update_artifact",
    "delete_artifact",
)
