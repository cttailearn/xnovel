"""提取模块（Extraction）HTTP 路由。"""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Body, HTTPException, Query, status
from fastapi.responses import Response

from schemas import (
    ExtractionJobCreate,
    ExtractionJobOut,
    ExtractionJobSummary,
    MaterialContentOut,
    MaterialFileOut,
    MaterialUpdate,
)
from services import extraction
from services.extraction import (
    ExtractionJobConflict,
    ExtractionJobInvalid,
    ExtractionNotFound,
)
from services.novels import NovelNotFound

router = APIRouter(prefix="/extraction", tags=["extraction"])


# ---------------------------------------------------------------------------
# 任务管理
# ---------------------------------------------------------------------------
@router.get(
    "/jobs",
    response_model=list[ExtractionJobSummary],
    summary="列出提取任务",
)
def list_jobs_route(
    novel_id: int | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[ExtractionJobSummary]:
    return extraction.list_jobs(novel_id=novel_id, limit=limit)


@router.post(
    "/jobs",
    response_model=ExtractionJobOut,
    status_code=status.HTTP_201_CREATED,
    summary="创建提取任务（同步返回 job，异步执行）",
)
def create_job_route(
    payload: ExtractionJobCreate, background_tasks: BackgroundTasks
) -> ExtractionJobOut:
    try:
        job = extraction.create_job(payload)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ExtractionJobConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    background_tasks.add_task(extraction.run_job, job.id)
    return job


@router.get(
    "/jobs/{job_id}",
    response_model=ExtractionJobOut,
    summary="查看提取任务（含分块进度）",
)
def get_job_route(job_id: int) -> ExtractionJobOut:
    try:
        return extraction.get_job(job_id)
    except ExtractionNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/jobs/{job_id}/run",
    response_model=ExtractionJobOut,
    summary="重跑一个 pending/failed 的任务",
)
def rerun_job_route(
    job_id: int, background_tasks: BackgroundTasks
) -> ExtractionJobOut:
    try:
        job = extraction.get_job(job_id)
    except ExtractionNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if job.status not in {"pending", "failed", "cancelled", "done"}:
        raise HTTPException(status_code=409, detail=f"任务状态 {job.status} 不允许重跑")
    # 通过新建一个同名任务实现"重跑"，避免直接复用同一行带来并发写风险
    from schemas import ExtractionJobCreate as _Create

    new_job = extraction.create_job(
        _Create(
            novel_id=job.novel_id,
            model_id=job.model_id,
            job_name=(job.job_name or "") + " (重跑)",
            chunk_chars=job.chunk_chars,
            overlap_chars=job.overlap_chars,
            max_blocks=job.max_blocks,
        )
    )
    background_tasks.add_task(extraction.run_job, new_job.id)
    return new_job


@router.post(
    "/jobs/{job_id}/cancel",
    response_model=ExtractionJobOut,
    summary="取消任务（会尽快停止后续阶段）",
)
def cancel_job_route(job_id: int) -> ExtractionJobOut:
    try:
        return extraction.cancel_job(job_id)
    except ExtractionNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ExtractionJobInvalid as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete(
    "/jobs/{job_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="删除任务（连同素材目录）",
)
def delete_job_route(job_id: int) -> Response:
    try:
        job = extraction.get_job(job_id)
    except ExtractionNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    # 先取一次用于后续清理素材目录
    material_root = job.material_root
    try:
        extraction.delete_job(job_id)
    except ExtractionJobInvalid as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    # 删除磁盘上的素材目录
    if material_root:
        from pathlib import Path
        import shutil

        try:
            shutil.rmtree(material_root, ignore_errors=True)
        except Exception:  # noqa: BLE001
            pass
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# 素材浏览
# ---------------------------------------------------------------------------
@router.get(
    "/materials",
    response_model=list[MaterialFileOut],
    summary="列出素材库文件",
)
def list_materials_route(
    novel_id: int = Query(..., description="素材所属小说 id"),
    job_id: int | None = Query(default=None, description="可选指定 job"),
) -> list[MaterialFileOut]:
    return extraction.list_materials(novel_id, job_id=job_id)


@router.get(
    "/materials/content",
    response_model=MaterialContentOut,
    summary="读取单份素材 MD 内容",
)
def get_material_content_route(
    novel_id: int = Query(...),
    rel_path: str = Query(..., min_length=1, max_length=512),
    job_id: int | None = Query(default=None),
) -> MaterialContentOut:
    try:
        text = extraction.read_material(novel_id, rel_path, job_id=job_id)
    except ExtractionNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ExtractionJobInvalid as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return MaterialContentOut(rel_path=rel_path, content=text, char_count=len(text))


@router.put(
    "/materials/content",
    response_model=MaterialFileOut,
    summary="覆盖保存素材 MD 内容",
)
def update_material_content_route(
    novel_id: int = Query(...),
    rel_path: str = Query(..., min_length=1, max_length=512),
    job_id: int | None = Query(default=None),
    payload: MaterialUpdate = Body(...),
) -> MaterialFileOut:
    try:
        return extraction.update_material(
            novel_id, rel_path, payload.content, job_id=job_id
        )
    except ExtractionNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ExtractionJobInvalid as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
