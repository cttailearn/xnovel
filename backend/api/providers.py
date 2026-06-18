"""HTTP routes for model provider management."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from schemas import (
    PROVIDER_TYPES,
    ProviderCreate,
    ProviderOut,
    ProviderTestResult,
    ProviderUpdate,
)
from services.providers import (
    ProviderConflict,
    ProviderNotFound,
    create_provider,
    delete_provider,
    get_provider,
    list_providers,
    test_provider,
    test_provider_payload,
    update_provider,
)

router = APIRouter(prefix="/providers", tags=["providers"])


@router.get("", response_model=list[ProviderOut], summary="列出模型提供商")
def list_provider_route(
    provider_type: str | None = Query(
        default=None,
        description="按类型过滤: openai / anthropic / custom_http",
    ),
    enabled_only: bool = Query(default=False),
) -> list[ProviderOut]:
    if provider_type and provider_type not in PROVIDER_TYPES:
        raise HTTPException(
            status_code=400, detail=f"不支持的提供商类型: {provider_type}"
        )
    return list_providers(provider_type=provider_type, enabled_only=enabled_only)


@router.post(
    "",
    response_model=ProviderOut,
    status_code=status.HTTP_201_CREATED,
    summary="新增模型提供商",
)
def create_provider_route(payload: ProviderCreate) -> ProviderOut:
    try:
        return create_provider(payload)
    except ProviderConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/{provider_id}", response_model=ProviderOut, summary="查看提供商详情")
def get_provider_route(provider_id: int) -> ProviderOut:
    try:
        return get_provider(provider_id)
    except ProviderNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/{provider_id}", response_model=ProviderOut, summary="更新提供商配置")
def update_provider_route(
    provider_id: int, payload: ProviderUpdate
) -> ProviderOut:
    try:
        return update_provider(provider_id, payload)
    except ProviderNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProviderConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete(
    "/{provider_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除提供商",
)
def delete_provider_route(provider_id: int) -> None:
    try:
        delete_provider(provider_id)
    except ProviderNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/{provider_id}/test",
    response_model=ProviderTestResult,
    summary="测试提供商连通性",
)
def test_provider_route(provider_id: int) -> ProviderTestResult:
    try:
        return test_provider(provider_id)
    except ProviderNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/test",
    response_model=ProviderTestResult,
    summary="在不保存的情况下测试候选提供商",
)
def test_provider_payload_route(payload: ProviderCreate) -> ProviderTestResult:
    return test_provider_payload(payload)