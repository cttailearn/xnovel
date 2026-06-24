"""提取模块服务层：实现 ETL 流水线（小说 → MD 素材库）。

整体流程：
1. 文本切块（``services.chunking``）
2. 第一轮：分块级 JSON 抽取（同步或异步，单块/多块调用 LLM）
3. 第二轮：聚合（overview / beat_sheet / 主角弧光 / 关系模组 / 世界观 / 伏笔 / 技法）
4. 角色档案合并：把所有分块中的角色卡合并为「主角 + 配角」
5. 渲染并写入 ``data/materials/{novel_id}/{job_id}/`` 目录的 11 个 MD 文件
6. 在 ``material_files`` 表登记每份 MD 的元信息

任务状态机：
    pending → chunking → extracting → aggregating → writing → done
    任意阶段出错 → failed
    用户主动取消 → cancelled
"""
from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

from core.config import (
    EXTRACTION_CHUNK_CHARS,
    EXTRACTION_MAX_BLOCKS,
    EXTRACTION_OVERLAP_CHARS,
    MATERIAL_STORAGE_DIR,
)
from core.db import db_session, get_connection
from schemas import (
    ExtractionBlockOut,
    ExtractionJobCreate,
    ExtractionJobOut,
    ExtractionJobSummary,
    MaterialFileOut,
    NovelOut,
    utcnow_iso,
)
from services.chunking import TextBlock, split_text_into_blocks
from services.extraction_prompts import (
    CHAR_MERGE_PROMPT,
    render_aggregate_prompts,
    render_per_block_prompt,
)
from services.llm import LLMError, chat_completion, chat_completion_json
from services.md_renderer import MATERIAL_LAYOUT, write_material_library
from services.novels import (
    ChapterOut,
    NovelInvalidFile,
    NovelNotFound,
    _read_text,
    get_novel,
    list_chapters,
)


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------
class ExtractionNotFound(LookupError):
    pass


class ExtractionJobConflict(RuntimeError):
    pass


class ExtractionJobInvalid(ValueError):
    pass


# ---------------------------------------------------------------------------
# 状态/进度辅助
# ---------------------------------------------------------------------------
JOB_STATUSES = (
    "pending",
    "chunking",
    "extracting",
    "aggregating",
    "writing",
    "done",
    "failed",
    "cancelled",
)


def _set_job_state(
    conn: sqlite3.Connection,
    job_id: int,
    *,
    status: str | None = None,
    progress: float | None = None,
    stage_label: str | None = None,
    total_blocks: int | None = None,
    done_blocks: int | None = None,
    error_message: str | None = None,
    material_root: str | None = None,
    finished_at: str | None = None,
) -> None:
    assignments: list[str] = []
    params: list[Any] = []
    if status is not None:
        assignments.append("status = ?")
        params.append(status)
    if progress is not None:
        assignments.append("progress = ?")
        params.append(progress)
    if stage_label is not None:
        assignments.append("stage_label = ?")
        params.append(stage_label)
    if total_blocks is not None:
        assignments.append("total_blocks = ?")
        params.append(total_blocks)
    if done_blocks is not None:
        assignments.append("done_blocks = ?")
        params.append(done_blocks)
    if error_message is not None:
        assignments.append("error_message = ?")
        params.append(error_message)
    if material_root is not None:
        assignments.append("material_root = ?")
        params.append(material_root)
    if finished_at is not None:
        assignments.append("finished_at = ?")
        params.append(finished_at)
    assignments.append("updated_at = ?")
    params.append(utcnow_iso())
    params.append(job_id)
    conn.execute(
        f"UPDATE extraction_jobs SET {', '.join(assignments)} WHERE id = ?",
        params,
    )


# ---------------------------------------------------------------------------
# 任务 CRUD
# ---------------------------------------------------------------------------
def create_job(payload: ExtractionJobCreate) -> ExtractionJobOut:
    novel = get_novel(payload.novel_id)
    now = utcnow_iso()
    chunk_chars = payload.chunk_chars or EXTRACTION_CHUNK_CHARS
    overlap_chars = payload.overlap_chars if payload.overlap_chars is not None else EXTRACTION_OVERLAP_CHARS
    max_blocks = payload.max_blocks or EXTRACTION_MAX_BLOCKS
    try:
        with db_session() as conn:
            cursor = conn.execute(
                """
                INSERT INTO extraction_jobs (
                    novel_id, model_id, job_name, chunk_chars, overlap_chars,
                    max_blocks, status, progress, stage_label,
                    total_blocks, done_blocks, error_message, material_root,
                    started_at, finished_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', 0, '', 0, 0, '', '', ?, '', ?, ?)
                """,
                (
                    novel.id,
                    payload.model_id,
                    payload.job_name or f"{novel.title}-提取",
                    chunk_chars,
                    overlap_chars,
                    max_blocks,
                    now,
                    now,
                    now,
                ),
            )
            job_id = cursor.lastrowid
    except sqlite3.IntegrityError as exc:
        raise ExtractionJobConflict(f"无法创建任务：{exc}") from exc
    return get_job(job_id)


def get_job(job_id: int) -> ExtractionJobOut:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM extraction_jobs WHERE id = ?", (job_id,)
        ).fetchone()
    if row is None:
        raise ExtractionNotFound(f"job {job_id} not found")
    return _row_to_job(row)


def list_jobs(novel_id: int | None = None, limit: int = 50) -> list[ExtractionJobSummary]:
    sql = "SELECT * FROM extraction_jobs"
    params: list[Any] = []
    if novel_id is not None:
        sql += " WHERE novel_id = ?"
        params.append(novel_id)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(limit, 200)))
    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_job_summary(r) for r in rows]


def cancel_job(job_id: int) -> ExtractionJobOut:
    with db_session() as conn:
        row = conn.execute(
            "SELECT status FROM extraction_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if row is None:
            raise ExtractionNotFound(f"job {job_id} not found")
        if row["status"] in {"done", "failed", "cancelled"}:
            raise ExtractionJobInvalid("任务已结束，无法取消")
        _set_job_state(
            conn,
            job_id,
            status="cancelled",
            stage_label="已取消",
            finished_at=utcnow_iso(),
        )
    return get_job(job_id)


def delete_job(job_id: int) -> None:
    with db_session() as conn:
        row = conn.execute(
            "SELECT status FROM extraction_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if row is None:
            raise ExtractionNotFound(f"job {job_id} not found")
        if row["status"] in {"extracting", "aggregating", "writing"}:
            raise ExtractionJobInvalid("任务进行中，请先取消再删除")
        conn.execute("DELETE FROM extraction_jobs WHERE id = ?", (job_id,))


def list_materials(novel_id: int, job_id: int | None = None) -> list[MaterialFileOut]:
    sql = "SELECT * FROM material_files WHERE novel_id = ?"
    params: list[Any] = [novel_id]
    if job_id is not None:
        sql += " AND job_id = ?"
        params.append(job_id)
    sql += " ORDER BY id ASC"
    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_material(r) for r in rows]


def read_material(novel_id: int, rel_path: str, job_id: int | None = None) -> str:
    """从磁盘读取素材文件内容。rel_path 形如 ``0_全局概览/核心梗概与主题.md``。"""
    root = _job_root(novel_id, job_id) if job_id else _novel_root(novel_id)
    if job_id is None:
        # 退回到该 novel_id 下最新的 job
        with get_connection() as conn:
            row = conn.execute(
                "SELECT m.job_id AS job_id, j.material_root AS material_root "
                "FROM material_files m "
                "LEFT JOIN extraction_jobs j ON j.id = m.job_id "
                "WHERE m.novel_id = ? AND m.rel_path = ? "
                "ORDER BY m.id DESC LIMIT 1",
                (novel_id, rel_path),
            ).fetchone()
        if row is None:
            raise ExtractionNotFound(f"素材 {rel_path} 不存在")
        if not row["material_root"]:
            raise ExtractionNotFound(f"素材 {rel_path} 所属任务尚未完成")
        root = Path(row["material_root"])
    target = (root / rel_path).resolve()
    root_resolved = root.resolve()
    if not str(target).startswith(str(root_resolved)):
        raise ExtractionJobInvalid("非法的素材路径")
    if not target.exists():
        raise ExtractionNotFound(f"素材文件不存在：{rel_path}")
    return target.read_text(encoding="utf-8")


def _resolve_material_root(novel_id: int, rel_path: str, job_id: int | None) -> tuple[Path, int]:
    """根据 novel_id/rel_path/job_id 解析出素材所在目录与所属 job_id。

    返回 ``(root_path, resolved_job_id)``。未找到时抛 ``ExtractionNotFound``。
    """
    if job_id is not None:
        return _job_root(novel_id, job_id), int(job_id)
    with get_connection() as conn:
        row = conn.execute(
            "SELECT m.job_id AS job_id, j.material_root AS material_root "
            "FROM material_files m "
            "LEFT JOIN extraction_jobs j ON j.id = m.job_id "
            "WHERE m.novel_id = ? AND m.rel_path = ? "
            "ORDER BY m.id DESC LIMIT 1",
            (novel_id, rel_path),
        ).fetchone()
    if row is None:
        raise ExtractionNotFound(f"素材 {rel_path} 不存在")
    if not row["material_root"]:
        raise ExtractionNotFound(f"素材 {rel_path} 所属任务尚未完成")
    return Path(row["material_root"]), int(row["job_id"])


def update_material(
    novel_id: int,
    rel_path: str,
    new_content: str,
    *,
    job_id: int | None = None,
) -> MaterialFileOut:
    """覆盖保存素材内容（同时更新 ``material_files`` 的 char_count）。"""
    root, resolved_job_id = _resolve_material_root(novel_id, rel_path, job_id)
    target = (root / rel_path).resolve()
    root_resolved = root.resolve()
    if not str(target).startswith(str(root_resolved)):
        raise ExtractionJobInvalid("非法的素材路径")
    if not target.exists():
        raise ExtractionNotFound(f"素材文件不存在：{rel_path}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(new_content, encoding="utf-8")
    char_count = len(new_content)
    now = utcnow_iso()
    with db_session() as conn:
        conn.execute(
            "UPDATE material_files SET char_count = ?, updated_at = ? "
            "WHERE novel_id = ? AND rel_path = ? AND job_id = ?",
            (char_count, now, novel_id, rel_path, resolved_job_id),
        )
    return _load_material_row(conn=None, novel_id=novel_id, rel_path=rel_path, job_id=resolved_job_id)


def _load_material_row(
    *, conn, novel_id: int, rel_path: str, job_id: int
) -> MaterialFileOut:
    """从数据库读取指定 (novel_id, rel_path, job_id) 的素材元信息。"""
    with get_connection() as c:
        row = c.execute(
            "SELECT * FROM material_files WHERE novel_id = ? AND rel_path = ? AND job_id = ?",
            (novel_id, rel_path, job_id),
        ).fetchone()
    if row is None:
        raise ExtractionNotFound(f"素材 {rel_path} 不存在")
    return _row_to_material(row)


# ---------------------------------------------------------------------------
# 工具：DB ↔ 内存模型
# ---------------------------------------------------------------------------
def _row_to_job(row: sqlite3.Row) -> ExtractionJobOut:
    blocks = list_blocks_for_job(row["id"])
    return ExtractionJobOut(
        id=row["id"],
        novel_id=row["novel_id"],
        model_id=row["model_id"],
        job_name=row["job_name"] or "",
        chunk_chars=row["chunk_chars"],
        overlap_chars=row["overlap_chars"],
        max_blocks=row["max_blocks"],
        status=row["status"],
        progress=row["progress"] or 0.0,
        stage_label=row["stage_label"] or "",
        total_blocks=row["total_blocks"] or 0,
        done_blocks=row["done_blocks"] or 0,
        error_message=row["error_message"] or "",
        material_root=row["material_root"] or "",
        started_at=row["started_at"] or "",
        finished_at=row["finished_at"] or "",
        created_at=row["created_at"] or "",
        updated_at=row["updated_at"] or "",
        blocks=blocks,
    )


def _row_to_job_summary(row: sqlite3.Row) -> ExtractionJobSummary:
    return ExtractionJobSummary(
        id=row["id"],
        novel_id=row["novel_id"],
        model_id=row["model_id"],
        job_name=row["job_name"] or "",
        status=row["status"],
        progress=row["progress"] or 0.0,
        stage_label=row["stage_label"] or "",
        total_blocks=row["total_blocks"] or 0,
        done_blocks=row["done_blocks"] or 0,
        error_message=row["error_message"] or "",
        material_root=row["material_root"] or "",
        started_at=row["started_at"] or "",
        finished_at=row["finished_at"] or "",
        created_at=row["created_at"] or "",
        updated_at=row["updated_at"] or "",
    )


def _row_to_block(row: sqlite3.Row) -> ExtractionBlockOut:
    return ExtractionBlockOut(
        id=row["id"],
        job_id=row["job_id"],
        block_index=row["block_index"],
        start_offset=row["start_offset"],
        end_offset=row["end_offset"],
        char_count=row["char_count"],
        chapter_range=row["chapter_range"] or "",
        status=row["status"],
        error_message=row["error_message"] or "",
        attempts=row["attempts"] or 0,
    )


def _row_to_material(row: sqlite3.Row) -> MaterialFileOut:
    return MaterialFileOut(
        id=row["id"],
        job_id=row["job_id"],
        novel_id=row["novel_id"],
        rel_path=row["rel_path"],
        category=row["category"] or "",
        title=row["title"] or "",
        phase=row["phase"],
        char_count=row["char_count"] or 0,
        front_matter=row["front_matter"] or "",
        created_at=row["created_at"] or "",
        updated_at=row["updated_at"] or "",
    )


def list_blocks_for_job(job_id: int) -> list[ExtractionBlockOut]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM extraction_blocks WHERE job_id = ? ORDER BY block_index ASC",
            (job_id,),
        ).fetchall()
    return [_row_to_block(r) for r in rows]


# ---------------------------------------------------------------------------
# 路径解析
# ---------------------------------------------------------------------------
def _novel_root(novel_id: int) -> Path:
    return Path(MATERIAL_STORAGE_DIR) / str(novel_id)


def _job_root(novel_id: int, job_id: int) -> Path:
    return _novel_root(novel_id) / f"job_{job_id}"


# ---------------------------------------------------------------------------
# 任务执行（同步入口）
# ---------------------------------------------------------------------------
def run_job(job_id: int) -> ExtractionJobOut:
    """同步执行任务。建议在 BackgroundTasks 中调用。"""
    try:
        job = get_job(job_id)
    except ExtractionNotFound:
        return None  # type: ignore[return-value]

    try:
        _run_job_inner(job_id, job)
    except Exception as exc:  # noqa: BLE001 - 任何异常都要落库
        import traceback as _tb
        _tb.print_exc()
        _fail_job(job_id, f"未捕获异常：{exc}")
    return get_job(job_id)


def _run_job_inner(job_id: int, job: ExtractionJobOut) -> None:
    novel = get_novel(job.novel_id)
    try:
        text = _read_text(novel)
    except NovelInvalidFile as exc:
        _fail_job(job_id, f"读取源文件失败：{exc}")
        return

    # 0) 标记为 chunking
    with db_session() as conn:
        _set_job_state(
            conn,
            job_id,
            status="chunking",
            stage_label="切分文本…",
            error_message="",
        )

    chapters = _safe_list_chapters_with_offsets(job.novel_id)
    blocks = split_text_into_blocks(
        text,
        chunk_chars=job.chunk_chars,
        overlap_chars=job.overlap_chars,
        chapters=chapters,
        max_blocks=job.max_blocks,
    )
    if not blocks:
        _fail_job(job_id, "未能切分出任何块，请检查文本内容")
        return

    # 1) 持久化分块
    now = utcnow_iso()
    with db_session() as conn:
        conn.execute("DELETE FROM extraction_blocks WHERE job_id = ?", (job_id,))
        conn.executemany(
            """
            INSERT INTO extraction_blocks (
                job_id, block_index, start_offset, end_offset, char_count,
                chapter_range, status, result_json, error_message, attempts,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'pending', '', '', 0, ?, ?)
            """,
            [
                (
                    job_id,
                    b.index,
                    b.start_offset,
                    b.end_offset,
                    b.char_count,
                    b.chapter_range,
                    now,
                    now,
                )
                for b in blocks
            ],
        )
        _set_job_state(
            conn,
            job_id,
            status="extracting",
            stage_label="抽取分块…",
            total_blocks=len(blocks),
            done_blocks=0,
            progress=0.05,
        )

    # 2) 第一轮：逐块抽取
    per_block_results: list[dict[str, Any]] = []
    for block_index, block in enumerate(blocks):
        if _is_cancelled(job_id):
            return get_job(job_id)
        result = _extract_one_block(novel, block, job.model_id)
        per_block_results.append(result)
        done = block_index + 1
        progress = 0.05 + 0.55 * (done / max(1, len(blocks)))
        with db_session() as conn:
            conn.execute(
                "UPDATE extraction_blocks SET status=?, result_json=?, attempts=?, "
                "error_message=?, updated_at=? "
                "WHERE job_id=? AND block_index=?",
                (
                    "done",
                    json.dumps(result, ensure_ascii=False),
                    1,
                    "",
                    utcnow_iso(),
                    job_id,
                    block_index,
                ),
            )
            _set_job_state(
                conn,
                job_id,
                status="extracting",
                stage_label=f"抽取 {done}/{len(blocks)}",
                done_blocks=done,
                progress=progress,
            )

    if _is_cancelled(job_id):
        return get_job(job_id)

    # 3) 第二轮：聚合
    with db_session() as conn:
        _set_job_state(
            conn,
            job_id,
            status="aggregating",
            stage_label="聚合阶段…",
            progress=0.65,
        )
    aggregates = _run_aggregates(novel, per_block_results, job.model_id)
    main_character, supporting = _merge_characters(novel, per_block_results, job.model_id)
    aggregates["main_character"] = main_character
    aggregates["supporting_characters"] = supporting

    if _is_cancelled(job_id):
        return get_job(job_id)

    # 4) 写入 MD
    with db_session() as conn:
        _set_job_state(
            conn,
            job_id,
            status="writing",
            stage_label="渲染素材…",
            progress=0.85,
        )

    root = _job_root(novel.id, job_id)
    written = write_material_library(
        root,
        novel_id=novel.id,
        job_id=job_id,
        job_name=job.job_name,
        aggregates=aggregates,
        per_block=per_block_results,
    )

    with db_session() as conn:
        conn.execute("DELETE FROM material_files WHERE job_id = ?", (job_id,))
        now = utcnow_iso()
        for rel, category, key, char_count in written:
            title = rel.split("/")[-1].replace(".md", "")
            conn.execute(
                """
                INSERT INTO material_files (
                    job_id, novel_id, rel_path, category, title, phase,
                    char_count, front_matter, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    novel.id,
                    rel,
                    category,
                    title,
                    "final",
                    char_count,
                    f"category={category};key={key}",
                    now,
                    now,
                ),
            )
        _set_job_state(
            conn,
            job_id,
            status="done",
            stage_label="完成",
            progress=1.0,
            material_root=str(root),
            finished_at=utcnow_iso(),
            error_message="",
        )
    return get_job(job_id)


def _fail_job(job_id: int, message: str) -> ExtractionJobOut:
    with db_session() as conn:
        _set_job_state(
            conn,
            job_id,
            status="failed",
            stage_label="失败",
            error_message=message,
            finished_at=utcnow_iso(),
        )
    return get_job(job_id)


def _is_cancelled(job_id: int) -> bool:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT status FROM extraction_jobs WHERE id = ?", (job_id,)
        ).fetchone()
    return bool(row and row["status"] == "cancelled")


# ---------------------------------------------------------------------------
# 内部：分块抽取
# ---------------------------------------------------------------------------
def _extract_one_block(
    novel: NovelOut, block: TextBlock, model_id: int | None
) -> dict[str, Any]:
    messages = render_per_block_prompt(
        title=novel.title,
        chapter_range=block.chapter_range,
        char_count=block.char_count,
        chunk_text=block.text,
    )
    try:
        data = chat_completion_json(messages, model_id=model_id, temperature=0.3)
    except (LLMError, json.JSONDecodeError) as exc:
        # 失败时仍然写入一个最小可用结果，便于聚合阶段不致全空
        return {
            "block_index": block.index,
            "chapter_range": block.chapter_range,
            "summary": f"（抽取失败：{exc}）",
            "new_characters": [],
            "key_events": [],
            "world_building": [],
            "highlight_scenes": [],
            "language_samples": [],
            "_error": str(exc),
        }

    if not isinstance(data, dict):
        data = {"summary": str(data)}
    data.setdefault("summary", "")
    data.setdefault("new_characters", [])
    data.setdefault("key_events", [])
    data.setdefault("world_building", [])
    data.setdefault("highlight_scenes", [])
    data.setdefault("language_samples", [])
    data["block_index"] = block.index
    data["chapter_range"] = block.chapter_range

    # 抽取分块级伏笔
    fores = []
    for ev in data["key_events"] or []:
        if isinstance(ev, dict) and ev.get("foreshadowing"):
            fores.append(
                {
                    "block": block.index,
                    "summary": ev.get("foreshadowing"),
                    "planted_at": ev.get("event"),
                }
            )
    data["foreshadowing"] = fores
    return data


# ---------------------------------------------------------------------------
# 内部：聚合
# ---------------------------------------------------------------------------
def _run_aggregates(
    novel: NovelOut,
    per_block: list[dict[str, Any]],
    model_id: int | None,
) -> dict[str, Any]:
    messages = render_aggregate_prompts(per_block)
    aggregates: dict[str, Any] = {}
    for key, msgs in messages.items():
        # 同步替换 title 占位
        msgs = _retitle(msgs, novel.title)
        try:
            data = chat_completion_json(msgs, model_id=model_id, temperature=0.3)
        except (LLMError, json.JSONDecodeError) as exc:
            data = {"_error": str(exc)}
        if not isinstance(data, dict):
            data = {"_raw": str(data)}
        aggregates[key] = data
    return aggregates


def _retitle(messages: list[dict[str, str]], title: str) -> list[dict[str, str]]:
    fixed: list[dict[str, str]] = []
    for m in messages:
        content = m.get("content", "")
        content = content.replace("《未命名》", f"《{title}》")
        content = content.replace("《{title}》", f"《{title}》")
        fixed.append({**m, "content": content})
    return fixed


# ---------------------------------------------------------------------------
# 内部：角色合并
# ---------------------------------------------------------------------------
def _merge_characters(
    novel: NovelOut,
    per_block: list[dict[str, Any]],
    model_id: int | None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for blk in per_block:
        for ch in blk.get("new_characters") or []:
            if not isinstance(ch, dict):
                continue
            name = (ch.get("name") or "").strip()
            if not name:
                continue
            grouped[name].append(ch)

    merged: list[dict[str, Any]] = []
    for name, items in grouped.items():
        if len(items) == 1:
            payload = items[0]
        else:
            try:
                messages = [
                    {
                        "role": "system",
                        "content": (
                            "你是一名严谨的小说档案员。请将同一角色在不同分块中的记录合并为"
                            "一份 JSON，去重并保留最具体的信息。不要编造原文未提供的内容。"
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"小说：《{novel.title}》\n角色：{name}\n"
                            f"分块记录（JSON 数组）：\n"
                            f"{json.dumps(items, ensure_ascii=False, indent=2)}\n\n"
                            "请严格输出 JSON，字段：name, role(主角|重要配角|反派|群像), "
                            "identity, tags, desire, fear, arc_summary, appearance_chapters。"
                        ),
                    },
                ]
                payload = chat_completion_json(messages, model_id=model_id)
            except (LLMError, json.JSONDecodeError):
                payload = items[0]
        if not isinstance(payload, dict):
            payload = {"name": name, "identity": str(payload)}
        payload.setdefault("name", name)
        merged.append(payload)

    if not merged:
        return {}, []

    # 主角 = 与主角关系/欲望最显著，或 relation_to_mc 含特定关键字
    def _score(item: dict[str, Any]) -> int:
        rel = (item.get("relation_to_mc") or item.get("relation") or "").strip()
        return len(rel)

    merged.sort(key=_score, reverse=True)
    main_char = merged[0]
    main_char.setdefault("role", "主角")
    supporting = []
    for item in merged[1:]:
        item.setdefault("role", "重要配角")
        supporting.append(item)
    return main_char, supporting


# ---------------------------------------------------------------------------
# 内部：获取章节
# ---------------------------------------------------------------------------
def _safe_list_chapters(novel_id: int) -> list[ChapterOut]:
    try:
        return list_chapters(novel_id)
    except NovelNotFound:
        return []


def _safe_list_chapters_with_offsets(novel_id: int) -> list["ChapterSpan"]:
    """返回含 start_offset / end_offset 的章节 span 列表。"""
    from services.chunking import ChapterSpan
    from core.db import get_connection

    with get_connection() as conn:
        rows = conn.execute(
            "SELECT order_index, title, start_offset, end_offset "
            "FROM novel_chapters WHERE novel_id = ? ORDER BY order_index ASC",
            (novel_id,),
        ).fetchall()
    return [
        ChapterSpan(
            order_index=r["order_index"],
            title=r["title"] or "",
            start_offset=r["start_offset"] or 0,
            end_offset=r["end_offset"] or 0,
        )
        for r in rows
    ]


__all__ = (
    "ExtractionNotFound",
    "ExtractionJobConflict",
    "ExtractionJobInvalid",
    "create_job",
    "get_job",
    "list_jobs",
    "cancel_job",
    "delete_job",
    "list_materials",
    "read_material",
    "run_job",
    "list_blocks_for_job",
)
