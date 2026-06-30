"""LLM 客户端：基于统一模型配置（model_configs）发起真实对话补全。

设计要点：
- 复用 ``services.model_configs`` 的协议适配（openai / anthropic / custom_http），
  不引入额外 SDK，全部走 urllib。
- 优先按 ``model_id`` 选择模型；若为 0 / None，则在所有 ``llm`` 类型中挑选
  ``is_default=1`` 的一项。
- 抽取与 Skills 引擎统一通过 ``chat_completion`` 调用，便于将来替换实现。
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Iterable

from core.config import LLM_REQUEST_TIMEOUT
from schemas import ModelConfigOut
from services.model_configs import (
    ModelNotFound,
    get_model,
    list_models_array,
)

# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------
class LLMError(RuntimeError):
    """LLM 调用失败。"""


class LLMAuthError(LLMError):
    """鉴权失败（401 / 403）。"""


class LLMRateLimit(LLMError):
    """触发限流（429）。"""


# ---------------------------------------------------------------------------
# 模型选择
# ---------------------------------------------------------------------------
def resolve_model(model_id: int | None) -> ModelConfigOut:
    """根据 ``model_id`` 解析模型配置。

    - ``model_id`` 为正整数：直接获取该 id 对应的模型。
    - ``model_id`` 为 0 / None：选取所有 ``llm`` 类型中第一个 ``is_default=1`` 的项。
    - 找不到则抛 ``ModelNotFound``。
    """
    if model_id:
        model = get_model(int(model_id))
        if model.model_type != "llm":
            raise LLMError(f"模型 {model.name} 类型为 {model.model_type}，非 llm")
        if not model.enabled:
            raise LLMError(f"模型 {model.name} 未启用")
        return model

    candidates = [m for m in list_models_array(model_type="llm", enabled_only=True)]
    defaults = [m for m in candidates if m.is_default]
    if defaults:
        return defaults[0]
    if candidates:
        return candidates[0]
    raise ModelNotFound("未找到可用的 LLM 模型，请先在「模型配置」中添加")


# ---------------------------------------------------------------------------
# 请求构造
# ---------------------------------------------------------------------------
def _build_headers(model: ModelConfigOut) -> dict[str, str]:
    headers: dict[str, str] = dict(model.extra_headers or {})
    if model.api_key:
        if model.provider_type == "anthropic":
            headers["x-api-key"] = model.api_key
            headers.setdefault("anthropic-version", "2023-06-01")
        else:
            headers["Authorization"] = f"Bearer {model.api_key}"
    return headers


def _build_request_body(
    model: ModelConfigOut,
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.4,
    max_tokens: int = 4096,
    json_mode: bool = False,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "model": model.model_name,
        "messages": messages,
        "temperature": temperature,
    }
    if max_tokens:
        if model.provider_type == "anthropic":
            base["max_tokens"] = max_tokens
        else:
            base["max_tokens"] = max_tokens

    if json_mode and model.provider_type in {"openai", "custom_http"}:
        base["response_format"] = {"type": "json_object"}

    if model.parameters:
        for key, value in model.parameters.items():
            base.setdefault(key, value)

    if extra:
        base.update(extra)
    return base


def _endpoint_for(model: ModelConfigOut) -> str:
    base_url = (model.base_url or "").rstrip("/")
    if not base_url:
        raise LLMError(f"模型 {model.name} 未配置 base_url")
    if model.provider_type == "openai":
        return f"{base_url}/chat/completions"
    if model.provider_type == "anthropic":
        return f"{base_url}/v1/messages"
    # custom_http
    path = (model.request_path or "/v1/chat/completions").strip() or "/"
    if not path.startswith("/"):
        path = "/" + path
    return f"{base_url}{path}"


# ---------------------------------------------------------------------------
# 响应解析
# ---------------------------------------------------------------------------
def _extract_text_openai_compat(payload: dict[str, Any]) -> str:
    choices = payload.get("choices") or []
    if not choices:
        raise LLMError("LLM 响应缺少 choices 字段")
    first = choices[0]
    message = first.get("message") or {}
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        # 兼容多模态：拼出所有 text 段
        parts = [
            seg.get("text", "")
            for seg in content
            if isinstance(seg, dict) and seg.get("type") in {"text", None}
        ]
        return "".join(parts)
    raise LLMError("LLM 响应 message.content 格式异常")


def _extract_text_anthropic(payload: dict[str, Any]) -> str:
    blocks = payload.get("content") or []
    parts: list[str] = []
    for blk in blocks:
        if isinstance(blk, dict) and blk.get("type") == "text":
            parts.append(blk.get("text", ""))
    if not parts and "completion" in payload:
        # 兼容旧式 completions 接口
        return str(payload.get("completion", ""))
    return "".join(parts)


def _extract_text_custom(payload: dict[str, Any]) -> str:
    if isinstance(payload, str):
        return payload
    if "content" in payload and isinstance(payload["content"], str):
        return payload["content"]
    if "text" in payload and isinstance(payload["text"], str):
        return payload["text"]
    if "output" in payload and isinstance(payload["output"], str):
        return payload["output"]
    if "choices" in payload:
        return _extract_text_openai_compat(payload)
    if "content" in payload and isinstance(payload["content"], list):
        return _extract_text_anthropic(payload)
    raise LLMError("自定义接口返回结构无法解析")


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
def chat_completion(
    messages: list[dict[str, str]],
    *,
    model_id: int | None = None,
    temperature: float = 0.4,
    max_tokens: int = 4096,
    json_mode: bool = False,
    extra: dict[str, Any] | None = None,
    timeout: float | None = None,
) -> str:
    """发起对话补全并返回文本。

    ``messages`` 形如 ``[{"role": "system|user|assistant", "content": "..."}]``。
    失败时抛 ``LLMError`` 子类。
    """
    model = resolve_model(model_id)
    body = _build_request_body(
        model,
        messages,
        temperature=temperature,
        max_tokens=max_tokens,
        json_mode=json_mode,
        extra=extra,
    )
    headers = _build_headers(model)
    url = _endpoint_for(model)
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers.setdefault("Content-Type", "application/json")

    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(
            request, timeout=timeout or LLM_REQUEST_TIMEOUT
        ) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body_text = ""
        try:
            body_text = exc.read().decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            body_text = str(exc)
        if exc.code in (401, 403):
            raise LLMAuthError(f"鉴权失败 HTTP {exc.code}: {body_text[:200]}") from exc
        if exc.code == 429:
            raise LLMRateLimit(f"触发限流 HTTP 429: {body_text[:200]}") from exc
        raise LLMError(
            f"HTTP {exc.code}: {body_text[:300] or exc.reason}"
        ) from exc
    except urllib.error.URLError as exc:
        raise LLMError(f"无法连接 LLM 服务: {exc.reason}") from exc

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    try:
        payload = json.loads(raw) if raw else {}
    except json.JSONDecodeError as exc:
        raise LLMError(f"LLM 响应非 JSON: {raw[:200]}") from exc

    if model.provider_type == "openai":
        text = _extract_text_openai_compat(payload)
    elif model.provider_type == "anthropic":
        text = _extract_text_anthropic(payload)
    else:
        text = _extract_text_custom(payload)

    if not text:
        raise LLMError(f"LLM 响应未包含文本内容，耗时 {elapsed_ms}ms")
    return text


def chat_completion_json(
    messages: list[dict[str, str]],
    *,
    model_id: int | None = None,
    temperature: float = 0.3,
    max_tokens: int = 4096,
    max_repair: int = 1,
) -> Any:
    """对话补全并解析 JSON。模型未能严格 JSON 时做一次轻量重试。"""
    try:
        text = chat_completion(
            messages,
            model_id=model_id,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=True,
        )
        return json.loads(_strip_code_fence(text))
    except (LLMError, json.JSONDecodeError) as exc:
        if max_repair <= 0:
            raise
        repair_messages: list[dict[str, str]] = list(messages) + [
            {
                "role": "assistant",
                "content": getattr(exc, "args", [str(exc)])[0]
                if isinstance(exc, LLMError)
                else str(exc),
            },
            {
                "role": "user",
                "content": (
                    "请将上一次的回答改写为严格的合法 JSON，不要包含任何额外说明文字或 Markdown "
                    "代码块标记。保持原字段与原意不变。"
                ),
            },
        ]
        return chat_completion_json(
            repair_messages,
            model_id=model_id,
            temperature=min(0.1, temperature),
            max_tokens=max_tokens,
            max_repair=max_repair - 1,
        )


def _strip_code_fence(text: str) -> str:
    """去除常见的 ```json ... ``` 包裹。"""
    s = text.strip()
    if s.startswith("```"):
        # 去掉首行围栏
        first_nl = s.find("\n")
        if first_nl != -1:
            s = s[first_nl + 1 :]
        if s.endswith("```"):
            s = s[:-3]
    return s.strip()


__all__: Iterable[str] = (
    "LLMError",
    "LLMAuthError",
    "LLMRateLimit",
    "chat_completion",
    "chat_completion_json",
    "resolve_model",
    "async_chat_completion",
    "async_chat_completion_json",
)


# ---------------------------------------------------------------------------
# 异步入口：把阻塞的 urllib 调用丢到线程池，避免阻塞事件循环
# ---------------------------------------------------------------------------
async def async_chat_completion(
    messages: list[dict[str, str]],
    *,
    model_id: int | None = None,
    temperature: float = 0.4,
    max_tokens: int = 4096,
    json_mode: bool = False,
    extra: dict[str, Any] | None = None,
    timeout: float | None = None,
) -> str:
    """``chat_completion`` 的 asyncio 包装。"""
    import asyncio

    return await asyncio.to_thread(
        chat_completion,
        messages,
        model_id=model_id,
        temperature=temperature,
        max_tokens=max_tokens,
        json_mode=json_mode,
        extra=extra,
        timeout=timeout,
    )


async def async_chat_completion_json(
    messages: list[dict[str, str]],
    *,
    model_id: int | None = None,
    temperature: float = 0.3,
    max_tokens: int = 4096,
    max_repair: int = 1,
) -> Any:
    """``chat_completion_json`` 的 asyncio 包装。"""
    import asyncio

    return await asyncio.to_thread(
        chat_completion_json,
        messages,
        model_id=model_id,
        temperature=temperature,
        max_tokens=max_tokens,
        max_repair=max_repair,
    )
