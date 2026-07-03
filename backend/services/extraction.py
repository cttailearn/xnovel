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
    EXTRACTION_CONCURRENCY,
    EXTRACTION_MAX_BLOCKS,
    EXTRACTION_OVERLAP_CHARS,
    EXTRACTION_RESUME_ENABLED,
    MATERIAL_STORAGE_DIR,
)
from core.db import db_session, get_connection
from core.id_types import (
    make_block,
    make_job,
    make_material,
    make_model,
    make_novel,
    parse_model,
    parse_novel,
)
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
    # 同步推送到 SSE 订阅者（进程内）
    _publish_progress(conn, job_id)


def _publish_progress(conn: sqlite3.Connection, job_id: int) -> None:
    """从当前数据库读取最新状态，发送到进度总线。"""
    try:
        row = conn.execute(
            "SELECT id, status, progress, stage_label, total_blocks, "
            "done_blocks, error_message, material_root, finished_at, updated_at "
            "FROM extraction_jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
    except sqlite3.OperationalError:
        return
    if row is None:
        return
    _PROGRESS_BUS.publish(
        job_id,
        {
            "id": make_job(row["id"]),
            "status": row["status"],
            "progress": row["progress"] or 0.0,
            "stage_label": row["stage_label"] or "",
            "total_blocks": row["total_blocks"] or 0,
            "done_blocks": row["done_blocks"] or 0,
            "error_message": row["error_message"] or "",
            "material_root": row["material_root"] or "",
            "finished_at": row["finished_at"] or "",
            "updated_at": row["updated_at"] or "",
        },
    )


# ---------------------------------------------------------------------------
# 任务 CRUD
# ---------------------------------------------------------------------------
def create_job(payload: ExtractionJobCreate) -> ExtractionJobOut:
    novel = get_novel(parse_novel(payload.novel_id))
    now = utcnow_iso()
    chunk_chars = payload.chunk_chars or EXTRACTION_CHUNK_CHARS
    overlap_chars = payload.overlap_chars if payload.overlap_chars is not None else EXTRACTION_OVERLAP_CHARS
    max_blocks = payload.max_blocks or EXTRACTION_MAX_BLOCKS
    model_internal_id = parse_model(payload.model_id) if payload.model_id else None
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
                    parse_novel(novel.id),
                    model_internal_id,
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
        id=make_job(row["id"]),
        novel_id=make_novel(row["novel_id"]),
        model_id=make_model(row["model_id"]) if row["model_id"] else None,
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
        id=make_job(row["id"]),
        novel_id=make_novel(row["novel_id"]),
        model_id=make_model(row["model_id"]) if row["model_id"] else None,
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
        id=make_block(row["id"]),
        job_id=make_job(row["job_id"]),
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
    raw = row["front_matter"] or ""
    meta = _parse_front_matter(raw)
    return MaterialFileOut(
        id=make_material(row["id"]),
        job_id=make_job(row["job_id"]),
        novel_id=make_novel(row["novel_id"]),
        rel_path=row["rel_path"],
        category=row["category"] or "",
        title=row["title"] or "",
        phase=row["phase"],
        char_count=row["char_count"] or 0,
        front_matter=raw,
        front_matter_meta=meta,
        created_at=row["created_at"] or "",
        updated_at=row["updated_at"] or "",
    )


def _parse_front_matter(raw: str) -> dict[str, Any]:
    """解析 front_matter：JSON 优先，回退老格式 ``key=value;key=value``。"""
    raw = (raw or "").strip()
    if not raw:
        return {}
    # 尝试 JSON
    if raw.startswith("{"):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            pass
    # 兼容老格式 "category=xxx;key=yyy"
    out: dict[str, Any] = {}
    for piece in raw.split(";"):
        if "=" in piece:
            k, v = piece.split("=", 1)
            out[k.strip()] = v.strip()
    return out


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
def _novel_root(novel_id) -> Path:
    """按小说内部主键计算素材库根目录。``novel_id`` 接受 ``int`` 或 public_id 字符串。"""
    if isinstance(novel_id, str):
        novel_id = parse_novel(novel_id)
    return Path(MATERIAL_STORAGE_DIR) / str(novel_id)


def _job_root(novel_id, job_id: int) -> Path:
    if isinstance(novel_id, str):
        novel_id = parse_novel(novel_id)
    return _novel_root(novel_id) / f"job_{job_id}"


# ---------------------------------------------------------------------------
# 任务执行（同步入口）
# ---------------------------------------------------------------------------
def run_job(job_id: int) -> ExtractionJobOut:
    """同步执行任务。建议在 BackgroundTasks 中调用。

    实现策略：在独立的 daemon 线程里执行 ``_run_job_inner``，避免长时间
    占用 FastAPI worker 线程，让 ``/health`` 等接口可以并发响应。
    调用方无需关心线程——本函数会立即返回，任务在后台推进。
    """
    import threading

    def _runner() -> None:
        try:
            job = get_job(job_id)
        except ExtractionNotFound:
            return
        try:
            _run_job_inner(job_id, job)
        except Exception as exc:  # noqa: BLE001 - 任何异常都要落库
            import traceback as _tb
            _tb.print_exc()
            # 直接展示异常信息（已包含类型 + msg），不要再包一层「未捕获异常：」前缀
            _fail_job(job_id, f"{type(exc).__name__}: {exc}")

    threading.Thread(target=_runner, daemon=True, name=f"ext-job-{job_id}").start()
    return get_job(job_id)


# ---------------------------------------------------------------------------
# 进度发布（用于 SSE 实时推送）
# ---------------------------------------------------------------------------
class JobProgressBus:
    """按 job_id 维护一组订阅者（同步队列），用于 SSE 实时推送进度。

    特点：
    - 极简实现：每个订阅者持有一个 ``queue.Queue``；
    - 后台任务每写一次状态，会 ``publish`` 给所有订阅者；
    - 订阅者退出（生成器关闭）时自动从订阅集中移除，避免内存泄漏；
    - 进程内有效（不跨进程），单实例部署够用；多 worker 部署需改用 Redis。
    """

    def __init__(self) -> None:
        self._subs: dict[int, set["queue.Queue[str]"]] = {}
        # 缓存最后一次状态，新订阅者能立即拿到（replay）
        self._last: dict[int, dict] = {}

    def subscribe(self, job_id: int) -> "queue.Queue[str]":
        import queue

        q: "queue.Queue[str]" = queue.Queue(maxsize=64)
        with _BUS_LOCK:
            self._subs.setdefault(job_id, set()).add(q)
            last = self._last.get(job_id)
        if last is not None:
            q.put(_format_sse(last))
        return q

    def unsubscribe(self, job_id: int, q: "queue.Queue[str]") -> None:
        with _BUS_LOCK:
            subs = self._subs.get(job_id)
            if subs is not None:
                subs.discard(q)
                if not subs:
                    self._subs.pop(job_id, None)

    def publish(self, job_id: int, snapshot: dict) -> None:
        import json as _json

        with _BUS_LOCK:
            self._last[job_id] = snapshot
            subs = list(self._subs.get(job_id, ()))
        if not subs:
            return
        payload = _format_sse(snapshot)
        for q in subs:
            try:
                q.put_nowait(payload)
            except Exception:  # noqa: BLE001 - 队列满时丢弃最旧
                try:
                    q.get_nowait()
                except Exception:
                    pass
                try:
                    q.put_nowait(payload)
                except Exception:
                    pass

    def get_snapshot(self, job_id: int) -> dict | None:
        with _BUS_LOCK:
            return self._last.get(job_id)


import queue  # noqa: E402
import threading as _threading  # noqa: E402

_BUS_LOCK = _threading.RLock()
_PROGRESS_BUS = JobProgressBus()


def _format_sse(snapshot: dict) -> str:
    """把进度快照序列化为 SSE 文本帧。"""
    import json as _json

    return f"event: progress\ndata: {_json.dumps(snapshot, ensure_ascii=False)}\n\n"


def _run_job_inner(job_id: int, job: ExtractionJobOut) -> None:
    novel = get_novel(parse_novel(job.novel_id))
    novel_internal = parse_novel(job.novel_id)
    model_internal = parse_model(job.model_id) if job.model_id else None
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

    chapters = _safe_list_chapters_with_offsets(parse_novel(job.novel_id))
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

    # 1) 持久化分块（如果开启续跑，已 done 的分块保留 result_json）
    now = utcnow_iso()
    with db_session() as conn:
        if not EXTRACTION_RESUME_ENABLED:
            conn.execute("DELETE FROM extraction_blocks WHERE job_id = ?", (job_id,))
        # 已有分块：UPDATE start/end/charcount；没有：INSERT pending
        for b in blocks:
            existing = conn.execute(
                "SELECT id, status, result_json FROM extraction_blocks "
                "WHERE job_id = ? AND block_index = ?",
                (job_id, b.index),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO extraction_blocks (
                        job_id, block_index, start_offset, end_offset, char_count,
                        chapter_range, status, result_json, error_message, attempts,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'pending', '', '', 0, ?, ?)
                    """,
                    (
                        job_id,
                        b.index,
                        b.start_offset,
                        b.end_offset,
                        b.char_count,
                        b.chapter_range,
                        now,
                        now,
                    ),
                )
            else:
                conn.execute(
                    "UPDATE extraction_blocks SET start_offset=?, end_offset=?, "
                    "char_count=?, chapter_range=?, updated_at=? "
                    "WHERE id = ?",
                    (
                        b.start_offset,
                        b.end_offset,
                        b.char_count,
                        b.chapter_range,
                        now,
                        existing["id"],
                    ),
                )
        # 计算已有多少 done 块（用于断点续跑）
        done_count_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM extraction_blocks "
            "WHERE job_id = ? AND status = 'done'",
            (job_id,),
        ).fetchone()
        initial_done = int(done_count_row["cnt"] or 0)
        _set_job_state(
            conn,
            job_id,
            status="extracting",
            stage_label=(
                f"抽取分块（已续跑 {initial_done} 块）…"
                if initial_done
                else "抽取分块…"
            ),
            total_blocks=len(blocks),
            done_blocks=initial_done,
            progress=0.05 + 0.55 * (initial_done / max(1, len(blocks))),
        )

    # 2) 第一轮：并发抽取（已 done 的分块会作为 checkpoint 跳过）
    import asyncio
    import concurrent.futures

    per_block_results: list[dict[str, Any] | None] = [None] * len(blocks)

    def _load_existing(index: int) -> dict[str, Any] | None:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT status, result_json FROM extraction_blocks "
                "WHERE job_id = ? AND block_index = ?",
                (job_id, index),
            ).fetchone()
        if not row or row["status"] != "done" or not row["result_json"]:
            return None
        try:
            return json.loads(row["result_json"])
        except json.JSONDecodeError:
            return None

    def _extract_sync(idx: int, block) -> tuple[dict[str, Any], bool]:
        """单块抽取（在线程池里跑）。

        返回 ``(result, from_checkpoint)``：from_checkpoint 为 True 表示
        本次直接复用了数据库里已有的 result_json，不需要再写一次。
        """
        if EXTRACTION_RESUME_ENABLED:
            existing = _load_existing(idx)
            if existing is not None:
                return existing, True
        return _extract_one_block(novel, block, job.model_id), False

    async def _run_all_async() -> None:
        sem = asyncio.Semaphore(EXTRACTION_CONCURRENCY)
        loop = asyncio.get_running_loop()
        completed = 0

        async def _one(idx: int, block) -> None:
            nonlocal completed
            async with sem:
                if _is_cancelled(job_id):
                    return
                result, from_checkpoint = await loop.run_in_executor(
                    None, _extract_sync, idx, block
                )
                if _is_cancelled(job_id):
                    return
                per_block_results[idx] = result
                completed += 1
                err_msg = (
                    result.get("_error", "") if isinstance(result, dict) else ""
                )
                block_status = "done" if not err_msg else "failed"
                if not from_checkpoint:
                    with db_session() as conn:
                        conn.execute(
                            "UPDATE extraction_blocks SET status=?, result_json=?, "
                            "attempts=attempts+1, error_message=?, updated_at=? "
                            "WHERE job_id=? AND block_index=?",
                            (
                                block_status,
                                json.dumps(result, ensure_ascii=False),
                                err_msg,
                                utcnow_iso(),
                                job_id,
                                idx,
                            ),
                        )
                done_now = initial_done + completed
                progress = 0.05 + 0.55 * (done_now / max(1, len(blocks)))
                with db_session() as conn:
                    _set_job_state(
                        conn,
                        job_id,
                        status="extracting",
                        stage_label=f"抽取 {done_now}/{len(blocks)}",
                        done_blocks=done_now,
                        progress=progress,
                    )

        await asyncio.gather(*(_one(i, b) for i, b in enumerate(blocks)))

    def _run_all_threadpool() -> None:
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=EXTRACTION_CONCURRENCY
        ) as ex:
            futures = {
                ex.submit(_extract_sync, i, b): i for i, b in enumerate(blocks)
            }
            done_count = 0
            for fut in concurrent.futures.as_completed(futures):
                if _is_cancelled(job_id):
                    break
                idx = futures[fut]
                result, from_checkpoint = fut.result()
                per_block_results[idx] = result
                done_count += 1
                if not from_checkpoint:
                    err_msg = (
                        result.get("_error", "") if isinstance(result, dict) else ""
                    )
                    block_status = "done" if not err_msg else "failed"
                    with db_session() as conn:
                        conn.execute(
                            "UPDATE extraction_blocks SET status=?, result_json=?, "
                            "attempts=attempts+1, error_message=?, updated_at=? "
                            "WHERE job_id=? AND block_index=?",
                            (
                                block_status,
                                json.dumps(result, ensure_ascii=False),
                                err_msg,
                                utcnow_iso(),
                                job_id,
                                idx,
                            ),
                        )
                done_now = initial_done + done_count
                with db_session() as conn:
                    _set_job_state(
                        conn,
                        job_id,
                        status="extracting",
                        stage_label=f"抽取 {done_now}/{len(blocks)}",
                        done_blocks=done_now,
                        progress=0.05
                        + 0.55 * (done_now / max(1, len(blocks))),
                    )

    # FastAPI 的 sync BackgroundTask 会跑在 threadpool 里（独立线程，没有事件循环）
    # 但如果调用方是 async 上下文（已存在事件循环），asyncio.run() 会抛 RuntimeError，
    # 此时退化为纯线程池模式。
    try:
        asyncio.run(_run_all_async())
    except RuntimeError:
        _run_all_threadpool()

    if _is_cancelled(job_id):
        return get_job(job_id)

    # 过滤：失败的 block 仍占位（聚合阶段会用 _error 字段识别）
    per_block_results = [r for r in per_block_results if r is not None]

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
    aggregates = _run_aggregates(novel, per_block_results, model_internal)
    main_character, supporting = _merge_characters(novel, per_block_results, model_internal)
    aggregates["main_character"] = main_character
    aggregates["supporting_characters"] = supporting

    if _is_cancelled(job_id):
        return get_job(job_id)

    # 3.5) 把聚合结果同步到 project_artifacts —— 让 oh-story 的项目级
    #     "设定/大纲/追踪" 文件体系自动从提取流水线获得增量数据
    try:
        _sync_aggregates_to_project_artifacts(novel_internal, aggregates)
    except Exception as exc:  # noqa: BLE001 - 不影响主流程
        # 仅记录到日志，不让写库失败导致整个 job 失败
        import logging as _logging
        _logging.getLogger("extraction").warning(
            "project_artifacts 同步失败: %s", exc
        )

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
            # front_matter 改用 JSON 序列化（便于按字段检索）
            front_matter_json = json.dumps(
                {"category": category, "key": key}, ensure_ascii=False
            )
            conn.execute(
                """
                INSERT INTO material_files (
                    job_id, novel_id, rel_path, category, title, phase,
                    char_count, front_matter, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    novel_internal,
                    rel,
                    category,
                    title,
                    "final",
                    char_count,
                    front_matter_json,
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
    """对分块结果做二次聚合。

    注意：``render_aggregate_prompts`` 内部需要根据分块结果推断主角名作为种子
    信息（某些聚合 prompt 会把「主角档案」嵌入），同时也需要用真实书名。
    之前由 ``_retitle`` 二次替换「《未命名》」/「《{title}》」是脆弱的兜底。
    现在直接传入 ``novel.title``，让模板以真实书名渲染。
    """
    messages = render_aggregate_prompts(per_block, novel_title=novel.title)
    aggregates: dict[str, Any] = {}
    for key, msgs in messages.items():
        try:
            data = chat_completion_json(msgs, model_id=model_id, temperature=0.3)
        except (LLMError, json.JSONDecodeError) as exc:
            data = {"_error": str(exc)}
        if not isinstance(data, dict):
            data = {"_raw": str(data)}
        aggregates[key] = data
    return aggregates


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
# 内部：把聚合结果同步到 project_artifacts
# ---------------------------------------------------------------------------
# oh-story 项目文件体系：设定/题材/世界观/角色/关系, 大纲/节拍/主线, 追踪/伏笔/时间线
# - source 全部为 ``ai_generated``，自动 version+1
# - 如果用户已有同路径 manual 文件，**不覆盖**（manual 优先级更高）
_ARTIFACT_MAP: list[tuple[str, str, str, str]] = [
    # (aggregate key, rel_path, kind, title)
    ("overview", "大纲/总览.md", "outline", "全书总览"),
    ("beat_sheet", "大纲/节拍表.md", "outline", "叙事节拍"),
    ("protagonist_arc", "大纲/主角弧光.md", "outline", "主角弧光"),
    ("worldbuilding", "设定/世界观.md", "setting", "世界观"),
    ("relations", "设定/关系.md", "setting", "人物关系"),
    ("foreshadowing", "追踪/伏笔.md", "tracking", "伏笔与回收"),
    ("technique", "追踪/技法库.md", "analysis", "语言技法"),
]


def _format_aggregate_md(title: str, data: Any) -> str:
    """把聚合 JSON 转成可读 Markdown。"""
    if not data:
        return f"# {title}\n\n> 数据为空\n"
    if isinstance(data, dict) and data.get("_error"):
        return f"# {title}\n\n> 抽取失败：{data.get('_error')}\n"
    lines = [f"# {title}\n"]
    if isinstance(data, dict):
        skip = {"_error", "_raw"}
        for k, v in data.items():
            if k in skip:
                continue
            lines.append(f"## {k}\n")
            if isinstance(v, (dict, list)):
                lines.append("```json")
                lines.append(json.dumps(v, ensure_ascii=False, indent=2))
                lines.append("```\n")
            else:
                lines.append(str(v) + "\n")
    else:
        # list / 标量
        lines.append("```json")
        lines.append(json.dumps(data, ensure_ascii=False, indent=2))
        lines.append("```\n")
    return "\n".join(lines)


def _format_character_md(role: str, ch: dict[str, Any]) -> str:
    lines = [f"# {ch.get('name', '未命名')}\n", f"> 角色定位：{role}\n"]
    for k, v in ch.items():
        if k in {"name"} or v in (None, "", [], {}):
            continue
        lines.append(f"## {k}\n")
        if isinstance(v, (dict, list)):
            lines.append("```json")
            lines.append(json.dumps(v, ensure_ascii=False, indent=2))
            lines.append("```\n")
        else:
            lines.append(str(v) + "\n")
    return "\n".join(lines)


def _sync_aggregates_to_project_artifacts(
    novel_id: int,
    aggregates: dict[str, Any],
) -> int:
    """把聚合结果写入 project_artifacts。如果已存在 manual 文件则跳过。"""
    from services.story_artifacts import get_artifact, upsert_artifact
    from schemas import ProjectArtifactCreate

    count = 0
    for key, rel, kind, title in _ARTIFACT_MAP:
        data = aggregates.get(key)
        if not data:
            continue
        # 跳过已有 manual 文件，避免覆盖用户手写内容
        try:
            existing = get_artifact(novel_id, rel)
            if existing.source == "manual":
                continue
        except Exception:
            existing = None
        upsert_artifact(
            novel_id,
            ProjectArtifactCreate(
                rel_path=rel,
                kind=kind,
                title=title,
                content=_format_aggregate_md(title, data),
                source="ai_generated",
            ),
        )
        count += 1

    # 主角 → 设定/角色/主角.md
    mc = aggregates.get("main_character")
    if isinstance(mc, dict) and mc.get("name"):
        rel = "设定/角色/主角.md"
        try:
            existing = get_artifact(novel_id, rel)
            if existing.source == "manual":
                pass
            else:
                upsert_artifact(
                    novel_id,
                    ProjectArtifactCreate(
                        rel_path=rel,
                        kind="setting",
                        title=str(mc.get("name", "主角")),
                        content=_format_character_md("主角", mc),
                        source="ai_generated",
                    ),
                )
                count += 1
        except Exception:
            upsert_artifact(
                novel_id,
                ProjectArtifactCreate(
                    rel_path=rel,
                    kind="setting",
                    title=str(mc.get("name", "主角")),
                    content=_format_character_md("主角", mc),
                    source="ai_generated",
                ),
            )
            count += 1

    # 配角 → 设定/角色/配角.md （合并）
    supporting = aggregates.get("supporting_characters") or []
    if supporting:
        rel = "设定/角色/配角.md"
        try:
            existing = get_artifact(novel_id, rel)
            if existing.source != "manual":
                parts = [f"# 配角档案（共 {len(supporting)} 人）\n"]
                for ch in supporting:
                    if not isinstance(ch, dict):
                        continue
                    parts.append("---\n")
                    parts.append(_format_character_md(ch.get("role", "重要配角"), ch))
                upsert_artifact(
                    novel_id,
                    ProjectArtifactCreate(
                        rel_path=rel,
                        kind="setting",
                        title="配角档案",
                        content="\n".join(parts),
                        source="ai_generated",
                    ),
                )
                count += 1
        except Exception:
            pass
    return count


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
