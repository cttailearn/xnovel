"""HTTP routes for model configuration management."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from schemas import (
    MODEL_TYPES,
    ModelConfigCreate,
    ModelConfigOut,
    ModelConfigTestResult,
    ModelConfigUpdate,
)
from services.model_configs import (
    ModelNotFound,
    ProviderConflict,
    ProviderNotFound,
    create_model,
    delete_model,
    get_model,
    list_models,
    test_model,
    update_model,
)

router = APIRouter(prefix="/models", tags=["models"])


@router.get("", response_model=list[ModelConfigOut], summary="列出模型配置")
def list_model_route(
    provider_id: int | None = Query(default=None, ge=1),
    model_type: str | None = Query(
        default=None,
        description="按模型类型过滤: llm / image / video / audio / embedding / multimodal",
    ),
    enabled_only: bool = Query(default=False),
) -> list[ModelConfigOut]:
    if model_type and model_type not in MODEL_TYPES:
        raise HTTPException(
            status_code=400, detail=f"不支持的模型类型: {model_type}"
        )
    return list_models(
        provider_id=provider_id,
        model_type=model_type,
        enabled_only=enabled_only,
    )


@router.post(
    "",
    response_model=ModelConfigOut,
    status_code=status.HTTP_201_CREATED,
    summary="新增模型配置",
)
def create_model_route(payload: ModelConfigCreate) -> ModelConfigOut:
    try:
        return create_model(payload)
    except ProviderNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProviderConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/{model_id}", response_model=ModelConfigOut, summary="查看模型配置详情")
def get_model_route(model_id: int) -> ModelConfigOut:
    try:
        return get_model(model_id)
    except ModelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/{model_id}", response_model=ModelConfigOut, summary="更新模型配置")
def update_model_route(
    model_id: int, payload: ModelConfigUpdate
) -> ModelConfigOut:
    try:
        return update_model(model_id, payload)
    except ModelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProviderNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProviderConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete(
    "/{model_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除模型配置",
)
def delete_model_route(model_id: int) -> None:
    try:
        delete_model(model_id)
    except ModelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/{model_id}/test",
    response_model=ModelConfigTestResult,
    summary="测试模型连通性",
)
def test_model_route(model_id: int) -> ModelConfigTestResult:
    try:
        return test_model(model_id)
    except ModelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProviderNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc