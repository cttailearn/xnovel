"""AI 章节生成 HTTP 路由。"""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, status
from fastapi.responses import StreamingResponse

from core.id_types import (
    GenerationId,
    NovelId,
    parse_generation,
    parse_model,
    parse_novel,
)
from schemas import (
    ChapterGenerationCreate,
    GenerationChapterGenerateRequest,
    GenerationOut,
    GenerationSummary,
    NovelCreationRequest,
    NovelOut,
)
from services import generation as gen_service
from services.novels import NovelNotFound


router = APIRouter(prefix="/generation", tags=["generation"])


# ---------------------------------------------------------------------------
# 元信息
# ---------------------------------------------------------------------------
@router.get(
    "/health",
    summary="健康检查（轻量）",
)
def health_route() -> dict[str, str]:
    return {"status": "ok", "module": "generation"}


# ---------------------------------------------------------------------------
# 从零创作
# ---------------------------------------------------------------------------
@router.post(
    "/novels",
    response_model=GenerationOut,
    status_code=status.HTTP_201_CREATED,
    summary="从零创作：创建空书 + 启动首次大纲 + 章节生成",
)
def create_and_start_route(
    payload: NovelCreationRequest,
    background_tasks: BackgroundTasks,
) -> GenerationOut:
    """一步到位：建空书 + 入库生成任务 + 异步执行。

    返回的 ``GenerationOut`` 可轮询 ``GET /generation/{id}`` 查看进度。
    """
    try:
        gen, _novel_id = gen_service.create_novel_and_start(payload)
    except (gen_service.GenerationInvalidInput, gen_service.GenerationConflict) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    background_tasks.add_task(gen_service.run_generation, parse_generation(gen.id))
    return gen


# ---------------------------------------------------------------------------
# 在已有小说上启动
# ---------------------------------------------------------------------------
@router.post(
    "/novels/{novel_id}/start",
    response_model=GenerationOut,
    status_code=status.HTTP_201_CREATED,
    summary="对已有小说启动一次「生成 N 章」任务",
)
def start_route(
    novel_id: NovelId,
    payload: ChapterGenerationCreate,
    background_tasks: BackgroundTasks,
) -> GenerationOut:
    try:
        gen = gen_service.start_generation(parse_novel(novel_id), payload)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    background_tasks.add_task(gen_service.run_generation, parse_generation(gen.id))
    return gen


# ---------------------------------------------------------------------------
# 任务查询
# ---------------------------------------------------------------------------
@router.get(
    "/jobs",
    response_model=list[GenerationSummary],
    summary="列出生成任务",
)
def list_jobs_route(
    novel_id: str | None = Query(default=None, pattern=r"^nov_\d+$"),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[GenerationSummary]:
    return gen_service.list_generations(
        novel_id=parse_novel(novel_id) if novel_id else None,
        limit=limit,
    )


@router.get(
    "/jobs/{generation_id}",
    response_model=GenerationOut,
    summary="查看生成任务详情（含每章状态）",
)
def get_job_route(generation_id: GenerationId) -> GenerationOut:
    try:
        return gen_service.get_generation(parse_generation(generation_id))
    except gen_service.GenerationNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete(
    "/jobs/{generation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除生成任务（不会回滚已写入小说的章节）",
)
def delete_job_route(generation_id: GenerationId) -> None:
    try:
        gen_service.get_generation(parse_generation(generation_id))
    except gen_service.GenerationNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    gen_service.delete_generation(parse_generation(generation_id))


@router.post(
    "/jobs/{generation_id}/cancel",
    response_model=GenerationOut,
    summary="取消生成任务（已发出的 LLM 请求会写完当前章）",
)
def cancel_route(generation_id: GenerationId) -> GenerationOut:
    return gen_service.cancel_generation(parse_generation(generation_id))


# ---------------------------------------------------------------------------
# 单章重新生成
# ---------------------------------------------------------------------------
@router.post(
    "/jobs/{generation_id}/chapters/{order_index}/regenerate",
    response_model=GenerationOut,
    summary="对指定 order_index 章节重新生成（覆盖）",
)
def regenerate_chapter_route(
    generation_id: GenerationId,
    order_index: int,
    payload: GenerationChapterGenerateRequest,
) -> GenerationOut:
    """强制重写某章：先重置该章为 pending，再在同步路径重跑。

    注意：这是同步接口，会阻塞到 LLM 返回。
    """
    try:
        gen = gen_service.get_generation(parse_generation(generation_id))
    except gen_service.GenerationNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if order_index < 0 or order_index >= gen.total_chapters:
        raise HTTPException(
            status_code=400, detail=f"order_index {order_index} 超出范围 0..{gen.total_chapters - 1}"
        )

    # 解析 outline
    try:
        outline = __import__("json").loads(gen.outline_json or "[]")
    except Exception:
        raise HTTPException(status_code=500, detail="大纲解析失败，无法重写")
    if not isinstance(outline, list) or order_index >= len(outline):
        raise HTTPException(status_code=500, detail="大纲长度与章节不匹配")

    # 重置该章状态
    from core.db import db_session
    from schemas import utcnow_iso

    with db_session() as conn:
        conn.execute(
            "UPDATE chapter_generation_chapters SET status='pending', "
            "content='', structured_json='', error_message='', "
            "elapsed_ms=0, started_at='', finished_at='', updated_at=? "
            "WHERE generation_id=? AND order_index=?",
            (utcnow_iso(), parse_generation(generation_id), order_index),
        )

    from services.novels import get_novel, parse_novel as _pn

    novel = get_novel(_pn(gen.novel_id))
    model_internal_id = (
        parse_model(gen.model_id) if gen.model_id else None
    )

    try:
        gen_service._write_one_chapter(  # noqa: SLF001
            generation_id=parse_generation(generation_id),
            novel_id=_pn(gen.novel_id),
            model_id=model_internal_id,
            order_index=order_index,
            item=outline[order_index],
            outline=outline,
            style_hint=payload.style_hint or gen.style_hint,
            target_word_count=payload.target_word_count,
        )
    except gen_service.GenerationConflict as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return gen_service.get_generation(parse_generation(generation_id))


# ---------------------------------------------------------------------------
# 进度流（SSE）
# ---------------------------------------------------------------------------
@router.get(
    "/jobs/{generation_id}/stream",
    summary="SSE 进度流（每 2s 推送最新状态）",
)
def stream_route(generation_id: GenerationId):
    """Server-Sent Events：周期性推送 ``GenerationSummary`` JSON。

    终态（done/failed/cancelled）后服务端主动断开。
    """
    import asyncio
    import json

    gen_id = parse_generation(generation_id)

    async def emitter():
        try:
            # 先发一帧当前状态
            try:
                cur = gen_service.get_generation(gen_id)
                yield "data: " + cur.model_dump_json() + "\n\n"
            except gen_service.GenerationNotFound:
                yield "data: " + json.dumps({"error": "not found"}) + "\n\n"
                return

            last_status = cur.status
            last_progress = cur.progress
            for _ in range(1800):  # 最多推送 1 小时（每 2s 一次）
                await asyncio.sleep(2.0)
                try:
                    cur = gen_service.get_generation(gen_id)
                except Exception:  # noqa: BLE001
                    continue
                if (
                    cur.status != last_status
                    or abs((cur.progress or 0) - (last_progress or 0)) >= 0.01
                ):
                    yield "data: " + cur.model_dump_json() + "\n\n"
                    last_status = cur.status
                    last_progress = cur.progress
                else:
                    yield "event: heartbeat\ndata: : beat\n\n"
                if cur.status in {"done", "failed", "cancelled"}:
                    break
        finally:
            return

    return StreamingResponse(emitter(), media_type="text/event-stream")


__all__ = ("router",)
