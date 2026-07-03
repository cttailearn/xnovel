"""AI 章节生成编排器：从零或续写一本小说的端到端编排。

设计：
- 状态机：pending → outlining → writing → extracting → done
                                          ↘ failed / cancelled
- 每个生成任务对应 ``chapter_generations`` 一行；每章对应
  ``chapter_generation_chapters`` 一行，存储原始正文与结构化摘要。
- LLM 调用统一走 ``services.skills`` 中内置的 ``story_outline`` /
  ``chapter_writer`` 内部 Skill：把「带占位符的 prompt 模板」与「结构化
  输入」分离，便于将来通过共享素材库做一致性增强。
- 写盘：通过 ``services.novels.save_chapter_content`` 把正文写回小说文件，
  自动触发 ``offset`` 顺移；写完后再异步把该章对应的结构化摘要合并到
  最近一次素材库的指定文件（角色卡 / 伏笔账本 / 分卷摘要）。

注意：
- 生成过程按章串行执行（避免超出 LLM 限流 + 上下文漂移），但每章内部
  只做 1~2 次 LLM 调用（生成 + 可选的结构化总结），整体成本可控。
- 出错时整条任务停在 failed 状态，已写入的章节保留在小说文件中（用户
  可继续手动编辑），不会回滚。
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from typing import Any, Iterable

from core.config import MATERIAL_STORAGE_DIR
from core.db import db_session, get_connection
from core.id_types import (
    make_chapter,
    make_generation,
    make_novel,
    parse_model,
    parse_novel,
)
from schemas import (
    ChapterGenerationCreate,
    GenerationChapterOut,
    GenerationOut,
    GenerationSummary,
    NovelCreationRequest,
    utcnow_iso,
)
from services import novels as novel_service
from services.llm import LLMError, chat_completion, chat_completion_json
from services.skills import (
    INTERNAL_SKILLS,
    SKILL_CHAPTER_WRITER,
    SKILL_STORY_OUTLINE,
)


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------
class GenerationNotFound(LookupError):
    pass


class GenerationConflict(RuntimeError):
    pass


class GenerationInvalidInput(ValueError):
    pass


# ---------------------------------------------------------------------------
# 行级 helper
# ---------------------------------------------------------------------------
_GEN_COLUMNS = (
    "id",
    "novel_id",
    "model_id",
    "title",
    "total_chapters",
    "target_word_count",
    "style_hint",
    "status",
    "current_chapter",
    "progress",
    "stage_label",
    "outline_json",
    "error_message",
    "elapsed_ms",
    "started_at",
    "finished_at",
    "created_at",
    "updated_at",
)
_GEN_COLUMNS_SQL = ", ".join(_GEN_COLUMNS)

_CHAP_COLUMNS = (
    "id",
    "generation_id",
    "novel_id",
    "chapter_id",
    "order_index",
    "title",
    "target_word_count",
    "status",
    "content",
    "structured_json",
    "error_message",
    "elapsed_ms",
    "started_at",
    "finished_at",
    "created_at",
    "updated_at",
)
_CHAP_COLUMNS_SQL = ", ".join(_CHAP_COLUMNS)


def _row_to_generation(row: sqlite3.Row) -> GenerationOut:
    return GenerationOut(
        id=make_generation(row["id"]),
        novel_id=make_novel(row["novel_id"]),
        model_id=make_model(row["model_id"]) if row["model_id"] else None,
        title=row["title"] or "",
        total_chapters=row["total_chapters"] or 0,
        target_word_count=row["target_word_count"] or 2000,
        style_hint=row["style_hint"] or "",
        status=row["status"],
        current_chapter=row["current_chapter"] or 0,
        progress=row["progress"] or 0.0,
        stage_label=row["stage_label"] or "",
        outline_json=row["outline_json"] or "",
        error_message=row["error_message"] or "",
        elapsed_ms=row["elapsed_ms"] or 0,
        started_at=row["started_at"] or "",
        finished_at=row["finished_at"] or "",
        created_at=row["created_at"] or "",
        updated_at=row["updated_at"] or "",
        chapters=[],
    )


def _row_to_generation_summary(row: sqlite3.Row) -> GenerationSummary:
    return GenerationSummary(
        id=make_generation(row["id"]),
        novel_id=make_novel(row["novel_id"]),
        model_id=make_model(row["model_id"]) if row["model_id"] else None,
        title=row["title"] or "",
        total_chapters=row["total_chapters"] or 0,
        status=row["status"],
        current_chapter=row["current_chapter"] or 0,
        progress=row["progress"] or 0.0,
        stage_label=row["stage_label"] or "",
        error_message=row["error_message"] or "",
        elapsed_ms=row["elapsed_ms"] or 0,
        created_at=row["created_at"] or "",
        updated_at=row["updated_at"] or "",
    )


def _row_to_chapter(row: sqlite3.Row) -> GenerationChapterOut:
    return GenerationChapterOut(
        id=make_chapter(row["id"]),
        generation_id=make_generation(row["generation_id"]),
        novel_id=make_novel(row["novel_id"]),
        chapter_id=make_chapter(row["chapter_id"]) if row["chapter_id"] else None,
        order_index=row["order_index"],
        title=row["title"] or "",
        target_word_count=row["target_word_count"] or 2000,
        status=row["status"],
        content=row["content"] or "",
        error_message=row["error_message"] or "",
        elapsed_ms=row["elapsed_ms"] or 0,
        created_at=row["created_at"] or "",
        updated_at=row["updated_at"] or "",
    )


# ---------------------------------------------------------------------------
# 任务 CRUD
# ---------------------------------------------------------------------------
def list_generations(
    novel_id: int | None = None, limit: int = 50
) -> list[GenerationSummary]:
    sql = f"SELECT {_GEN_COLUMNS_SQL} FROM chapter_generations"
    params: list[Any] = []
    if novel_id is not None:
        sql += " WHERE novel_id = ?"
        params.append(novel_id)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(limit, 200)))
    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_generation_summary(r) for r in rows]


def get_generation(generation_id: int) -> GenerationOut:
    with get_connection() as conn:
        row = conn.execute(
            f"SELECT {_GEN_COLUMNS_SQL} FROM chapter_generations WHERE id = ?",
            (generation_id,),
        ).fetchone()
    if row is None:
        raise GenerationNotFound(f"generation {generation_id} not found")
    out = _row_to_generation(row)
    out.chapters = list_generation_chapters(generation_id)
    return out


def list_generation_chapters(generation_id: int) -> list[GenerationChapterOut]:
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT {_CHAP_COLUMNS_SQL} FROM chapter_generation_chapters "
            "WHERE generation_id = ? ORDER BY order_index ASC",
            (generation_id,),
        ).fetchall()
    return [_row_to_chapter(r) for r in rows]


def cancel_generation(generation_id: int) -> GenerationOut:
    """把任务标记为 cancelled。已在写的章节会继续写完（无法中断 LLM）。"""
    with db_session() as conn:
        conn.execute(
            "UPDATE chapter_generations SET status = 'cancelled', "
            "stage_label = '已取消', updated_at = ? "
            "WHERE id = ? AND status IN ('pending','outlining','writing','extracting')",
            (utcnow_iso(), generation_id),
        )
    return get_generation(generation_id)


def delete_generation(generation_id: int) -> None:
    with db_session() as conn:
        conn.execute(
            "DELETE FROM chapter_generations WHERE id = ?", (generation_id,)
        )


# ---------------------------------------------------------------------------
# 创建入口：从零创作
# ---------------------------------------------------------------------------
def create_novel_and_start(
    payload: NovelCreationRequest,
) -> tuple[GenerationOut, int]:
    """从零创建一本空书 + 启动首次大纲生成任务。

    返回 ``(generation_out, novel_id)``。
    """
    remark = _build_remark(payload)
    novel = novel_service.create_empty_novel(
        title=payload.title,
        author=payload.author,
        remark=remark,
    )
    generation = _create_generation_record(
        novel_id=parse_novel(novel.id),
        payload=ChapterGenerationCreate(
            title=f"首期：{payload.title}",
            start_chapter=0,
            total_chapters=payload.total_chapters,
            target_word_count=payload.target_word_count,
            style_hint=payload.style_hint,
            model_id=payload.model_id,
        ),
    )
    return generation, parse_novel(novel.id)


def _build_remark(payload: NovelCreationRequest) -> str:
    parts: list[str] = []
    if payload.genre:
        parts.append(f"题材：{payload.genre}")
    if payload.logline:
        parts.append(f"梗概：{payload.logline}")
    if payload.worldview:
        parts.append(f"世界观：{payload.worldview[:300]}")
    if payload.protagonist:
        parts.append(f"主角：{payload.protagonist[:200]}")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 创建入口：在已有小说上启动
# ---------------------------------------------------------------------------
def start_generation(
    novel_id: int, payload: ChapterGenerationCreate
) -> GenerationOut:
    """对已有小说启动一次「生成 N 章」任务。"""
    novel_service.get_novel(novel_id)  # 404 if not exists
    return _create_generation_record(novel_id, payload)


def _create_generation_record(
    novel_id: int, payload: ChapterGenerationCreate
) -> GenerationOut:
    model_internal_id = parse_model(payload.model_id) if payload.model_id else None
    title = (payload.title or "").strip() or f"生成 {payload.total_chapters} 章"
    now = utcnow_iso()
    with db_session() as conn:
        cursor = conn.execute(
            """
            INSERT INTO chapter_generations (
                novel_id, model_id, title, total_chapters, target_word_count,
                style_hint, status, current_chapter, progress, stage_label,
                outline_json, error_message, elapsed_ms,
                started_at, finished_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'pending', 0, 0, '排队', '', '', 0, ?, '', ?, ?)
            """,
            (
                novel_id,
                model_internal_id,
                title,
                payload.total_chapters,
                payload.target_word_count,
                payload.style_hint,
                now,
                now,
                now,
            ),
        )
        generation_id = cursor.lastrowid

        # 预创建每章行（pending）
        for i in range(payload.total_chapters):
            conn.execute(
                """
                INSERT INTO chapter_generation_chapters (
                    generation_id, novel_id, chapter_id, order_index, title,
                    target_word_count, status, content, structured_json,
                    error_message, elapsed_ms, started_at, finished_at,
                    created_at, updated_at
                ) VALUES (?, ?, NULL, ?, '', ?, 'pending', '', '', '', 0, '', '', ?, ?)
                """,
                (
                    generation_id,
                    novel_id,
                    payload.start_chapter + i,
                    payload.target_word_count,
                    now,
                    now,
                ),
            )

        # 如果提供了 outline_json，直接落库
        if payload.outline_json:
            conn.execute(
                "UPDATE chapter_generations SET outline_json = ? WHERE id = ?",
                (payload.outline_json, generation_id),
            )

    return get_generation(generation_id)


# ---------------------------------------------------------------------------
# 主流程：后台异步执行
# ---------------------------------------------------------------------------
def run_generation(generation_id: int) -> None:
    """在后台线程跑完整流程。失败不抛 — 写到 error_message。"""
    started = time.perf_counter()
    try:
        gen = get_generation(generation_id)
    except GenerationNotFound:
        return

    if gen.status not in {"pending"}:
        return  # 已经在跑 / 已结束

    novel = novel_service.get_novel(parse_novel(gen.novel_id))
    model_internal_id = parse_model(gen.model_id) if gen.model_id else None

    try:
        # ====== 阶段 1: 大纲 ======
        _set_generation_state(
            generation_id, status="outlining", progress=0.05,
            stage_label="生成大纲", error_message="",
        )
        outline = _ensure_outline(
            generation_id=generation_id,
            novel_title=novel.title,
            novel_remark=novel.remark or "",
            existing_outline=gen.outline_json,
            style_hint=gen.style_hint,
            total_chapters=gen.total_chapters,
            model_id=model_internal_id,
        )

        # 把大纲同步到每章的 title（用户在前端能直接看到每章标题）
        _apply_outline_to_chapters(generation_id, outline)

        # 把大纲同步到 project_artifacts（oh-story 体系）
        # 路径：``大纲/大纲.md``，kind=outline，source=ai_generated
        try:
            from services.story_artifacts import upsert_artifact
            from schemas import ProjectArtifactCreate
            outline_md_lines = [f"# {novel_title} · 大纲\n"]
            for i, item in enumerate(outline):
                outline_md_lines.append(f"## 第 {i + 1} 章 · {item['title']}")
                if item.get("beat"):
                    outline_md_lines.append(f"- 节拍：{item['beat']}")
                if item.get("synopsis"):
                    outline_md_lines.append(f"- 梗概：{item['synopsis']}")
                if item.get("foreshadowing"):
                    outline_md_lines.append("- 伏笔：")
                    outline_md_lines.extend(
                        f"  - {f}" for f in item["foreshadowing"] if isinstance(f, str)
                    )
                outline_md_lines.append("")
            upsert_artifact(
                parse_novel(novel.id),
                ProjectArtifactCreate(
                    rel_path="大纲/大纲.md",
                    kind="outline",
                    title=f"{novel_title} · 大纲",
                    content="\n".join(outline_md_lines),
                    source="ai_generated",
                ),
            )
        except Exception as exc:  # noqa: BLE001
            import logging as _logging
            _logging.getLogger("generation").warning(
                "project_artifacts 大纲写回失败: %s", exc
            )

        # ====== 阶段 2: 逐章生成正文 + 增量提取 ======
        n = len(outline)
        for idx, item in enumerate(outline):
            _check_cancel(generation_id)
            chapter_row = _load_chapter_row(generation_id, idx)
            if chapter_row["status"] == "done":
                continue  # 已写过（重入场景）

            progress_base = 0.1 + 0.85 * (idx / max(n, 1))
            _set_generation_state(
                generation_id,
                status="writing",
                progress=progress_base,
                stage_label=f"撰写第 {idx + 1}/{n} 章",
                current_chapter=idx,
            )

            _write_one_chapter(
                generation_id=generation_id,
                novel_id=parse_novel(gen.novel_id),
                model_id=model_internal_id,
                order_index=idx,
                item=item,
                outline=outline,
                style_hint=gen.style_hint,
                target_word_count=gen.target_word_count,
            )

            # 提取阶段
            _check_cancel(generation_id)
            _set_generation_state(
                generation_id,
                status="extracting",
                progress=progress_base + 0.05,
                stage_label=f"更新素材（{idx + 1}/{n}）",
                current_chapter=idx,
            )
            _update_materials_incrementally(
                novel_id=parse_novel(gen.novel_id),
                item=item,
                order_index=idx,
            )

        # ====== 完成 ======
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        _set_generation_state(
            generation_id,
            status="done",
            progress=1.0,
            stage_label="完成",
            current_chapter=n,
            error_message="",
            elapsed_ms=elapsed_ms,
            finished_at=utcnow_iso(),
        )
    except _Cancelled:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        _set_generation_state(
            generation_id,
            status="cancelled",
            stage_label="已取消",
            error_message="",
            elapsed_ms=elapsed_ms,
            finished_at=utcnow_iso(),
        )
    except Exception as exc:  # noqa: BLE001
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        _set_generation_state(
            generation_id,
            status="failed",
            stage_label="失败",
            error_message=f"{type(exc).__name__}: {exc}",
            elapsed_ms=elapsed_ms,
            finished_at=utcnow_iso(),
        )


def run_generation_async(generation_id: int) -> None:
    """扔到后台线程执行。"""
    threading.Thread(
        target=run_generation, args=(generation_id,), daemon=True
    ).start()


# ---------------------------------------------------------------------------
# 内部：状态更新 / 取消检测
# ---------------------------------------------------------------------------
def _set_generation_state(
    generation_id: int,
    *,
    status: str | None = None,
    progress: float | None = None,
    stage_label: str | None = None,
    current_chapter: int | None = None,
    error_message: str | None = None,
    elapsed_ms: int | None = None,
    finished_at: str | None = None,
) -> None:
    fields: list[str] = []
    params: list[Any] = []
    if status is not None:
        fields.append("status = ?")
        params.append(status)
    if progress is not None:
        fields.append("progress = ?")
        params.append(progress)
    if stage_label is not None:
        fields.append("stage_label = ?")
        params.append(stage_label)
    if current_chapter is not None:
        fields.append("current_chapter = ?")
        params.append(current_chapter)
    if error_message is not None:
        fields.append("error_message = ?")
        params.append(error_message)
    if elapsed_ms is not None:
        fields.append("elapsed_ms = ?")
        params.append(elapsed_ms)
    if finished_at is not None:
        fields.append("finished_at = ?")
        params.append(finished_at)
    fields.append("updated_at = ?")
    params.append(utcnow_iso())
    params.append(generation_id)
    with db_session() as conn:
        conn.execute(
            f"UPDATE chapter_generations SET {', '.join(fields)} WHERE id = ?",
            params,
        )


class _Cancelled(Exception):
    pass


def _check_cancel(generation_id: int) -> None:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT status FROM chapter_generations WHERE id = ?",
            (generation_id,),
        ).fetchone()
    if row and row["status"] == "cancelled":
        raise _Cancelled()


# ---------------------------------------------------------------------------
# 内部：大纲
# ---------------------------------------------------------------------------
def _ensure_outline(
    *,
    generation_id: int,
    novel_title: str,
    novel_remark: str,
    existing_outline: str,
    style_hint: str,
    total_chapters: int,
    model_id: int | None,
) -> list[dict[str, Any]]:
    """如果 outline_json 已有就直接解析；否则调用 LLM 生成。"""
    if existing_outline.strip():
        try:
            parsed = json.loads(existing_outline)
            if isinstance(parsed, list) and parsed:
                return parsed
        except json.JSONDecodeError:
            pass

    inputs = _build_outline_inputs(novel_title, novel_remark, style_hint, total_chapters)
    prompt = _render_template(SKILL_STORY_OUTLINE.prompt_template, inputs)
    raw = chat_completion_json(
        [{"role": "user", "content": prompt}],
        model_id=model_id,
        temperature=0.7,
        max_tokens=4096,
    )
    if not isinstance(raw, list):
        raise GenerationInvalidInput("LLM 返回的大纲不是数组")
    # 归一化：保证 order_index 连续、title 必有
    normalized = _normalize_outline(raw, expected=total_chapters)

    with db_session() as conn:
        conn.execute(
            "UPDATE chapter_generations SET outline_json = ? WHERE id = ?",
            (json.dumps(normalized, ensure_ascii=False), generation_id),
        )
    return normalized


def _build_outline_inputs(
    novel_title: str, novel_remark: str, style_hint: str, total_chapters: int
) -> dict[str, str]:
    """从 novel.remark 中拆出梗概/世界观/主角。"""
    logline = ""
    worldview = ""
    protagonist = ""
    genre = ""
    for line in novel_remark.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("题材：") and not genre:
            genre = s[len("题材：") :]
        elif s.startswith("梗概：") and not logline:
            logline = s[len("梗概：") :]
        elif s.startswith("世界观：") and not worldview:
            worldview = s[len("世界观：") :]
        elif s.startswith("主角：") and not protagonist:
            protagonist = s[len("主角：") :]
    return {
        "title": novel_title,
        "genre": genre or "通用",
        "logline": logline or f"关于 {novel_title} 的故事",
        "worldview": worldview or "（未指定）",
        "protagonist": protagonist or "（未指定）",
        "style_hint": style_hint or "平实自然",
        "total_chapters": str(total_chapters),
    }


def _render_template(template: str, inputs: dict[str, str]) -> str:
    out = template
    for k, v in inputs.items():
        out = out.replace("{" + k + "}", str(v))
    return out


def _normalize_outline(raw: list, *, expected: int) -> list[dict[str, Any]]:
    """把 LLM 输出的数组归一化为按 order_index 排序的字典列表。

    兼容：order_index 缺失、title 缺失、字段类型错误等。
    """
    out: list[dict[str, Any]] = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        title = (item.get("title") or "").strip() or f"第 {i + 1} 章"
        # 强制加「第 N 章」前缀
        if not re.match(r"^第\s*[\d零一二三四五六七八九十百千]+\s*[章卷节回部篇集]", title):
            title = f"第 {i + 1} 章 {title}"
        out.append(
            {
                "order_index": int(item.get("order_index", i)),
                "title": title[:255],
                "beat": (item.get("beat") or "").strip(),
                "synopsis": (item.get("synopsis") or "").strip(),
                "key_events": list(item.get("key_events") or []),
                "foreshadowing": list(item.get("foreshadowing") or []),
            }
        )
    out.sort(key=lambda x: x["order_index"])
    # 截断/补齐到 expected
    if len(out) > expected:
        out = out[:expected]
    while len(out) < expected:
        idx = len(out)
        out.append(
            {
                "order_index": idx,
                "title": f"第 {idx + 1} 章",
                "beat": "承转",
                "synopsis": "（大纲生成不足，已自动补齐）",
                "key_events": [],
                "foreshadowing": [],
            }
        )
    return out


def _apply_outline_to_chapters(generation_id: int, outline: list[dict]) -> None:
    with db_session() as conn:
        for i, item in enumerate(outline):
            conn.execute(
                "UPDATE chapter_generation_chapters "
                "SET title = ?, updated_at = ? "
                "WHERE generation_id = ? AND order_index = ?",
                (item["title"], utcnow_iso(), generation_id, i),
            )


def _load_chapter_row(generation_id: int, order_index: int) -> sqlite3.Row:
    with get_connection() as conn:
        row = conn.execute(
            f"SELECT {_CHAP_COLUMNS_SQL} FROM chapter_generation_chapters "
            "WHERE generation_id = ? AND order_index = ?",
            (generation_id, order_index),
        ).fetchone()
    if row is None:
        raise GenerationNotFound(f"chapter row {order_index} not found")
    return row


# ---------------------------------------------------------------------------
# 内部：单章生成
# ---------------------------------------------------------------------------
def _write_one_chapter(
    *,
    generation_id: int,
    novel_id: int,
    model_id: int | None,
    order_index: int,
    item: dict[str, Any],
    outline: list[dict[str, Any]],
    style_hint: str,
    target_word_count: int,
) -> None:
    started = time.perf_counter()
    with db_session() as conn:
        conn.execute(
            "UPDATE chapter_generation_chapters SET status='writing', "
            "started_at=?, updated_at=? "
            "WHERE generation_id=? AND order_index=?",
            (utcnow_iso(), utcnow_iso(), generation_id, order_index),
        )

    novel = novel_service.get_novel(novel_id)
    # 取上一章末段（最多 1500 字）
    previous_tail = _tail_of_previous_chapter(novel_id, novel, max_chars=1500)
    running_state = _running_state_summary(novel_id)

    # 本章应回收 / 应埋设的伏笔（粗筛：title/synopsis 里出现的关键词）
    to_pay, to_plant = _resolve_foreshadowing_targets(item, outline, order_index)

    inputs = {
        "title": novel.title,
        "chapter_index": str(order_index + 1),
        "chapter_title": item["title"],
        "beat": item.get("beat") or "承转",
        "synopsis": item.get("synopsis") or "",
        "previous_chapter_tail": previous_tail,
        "running_state": running_state,
        "foreshadowing_to_pay": to_pay or "（无）",
        "foreshadowing_to_plant": to_plant or "（无）",
        "style_hint": style_hint or "",
        "target_word_count": str(target_word_count),
    }
    prompt = _render_template(SKILL_CHAPTER_WRITER.prompt_template, inputs)

    try:
        raw = chat_completion_json(
            [{"role": "user", "content": prompt}],
            model_id=model_id,
            temperature=0.85,
            max_tokens=min(max(target_word_count * 3, 4096), 16000),
        )
    except (LLMError, json.JSONDecodeError) as exc:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        with db_session() as conn:
            conn.execute(
                "UPDATE chapter_generation_chapters SET status='failed', "
                "error_message=?, elapsed_ms=?, finished_at=?, updated_at=? "
                "WHERE generation_id=? AND order_index=?",
                (
                    f"LLM 失败：{exc}",
                    elapsed_ms,
                    utcnow_iso(),
                    utcnow_iso(),
                    generation_id,
                    order_index,
                ),
            )
        raise GenerationConflict(f"第 {order_index + 1} 章 LLM 调用失败：{exc}") from exc

    title = (raw.get("title") or item["title"]).strip() or item["title"]
    content = (raw.get("content") or "").strip()
    structured = raw.get("structured") or {}

    if not content:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        with db_session() as conn:
            conn.execute(
                "UPDATE chapter_generation_chapters SET status='failed', "
                "error_message=?, elapsed_ms=?, finished_at=?, updated_at=? "
                "WHERE generation_id=? AND order_index=?",
                (
                    "LLM 返回正文为空",
                    elapsed_ms,
                    utcnow_iso(),
                    utcnow_iso(),
                    generation_id,
                    order_index,
                ),
            )
        raise GenerationConflict(f"第 {order_index + 1} 章 LLM 返回正文为空")

    # 1) 落库
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    with db_session() as conn:
        conn.execute(
            "UPDATE chapter_generation_chapters SET status='extracting', "
            "title=?, content=?, structured_json=?, elapsed_ms=?, updated_at=? "
            "WHERE generation_id=? AND order_index=?",
            (
                title,
                content,
                json.dumps(structured, ensure_ascii=False),
                elapsed_ms,
                utcnow_iso(),
                generation_id,
                order_index,
            ),
        )

    # 2) 写回小说文件（先 reparse，再追加章节）
    chapter_public_id = _append_chapter_to_novel(
        novel_id=novel_id,
        order_index=order_index,
        title=title,
        content=content,
    )

    # 2.5) 同步到 oh-story 项目文件体系（project_artifacts 表）
    #   - 让用户能在「故事档案」面板直接看到本作品逐章正文
    #   - 不依赖任何外置 LLM，纯落库
    try:
        from services.story_artifacts import upsert_artifact
        from schemas import ProjectArtifactCreate
        rel = f"正文/第{order_index + 1}章.md"
        upsert_artifact(
            novel_id,
            ProjectArtifactCreate(
                rel_path=rel,
                kind="chapter",
                title=title,
                content=f"# {title}\n\n{content}\n",
                source="ai_generated",
            ),
        )
    except Exception as exc:  # noqa: BLE001
        # 不影响主流程
        import logging as _logging
        _logging.getLogger("generation").warning("project_artifacts 章节写回失败: %s", exc)

    # 3) 把生成的 chapter_id 写回
    if chapter_public_id:
        chapter_internal_id = int(chapter_public_id.split("_", 1)[1])
        with db_session() as conn:
            conn.execute(
                "UPDATE chapter_generation_chapters SET chapter_id=?, "
                "status='done', finished_at=?, updated_at=? "
                "WHERE generation_id=? AND order_index=?",
                (
                    chapter_internal_id,
                    utcnow_iso(),
                    utcnow_iso(),
                    generation_id,
                    order_index,
                ),
            )
    else:
        with db_session() as conn:
            conn.execute(
                "UPDATE chapter_generation_chapters SET status='done', "
                "finished_at=?, updated_at=? "
                "WHERE generation_id=? AND order_index=?",
                (
                    utcnow_iso(),
                    utcnow_iso(),
                    generation_id,
                    order_index,
                ),
            )


def _tail_of_previous_chapter(novel_id: int, novel, max_chars: int) -> str:
    """读小说文件最后 max_chars 字符作为「上一章末段」。"""
    try:
        text = novel_service._read_text(novel)  # noqa: SLF001 — 复用内部 helper
    except Exception:
        return ""
    if not text:
        return ""
    return text[-max_chars:]


def _running_state_summary(novel_id: int) -> str:
    """从项目级 project_artifacts 读「设定/大纲/伏笔」拼成运行态摘要。

    优先使用 oh-story 项目文件体系；老的 material_files 留作兜底。
    没有素材时返回空字符串（章节 prompt 仍可工作）。
    """
    chunks: list[str] = []

    # 1) 优先：project_artifacts（oh-story 体系）
    try:
        from services.story_artifacts import list_artifacts
        arts = list_artifacts(novel_id)
        for rel in (
            "大纲/大纲.md",
            "大纲/总览.md",
            "大纲/节拍表.md",
            "大纲/主角弧光.md",
            "设定/题材定位.md",
            "设定/世界观.md",
            "设定/关系.md",
            "设定/角色/主角.md",
            "追踪/伏笔.md",
        ):
            a = next((x for x in arts if x.rel_path == rel), None)
            if a and a.content:
                chunks.append(f"## {rel}\n{a.content[:800]}")
    except Exception:
        pass

    if chunks:
        return "\n\n".join(chunks)

    # 2) 兜底：旧 material_files
    try:
        from services.extraction import list_materials, read_material, ExtractionNotFound

        materials = list_materials(novel_id)
    except Exception:
        return ""
    if not materials:
        return ""

    for rel in ("1_角色/主角.md", "3_情节库/伏笔与回收记录.md", "0_全局概览/核心梗概与主题.md"):
        try:
            txt = read_material(novel_id, rel)
            chunks.append(f"## {rel}\n{txt[:800]}")
        except ExtractionNotFound:
            continue
    return "\n\n".join(chunks)


def _resolve_foreshadowing_targets(
    item: dict, outline: list[dict], current_index: int
) -> tuple[str, str]:
    """从前后章节的 foreshadowing 字段里挑出本章应回收/应埋的项。

    规则：
    - 应回收：之前章节 foreshadowing 列表中含本章关键词的项
    - 应埋设：本章 item.foreshadowing 列表
    """
    to_pay: list[str] = []
    to_plant: list[str] = list(item.get("foreshadowing") or [])
    my_title = item.get("title", "")

    for prev in outline[:current_index]:
        for f in prev.get("foreshadowing") or []:
            if not isinstance(f, str):
                continue
            if my_title and (my_title[:6] in f or f[:6] in my_title):
                if f not in to_pay:
                    to_pay.append(f)
    return (
        "\n".join(f"- {x}" for x in to_pay),
        "\n".join(f"- {x}" for x in to_plant),
    )


# ---------------------------------------------------------------------------
# 内部：写回小说（追加章节）
# ---------------------------------------------------------------------------
def _append_chapter_to_novel(
    *, novel_id: int, order_index: int, title: str, content: str
) -> str | None:
    """把新章节追加到小说文件。

    策略：
    1. 在小说文件末尾追加 `\\n\\n{title}\\n{content}\\n\\n`
    2. 触发同步 reparse（用默认章节正则），让 novel_chapters 表反映出
       新章节，并补上 chapter_id。
    3. 在 novel_chapters 里找到 order_index 最大的新章节，返回 public id。
    """
    novel = novel_service.get_novel(novel_id)
    try:
        text = novel_service._read_text(novel)  # noqa: SLF001
    except Exception:
        text = ""

    addition = f"\n\n{title}\n{content.strip()}\n"
    new_text = (text or "").rstrip() + addition
    from pathlib import Path

    from core.config import NOVEL_STORAGE_DIR

    path = Path(NOVEL_STORAGE_DIR) / f"{novel_id}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new_text, encoding="utf-8")

    # 同步重解析（快路径：单章增量不需要 LLM 介入）
    novel_service.reparse_novel(novel_id, None)

    # 找新增章节
    with get_connection() as conn:
        row = conn.execute(
            "SELECT id FROM novel_chapters WHERE novel_id = ? "
            "ORDER BY order_index DESC LIMIT 1",
            (novel_id,),
        ).fetchone()
    if row is None:
        return None
    return make_chapter(int(row["id"]))


# ---------------------------------------------------------------------------
# 内部：增量更新素材库
# ---------------------------------------------------------------------------
def _update_materials_incrementally(
    *, novel_id: int, item: dict, order_index: int
) -> None:
    """把本章的结构化信息合并到该小说「最近一次素材库」对应文件。

    实现策略：把每章结构化信息追加到 ``3_情节库/伏笔与回收记录.md`` 和
    ``1_角色/主角.md`` 的末尾（保持 front_matter 不变）。这样不需要重跑
    全量 extraction，UI 仍能在「素材库」看到逐章累积的信息。
    """
    try:
        from services.extraction import list_materials, read_material, update_material
    except Exception:
        return

    try:
        materials = list_materials(novel_id)
    except Exception:
        return
    if not materials:
        # 没有素材库时创建空 job 触发提取一次（best-effort）
        try:
            _ensure_seed_materials(novel_id)
            materials = list_materials(novel_id)
        except Exception:
            return
    if not materials:
        return

    summary_line = _format_chapter_block(item, order_index)
    target_paths = [
        "3_情节库/伏笔与回收记录.md",
        "1_角色/主角.md",
        "5_分卷内容/分卷摘要与功能.md",
    ]
    for rel in target_paths:
        try:
            existing = read_material(novel_id, rel)
        except Exception:
            continue
        new_content = _append_block_to_markdown(existing, summary_line)
        try:
            update_material(novel_id, rel, new_content)
        except Exception:
            # 静默失败：素材库不是关键路径
            continue


def _format_chapter_block(item: dict, order_index: int) -> str:
    title = item.get("title", f"第 {order_index + 1} 章")
    beat = item.get("beat", "")
    synopsis = item.get("synopsis", "")
    events = item.get("key_events") or []
    fore = item.get("foreshadowing") or []
    lines = [
        f"### 第 {order_index + 1} 章 · {title}",
        f"- 节拍：{beat}" if beat else "",
        f"- 梗概：{synopsis}" if synopsis else "",
    ]
    if events:
        lines.append("- 关键事件：")
        lines.extend(f"  - {e}" for e in events if isinstance(e, str))
    if fore:
        lines.append("- 伏笔：")
        lines.extend(f"  - {f}" for f in fore if isinstance(f, str))
    return "\n".join(line for line in lines if line)


def _append_block_to_markdown(existing: str, block: str) -> str:
    """在素材 md 末尾追加 block。保留 YAML front-matter 不变。"""
    if existing.startswith("---"):
        end = existing.find("\n---", 3)
        if end != -1:
            front = existing[: end + 4]
            body = existing[end + 4 :].rstrip()
            return f"{front}\n\n{body}\n\n---\n\n{block}\n"
    return f"{existing.rstrip()}\n\n---\n\n{block}\n"


def _ensure_seed_materials(novel_id: int) -> int | None:
    """当素材库为空时，落一份占位 job（11 个空 MD + 1 个 _raw/）。"""
    from core.config import MATERIAL_STORAGE_DIR
    from services.md_renderer import MATERIAL_LAYOUT, write_material_library

    now = utcnow_iso()
    root = Path(MATERIAL_STORAGE_DIR) / str(novel_id) / f"auto_{int(time.time())}"
    root.mkdir(parents=True, exist_ok=True)

    aggregates = {key: {} for _, _, key in MATERIAL_LAYOUT}
    written = write_material_library(
        root,
        novel_id=novel_id,
        job_id=0,
        job_name="auto-seed",
        aggregates=aggregates,
        per_block=[],
        extra_meta={"source": "generation_seed"},
    )

    with db_session() as conn:
        cursor = conn.execute(
            """
            INSERT INTO extraction_jobs (
                novel_id, model_id, job_name, chunk_chars, overlap_chars,
                max_blocks, status, progress, stage_label,
                total_blocks, done_blocks, error_message, material_root,
                started_at, finished_at, created_at, updated_at
            ) VALUES (?, NULL, 'auto-seed', 50000, 800, 0,
                      'done', 1.0, '已落库', 0, 0, '', ?, ?, ?, ?, ?)
            """,
            (novel_id, str(root), now, now, now, now),
        )
        job_id = int(cursor.lastrowid)
        for rel, category, key, char_count in written:
            conn.execute(
                """
                INSERT INTO material_files (
                    job_id, novel_id, rel_path, category, title, phase,
                    char_count, front_matter, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'final', ?, '{}', ?, ?)
                """,
                (job_id, novel_id, rel, category, key, char_count, now, now),
            )
    return job_id


# ---------------------------------------------------------------------------
# 内部 Skill 暴露（供后续 services.chat 等直接调用）
# ---------------------------------------------------------------------------
__all__ = (
    "GenerationNotFound",
    "GenerationConflict",
    "GenerationInvalidInput",
    "list_generations",
    "get_generation",
    "list_generation_chapters",
    "create_novel_and_start",
    "start_generation",
    "run_generation",
    "run_generation_async",
    "cancel_generation",
    "delete_generation",
    "INTERNAL_SKILLS",
    "SKILL_STORY_OUTLINE",
    "SKILL_CHAPTER_WRITER",
)
