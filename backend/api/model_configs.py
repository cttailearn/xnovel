"""HTTP routes for the unified model configuration module.

Provides CRUD + connectivity testing for `model_configs`. Each row owns its
connection settings (base_url, api_key, provider_type, extra_headers, …),
so there is no separate `/providers` resource anymore.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from core.id_types import ModelIdPath, parse_model
from schemas import (
    MODEL_TYPES,
    PROVIDER_TYPES,
    ModelConfigCreate,
    ModelConfigOut,
    ModelConfigTestRequest,
    ModelConfigTestResult,
    ModelConfigUpdate,
)
from services.model_configs import (
    ModelConflict,
    ModelNotFound,
    create_model,
    delete_model,
    get_model,
    list_models,
    test_model,
    update_model,
)

router = APIRouter(prefix="/models", tags=["models"])


@router.get(
    "",
    # 纯数组形式（最 RESTful），前端直接遍历渲染；
    # 加 ?as_dict=true 时退回 dict[str, ModelConfigOut]，便于老前端按 id 查表
    response_model=None,
    summary="列出模型配置（默认返回纯 JSON 数组；?as_dict=true 退回 dict 形式）",
)
def list_model_route(
    provider_type: str | None = Query(
        default=None,
        description="按接口类型过滤: openai / anthropic / custom_http",
    ),
    model_type: str | None = Query(
        default=None,
        description="按模型类型过滤: llm / image / video / audio / embedding / multimodal",
    ),
    enabled_only: bool = Query(default=False),
    as_dict: bool = Query(
        default=False,
        description="为 true 时按 public_id 索引返回 dict，便于老前端按 id 直接查表",
    ),
):
    if provider_type and provider_type not in PROVIDER_TYPES:
        raise HTTPException(
            status_code=400, detail=f"不支持的接口类型: {provider_type}"
        )
    if model_type and model_type not in MODEL_TYPES:
        raise HTTPException(
            status_code=400, detail=f"不支持的模型类型: {model_type}"
        )
    models = list_models(
        provider_type=provider_type,
        model_type=model_type,
        enabled_only=enabled_only,
    )
    if as_dict:
        return models
    return list(models.values())


@router.post(
    "",
    response_model=ModelConfigOut,
    status_code=status.HTTP_201_CREATED,
    summary="新增模型配置",
)
def create_model_route(payload: ModelConfigCreate) -> ModelConfigOut:
    try:
        return create_model(payload)
    except ModelConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get(
    "/{model_id}",
    response_model=ModelConfigOut,
    summary="查看模型配置详情",
)
def get_model_route(model_id: ModelIdPath) -> ModelConfigOut:
    try:
        return get_model(parse_model(model_id))
    except ModelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put(
    "/{model_id}",
    response_model=ModelConfigOut,
    summary="更新模型配置",
)
def update_model_route(
    model_id: ModelIdPath, payload: ModelConfigUpdate
) -> ModelConfigOut:
    try:
        return update_model(parse_model(model_id), payload)
    except ModelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ModelConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete(
    "/{model_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    summary="删除模型配置",
)
def delete_model_route(model_id: ModelIdPath) -> None:
    try:
        delete_model(parse_model(model_id))
    except ModelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/test",
    response_model=ModelConfigTestResult,
    summary="测试已保存模型的连通性",
    description=(
        "请求体只传 ``model_id``（公共 ID ``mdl_<int>``），后端从数据库加载"
        "该模型的连接配置，发起一次轻量探测并返回 ``ok`` / ``status_code`` / "
        "``elapsed_ms`` / ``message``。"
    ),
)
def test_model_route(payload: ModelConfigTestRequest) -> ModelConfigTestResult:
    try:
        return test_model(model_id=parse_model(payload.model_id))
    except ModelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
