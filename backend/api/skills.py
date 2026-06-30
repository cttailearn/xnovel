"""使用模块（Skills）HTTP 路由。"""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, status

from core.id_types import RunIdPath, parse_run
from schemas import (
    SkillDefinition,
    SkillRunOut,
    SkillRunRequest,
    SkillRunSummary,
)
from services import skills
from services.skills import SkillInvalidInput, SkillNotFound

router = APIRouter(prefix="/skills", tags=["skills"])


# ---------------------------------------------------------------------------
# 元数据
# ---------------------------------------------------------------------------
@router.get(
    "",
    response_model=list[SkillDefinition],
    summary="列出全部 Skill（用于前端动态生成表单）",
)
def list_skills_route() -> list[SkillDefinition]:
    return skills.list_skills()


# ---------------------------------------------------------------------------
# 执行（放在 {skill_id} 之前，避免被参数路由吞掉）
# ---------------------------------------------------------------------------
@router.post(
    "/run",
    response_model=SkillRunOut,
    summary="同步执行 Skill 并返回结果",
)
def run_skill_sync_route(payload: SkillRunRequest) -> SkillRunOut:
    try:
        return skills.run_skill(payload)
    except SkillNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SkillInvalidInput as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post(
    "/schedule",
    response_model=SkillRunOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="异步执行 Skill：先返回 pending 行，由前端轮询 /skills/runs/{id} 拉取结果",
)
def run_skill_async_route(payload: SkillRunRequest) -> SkillRunOut:
    try:
        return skills.schedule_run(payload)
    except SkillNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SkillInvalidInput as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# 历史（先于 {skill_id} 注册，避免被吞）
# ---------------------------------------------------------------------------
@router.get(
    "/runs",
    response_model=list[SkillRunSummary],
    summary="列出 Skill 调用历史",
)
def list_runs_route(
    skill_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[SkillRunSummary]:
    return skills.list_runs(skill_id=skill_id, limit=limit)


@router.get(
    "/runs/{run_id}",
    response_model=SkillRunOut,
    summary="查看 Skill 调用详情",
)
def get_run_route(run_id: RunIdPath) -> SkillRunOut:
    try:
        return skills.get_run(parse_run(run_id))
    except SkillNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# 单个 Skill 详情（参数路由放最后）
# ---------------------------------------------------------------------------
@router.get(
    "/{skill_id}",
    response_model=SkillDefinition,
    summary="查看单个 Skill 详情",
)
def get_skill_route(skill_id: str) -> SkillDefinition:
    try:
        return skills.get_skill(skill_id).to_definition()
    except SkillNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
