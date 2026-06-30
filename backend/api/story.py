"""Story Prompt Pack / Workflow Pack API。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from core.id_types import NovelId, parse_novel
from schemas import (
    ProjectArtifactCreate,
    ProjectArtifactOut,
    ProjectArtifactUpdate,
    StoryPackOut,
    StoryWorkflowOut,
    StoryWorkflowRequest,
)
from services import story_artifacts, story_pack, story_workflow

router = APIRouter(prefix="/story", tags=["story"])


@router.get("/packs", response_model=list[StoryPackOut], summary="列出内部 Prompt Pack")
def list_packs_route() -> list[StoryPackOut]:
    return story_pack.list_packs()


@router.get("/packs/{pack_id}", response_model=StoryPackOut, summary="查看 Prompt Pack")
def get_pack_route(pack_id: str) -> StoryPackOut:
    try:
        return story_pack.get_pack(pack_id)
    except story_pack.StoryPackNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/projects/{novel_id}/artifacts", response_model=list[ProjectArtifactOut], summary="列出项目 artifacts")
def list_artifacts_route(
    novel_id: NovelId,
    kind: str | None = Query(default=None),
) -> list[ProjectArtifactOut]:
    return story_artifacts.list_artifacts(parse_novel(novel_id), kind=kind)


@router.get("/projects/{novel_id}/artifacts/{rel_path:path}", response_model=ProjectArtifactOut, summary="读取项目 artifact")
def get_artifact_route(novel_id: NovelId, rel_path: str) -> ProjectArtifactOut:
    try:
        return story_artifacts.get_artifact(parse_novel(novel_id), rel_path)
    except story_artifacts.ProjectArtifactNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/projects/{novel_id}/artifacts/{rel_path:path}", response_model=ProjectArtifactOut, summary="更新项目 artifact")
def update_artifact_route(
    novel_id: NovelId,
    rel_path: str,
    payload: ProjectArtifactUpdate,
) -> ProjectArtifactOut:
    try:
        return story_artifacts.update_artifact(parse_novel(novel_id), rel_path, payload)
    except story_artifacts.ProjectArtifactNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/projects/{novel_id}/artifacts",
    response_model=ProjectArtifactOut,
    status_code=status.HTTP_201_CREATED,
    summary="创建或覆盖项目 artifact",
)
def upsert_artifact_route(novel_id: NovelId, payload: ProjectArtifactCreate) -> ProjectArtifactOut:
    return story_artifacts.upsert_artifact(parse_novel(novel_id), payload)


@router.delete("/projects/{novel_id}/artifacts/{rel_path:path}", status_code=204, summary="删除项目 artifact")
def delete_artifact_route(novel_id: NovelId, rel_path: str) -> None:
    try:
        story_artifacts.delete_artifact(parse_novel(novel_id), rel_path)
    except story_artifacts.ProjectArtifactNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/projects/{novel_id}/workflows/run", response_model=StoryWorkflowOut, summary="执行 Story Workflow")
def run_workflow_route(novel_id: NovelId, payload: StoryWorkflowRequest) -> StoryWorkflowOut:
    try:
        return story_workflow.run_workflow(parse_novel(novel_id), payload)
    except (story_pack.StoryPackNotFound, story_artifacts.ProjectArtifactNotFound) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except story_workflow.StoryWorkflowInvalid as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


__all__ = ("router",)
