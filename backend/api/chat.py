"""Ad-hoc chat 路由：供 AIPanel 直接调用 LLM。

不是 Skills 体系的一部分——这是"裸 chat completion"端点：
- 把前端 AIPanel 的对话消息原样转发到 model_configs 中配置的 LLM；
- 简单支持 system / user / assistant 三种 role；
- 不持久化历史、不加载素材库。
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from core.id_types import parse_model
from services.llm import LLMError, chat_completion

router = APIRouter(prefix="/chat", tags=["chat"])


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(..., min_length=1)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(..., min_length=1, max_length=64)
    model_id: str | None = Field(
        default=None,
        pattern=r"^mdl_\d+$",
        description="指定 model_configs 的公共 ID（形如 ``mdl_3``）；空走默认 llm",
    )
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: int = Field(default=2048, ge=64, le=8192)


class ChatResponse(BaseModel):
    content: str
    model_id: str | None = Field(default=None, description="模型公共 ID（形如 ``mdl_3``）")
    model_name: str | None
    elapsed_ms: int


@router.post(
    "/completions",
    response_model=ChatResponse,
    summary="Ad-hoc LLM chat（不做工具调用 / 不做历史持久化）",
)
def chat_completions_route(payload: ChatRequest) -> ChatResponse:
    import time

    from services.llm import resolve_model

    model_internal_id = parse_model(payload.model_id) if payload.model_id else None

    try:
        model = resolve_model(model_internal_id)
    except Exception as exc:
        # ModelNotFound 来自 services.model_configs
        from services.model_configs import ModelNotFound

        if isinstance(exc, ModelNotFound):
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        raise

    started = time.perf_counter()
    try:
        text = chat_completion(
            messages=[m.model_dump() for m in payload.messages],
            model_id=model_internal_id,
            temperature=payload.temperature,
            max_tokens=payload.max_tokens,
        )
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    return ChatResponse(
        content=text,
        model_id=model.id,
        model_name=model.name,
        elapsed_ms=elapsed_ms,
    )
