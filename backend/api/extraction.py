"""Extract _routes.py - HTTP extract routes"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import StreamingResponse

from core.id_types import JobId, JobIdQ, NovelId, NovelIdQ, parse_job, parse_novel
from schemas import (
    ExtractionJobCreate, ExtractionJobOut, ExtractionJobSummary,
    MaterialContentOut, MaterialFileOut, MaterialUpdate,
)
from services.extraction import (
    _PROGRESS_BUS, ExtractionJobInvalid, ExtractionNotFound,
    cancel_job, create_job, delete_job, get_job, list_jobs,
    list_materials, read_material, run_job, update_material,
)
from services.novels import NovelNotFound

router = APIRouter(prefix="/extraction", tags=["extraction"])


@router.get("jobs", response_model=list[ExtractionJobSummary])
def list_jobs_route(
    novel_id: str | None = Query(default=None, pattern=r"^nov_\d+$"),
    limit: int = Query(default=50, ge=1, le=200),
):
    return list_jobs(novel_id=parse_novel(novel_id) if novel_id else None, limit=limit)


@router.post("jobs", response_model=ExtractionJobOut, status_code=201)
def create_job_route(payload: ExtractionJobCreate):
    job = create_job(payload)
    run_job(parse_job(job.id))
    return job


@router.post("jobs/{job_id}/rerun", response_model=ExtractionJobOut)
def rerun_job_route(job_id: JobId):
    job = get_job(parse_job(job_id))
    if not {"pending", "failed", "cancelled"}.__contains__(job.status):
        raise HTTPException(409, f"status {job.status} no rerun")
    new = create_job({
        "novel_id": job.novel_id, "model_id": job.model_id,
        "job_name": (job.job_name or "") + " (rerun)",
        "chunk_chars": job.chunk_chars, "overlap_chars": job.overlap_chars,
        "max_blocks": job.max_blocks,
    })
    run_job(parse_job(new.id))
    return new


@router.get("jobs/{job_id}", response_model=ExtractionJobOut)
def get_job_route(job_id: JobId):
    return get_job(parse_job(job_id))


@router.delete("jobs/{job_id}", status_code=204)
def delete_job_route(job_id: JobId):
    job = get_job(parse_job(job_id))
    new_id = parse_job(job.id)
    try:
        delete_job(new_id)
    finally:
        import shutil
        import pathlib
        shutil.rmtree(pathlib.Path(job.material_root), ignore_errors=True)


@router.delete("jobs/{job_id}/cancel", response_model=ExtractionJobOut)
def cancel_job_route(job_id: JobId):
    return cancel_job(parse_job(job_id))


@router.get("jobs/{job_id}/stream", response_class=StreamingResponse)
def stream_job_route(job_id: JobId):
    q = _PROGRESS_BUS.subscribe(parse_job(job_id))
    async def emitter():
        try:
            import json
            while True:
                try:
                    fr = q.get(timeout=30.0)
                    snap = json.loads(fr.split("data: ", 1)[1].split("\n", 1)[0])
                    if snap.get("status") in {"done", "failed", "cancelled"}:
                        break
                    yield fr
                    yield "\n"
                    yield "event: heartbeat\ndata: : beat\n"
                    yield "\n"
                except Exception:
                    yield "event: heartbeat\ndata: : beat\n"
                    yield "\n"
        finally:
            _PROGRESS_BUS.unsubscribe(parse_job(job_id), q)
    return StreamingResponse(emitter(), media_type="text/event-stream")


@router.get("materials", response_model=list[MaterialFileOut])
def list_materials_route(
    novel_id: str = Query(..., pattern=r"^nov_\d+$"),
    job_id: str | None = Query(default=None, pattern=r"^job_\d+$"),
):
    return list_materials(parse_novel(novel_id), job_id=parse_job(job_id) if job_id else None)


@router.get("materials/{novel_id}/{rel_path}", response_model=MaterialContentOut)
def get_material_content_route(
    novel_id: NovelId,
    rel_path: str,
    job_id: str | None = Query(default=None, pattern=r"^job_\d+$"),
):
    text = read_material(parse_novel(novel_id), rel_path, job_id=parse_job(job_id) if job_id else None)
    return MaterialContentOut(rel_path=rel_path, content=text, char_count=len(text))


@router.put("materials/{novel_id}/{rel_path}", response_model=MaterialFileOut)
def put_material_content_route(
    novel_id: NovelId,
    rel_path: str,
    payload: MaterialUpdate,
    job_id: str | None = Query(default=None, pattern=r"^job_\d+$"),
):
    return update_material(parse_novel(novel_id), rel_path, payload.content, job_id=parse_job(job_id) if job_id else None)
