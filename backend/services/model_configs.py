"""CRUD + connectivity helpers for the unified model_configs table.

Each row in `model_configs` now owns its full connection settings
(base_url, api_key, provider_type, extra_headers, …) so callers no longer
need to keep a separate provider in sync with their models.
"""
from __future__ import annotations

import json
import sqlite3
import time
import urllib.error
import urllib.request
from typing import Any

from core.db import db_session, get_connection
from core.id_types import make_model
from schemas import (
    ModelConfigCreate,
    ModelConfigOut,
    ModelConfigTestResult,
    ModelConfigUpdate,
    mask_key,
    utcnow_iso,
)

_MODEL_COLUMNS: tuple[str, ...] = (
    "id",
    "name",
    "model_name",
    "base_url",
    "api_key",
    "provider_type",
    "model_type",
    "enabled",
    "extra_headers",
    "parameters",
    "extra_config",
    "request_path",
    "is_default",
    "remark",
    "created_at",
    "updated_at",
)
_MODEL_COLUMNS_SQL = ", ".join(_MODEL_COLUMNS)


class ModelNotFound(LookupError):
    """Raised when the requested model config does not exist."""


class ModelConflict(ValueError):
    """Raised on uniqueness violations (e.g. duplicate model name)."""


__all__ = [
    "ModelNotFound",
    "ModelConflict",
    "list_models",
    "get_model",
    "create_model",
    "update_model",
    "delete_model",
    "test_model",
]


def _row_to_out(row: sqlite3.Row) -> ModelConfigOut:
    api_key = row["api_key"] or ""
    return ModelConfigOut(
        id=make_model(row["id"]),
        name=row["name"],
        model_name=row["model_name"],
        base_url=row["base_url"] or "",
        api_key=api_key,
        api_key_masked=mask_key(api_key),
        provider_type=row["provider_type"],
        model_type=row["model_type"],
        enabled=bool(row["enabled"]),
        extra_headers=json.loads(row["extra_headers"] or "{}"),
        parameters=json.loads(row["parameters"] or "{}"),
        extra_config=json.loads(row["extra_config"] or "{}"),
        request_path=row["request_path"] or "",
        is_default=bool(row["is_default"]),
        remark=row["remark"] or "",
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _clear_default_for_type(
    conn: sqlite3.Connection, model_type: str, exclude_id: int | None = None
) -> None:
    """Unset the existing default for a given model_type so uniqueness is preserved."""
    if exclude_id is None:
        conn.execute(
            "UPDATE model_configs SET is_default = 0, updated_at = ? WHERE model_type = ?",
            (utcnow_iso(), model_type),
        )
    else:
        conn.execute(
            "UPDATE model_configs SET is_default = 0, updated_at = ? "
            "WHERE model_type = ? AND id <> ?",
            (utcnow_iso(), model_type, exclude_id),
        )


def list_models(
    provider_type: str | None = None,
    model_type: str | None = None,
    enabled_only: bool = False,
) -> dict[str, ModelConfigOut]:
    """List models as a dict keyed by model_id for fast lookup by callers."""
    sql = f"SELECT {_MODEL_COLUMNS_SQL} FROM model_configs"
    clauses: list[str] = []
    params: list[Any] = []
    if provider_type:
        clauses.append("provider_type = ?")
        params.append(provider_type)
    if model_type:
        clauses.append("model_type = ?")
        params.append(model_type)
    if enabled_only:
        clauses.append("enabled = 1")
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY id ASC"

    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return {make_model(r["id"]): _row_to_out(r) for r in rows}


def list_models_array(
    provider_type: str | None = None,
    model_type: str | None = None,
    enabled_only: bool = False,
) -> list[ModelConfigOut]:
    """List models as a plain list — convenience for callers that don't need a map."""
    return list(
        list_models(
            provider_type=provider_type,
            model_type=model_type,
            enabled_only=enabled_only,
        ).values()
    )


def get_model(model_id: int) -> ModelConfigOut:
    with get_connection() as conn:
        row = conn.execute(
            f"SELECT {_MODEL_COLUMNS_SQL} FROM model_configs WHERE id = ?",
            (model_id,),
        ).fetchone()
    if row is None:
        raise ModelNotFound(f"model {model_id} not found")
    return _row_to_out(row)


def create_model(payload: ModelConfigCreate) -> ModelConfigOut:
    now = utcnow_iso()
    try:
        with db_session() as conn:
            if payload.is_default:
                _clear_default_for_type(conn, payload.model_type)
            cursor = conn.execute(
                """
                INSERT INTO model_configs (
                    name, model_name, base_url, api_key, provider_type,
                    model_type, enabled, extra_headers, parameters, extra_config,
                    request_path, is_default, remark, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload.name,
                    payload.model_name,
                    payload.base_url,
                    payload.api_key,
                    payload.provider_type,
                    payload.model_type,
                    int(payload.enabled),
                    json.dumps(payload.extra_headers, ensure_ascii=False),
                    json.dumps(payload.parameters, ensure_ascii=False),
                    json.dumps(payload.extra_config, ensure_ascii=False),
                    payload.request_path,
                    int(payload.is_default),
                    payload.remark,
                    now,
                    now,
                ),
            )
            new_id = cursor.lastrowid
    except sqlite3.IntegrityError as exc:
        raise ModelConflict(f"模型名称已存在或违反约束: {exc}") from exc
    return get_model(new_id)


def update_model(model_id: int, payload: ModelConfigUpdate) -> ModelConfigOut:
    updates = payload.model_dump(exclude_unset=True)
    current = get_model(model_id)
    json_fields = {"extra_headers", "parameters", "extra_config"}
    serialised: dict[str, Any] = {}
    for key, value in updates.items():
        if key in json_fields and value is not None:
            serialised[key] = json.dumps(value, ensure_ascii=False)
        else:
            serialised[key] = value

    if not serialised:
        return current

    target_type = serialised.get("model_type", current.model_type)

    assignments = ", ".join(f"{col} = ?" for col in serialised)
    params: list[Any] = list(serialised.values())
    params.extend([utcnow_iso(), model_id])

    try:
        with db_session() as conn:
            if serialised.get("is_default"):
                _clear_default_for_type(
                    conn, target_type, exclude_id=model_id  # type: ignore[arg-type]
                )
            cursor = conn.execute(
                f"UPDATE model_configs SET {assignments}, updated_at = ? WHERE id = ?",
                params,
            )
            if cursor.rowcount == 0:
                raise ModelNotFound(f"model {model_id} not found")
    except sqlite3.IntegrityError as exc:
        raise ModelConflict(f"更新失败: {exc}") from exc
    return get_model(model_id)


def delete_model(model_id: int) -> None:
    with db_session() as conn:
        cursor = conn.execute("DELETE FROM model_configs WHERE id = ?", (model_id,))
        if cursor.rowcount == 0:
            raise ModelNotFound(f"model {model_id} not found")


# ---------------------------------------------------------------------------
# Connectivity probing
# ---------------------------------------------------------------------------
# 探测分两步：先按 provider_type 选择"请求协议"（url/body），再按 provider_type
# 选择"响应解析器"。这样如果未来某模型接 anthropic 协议、返回的却是 OpenAI 形态，
# 只需要替换响应解析器即可，请求构造层不会动。

# 提示词刻意取最短的 ``hi``：减少模型在"思考"阶段的 token 消耗，避免把
# ``max_tokens`` 预算全部花在 thinking 块上、留不下正文。
_TEST_MESSAGES = [{"role": "user", "content": "hi"}]
# 256 给思考 + 正文都留出余量；deepseek 等启用 extended thinking 的代理会在
# ``max_tokens`` 内同时塞 ``thinking`` 和 ``text`` 块，64 经常只够思考。
_TEST_MAX_TOKENS = 256


def _build_request_for_provider(
    model: ModelConfigOut, base_url: str
) -> tuple[str, dict[str, Any]]:
    """按 ``provider_type`` 构造对应协议的请求体。

    返回 ``(url, body)``。
    - ``anthropic`` → Messages API（``/v1/messages``，必须 ``max_tokens``）
    - ``openai``    → Chat Completions（``/chat/completions``，``stream=false``）
    - 其它          → 自定义 HTTP（使用 ``request_path``）
    """
    if model.provider_type == "anthropic":
        url = f"{base_url}/v1/messages"
        body: dict[str, Any] = {
            "model": model.model_name,
            "max_tokens": _TEST_MAX_TOKENS,
            "messages": list(_TEST_MESSAGES),
            **model.parameters,
        }
        return url, body

    if model.provider_type == "openai":
        url = f"{base_url}/chat/completions"
        body = {
            "model": model.model_name,
            "messages": list(_TEST_MESSAGES),
            "max_tokens": _TEST_MAX_TOKENS,
            "stream": False,
            **model.parameters,
        }
        return url, body

    # 其它全部走自定义 HTTP：按配置的 request_path 发 POST
    path = (model.request_path or "/").strip() or "/"
    if not path.startswith("/"):
        path = "/" + path
    url = f"{base_url}{path}"
    body = {"model": model.model_name, **model.parameters}
    return url, body


def _parse_reply_for_provider(
    provider_type: str, payload: dict[str, Any]
) -> tuple[str, str, dict[str, Any] | None]:
    """按 ``provider_type`` 选择对应的响应解析协议。

    返回 ``(text, thinking, debug)``：
    - ``text``      → 用户可见的正文（``text`` 块）
    - ``thinking``  → 模型的推理/思考内容（``thinking`` 块），与正文分开
    - ``debug``     → 仅当正文为空时携带原始形态，便于排查
    """
    if provider_type == "anthropic":
        return _parse_anthropic_reply(payload)
    if provider_type == "openai":
        return _parse_openai_reply(payload)
    return _parse_custom_reply(payload)


def _parse_anthropic_reply(
    payload: dict[str, Any]
) -> tuple[str, str, dict[str, Any] | None]:
    """Anthropic Messages 响应解析。

    把 ``text`` 块与 ``thinking`` 块分开返回，便于前端区分正文与思考过程。
    兼容 ``content`` 为字符串、数组（含 text/thinking/未知 type）的情况。
    """
    if not payload:
        return "", "", None

    raw_content = payload.get("content")
    if isinstance(raw_content, str) and raw_content.strip():
        return raw_content.strip(), "", None
    if isinstance(raw_content, list) and raw_content:
        text_parts: list[str] = []
        thinking_parts: list[str] = []
        block_types: list[str] = []
        for blk in raw_content:
            if not isinstance(blk, dict):
                continue
            btype = blk.get("type")
            block_types.append(str(btype))
            if btype == "text":
                seg_text = blk.get("text")
                if isinstance(seg_text, str):
                    text_parts.append(seg_text)
            elif btype == "thinking":
                # Anthropic 扩展思考块的字段名是 ``thinking``（不是 ``text``），
                # 兼容部分代理只填 ``text`` 的情况。
                seg_text = blk.get("thinking")
                if not isinstance(seg_text, str):
                    seg_text = blk.get("text")
                if isinstance(seg_text, str):
                    thinking_parts.append(seg_text)
            elif isinstance(blk.get("text"), str):
                # 兜底：未知 type 仍有 text 字段
                text_parts.append(blk["text"])
        text_joined = "".join(text_parts).strip()
        thinking_joined = "".join(thinking_parts).strip()
        if text_joined or thinking_joined:
            return text_joined, thinking_joined, None
        return "", "", {"protocol": "anthropic", "content_kind": "list",
                        "block_types": block_types}
    return "", "", {"protocol": "anthropic",
                    "content_kind": type(raw_content).__name__}


def _parse_openai_reply(
    payload: dict[str, Any]
) -> tuple[str, str, dict[str, Any] | None]:
    """OpenAI Chat Completions 响应解析。

    兼容 ``choices[0].message.content``（字符串 / 多模态数组）以及 DeepSeek-R1
    风格放在 ``choices[0].message.reasoning_content`` 的思考字段。
    """
    if not payload:
        return "", "", None

    choices = payload.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0] if isinstance(choices[0], dict) else {}
        message = first.get("message") or {}
        text = message.get("content")
        thinking = ""
        # DeepSeek-R1 / 兼容代理常把思考放在 reasoning_content 字段
        rc = message.get("reasoning_content")
        if isinstance(rc, str):
            thinking = rc.strip()

        if isinstance(text, str) and text.strip():
            return text.strip(), thinking, None
        if isinstance(text, list):
            joined = "".join(
                seg.get("text", "")
                for seg in text
                if isinstance(seg, dict) and seg.get("type") in {"text", None}
            ).strip()
            if joined:
                return joined, thinking, None
        return "", thinking, {"protocol": "openai", "reason": "no_text_in_choices"}

    return "", "", {"protocol": "openai", "reason": "no_choices_field",
                    "keys": list(payload.keys())[:20]}


def _parse_custom_reply(
    payload: dict[str, Any]
) -> tuple[str, str, dict[str, Any] | None]:
    """自定义 HTTP 响应解析：依次尝试常见字段。"""
    if not payload:
        return "", "", None

    # 优先尝试 OpenAI / Anthropic 形态（避免常见代理被误归类为"自定义"）
    text, thinking, _ = _parse_openai_reply(payload)
    if text or thinking:
        return text, thinking, None
    text, thinking, _ = _parse_anthropic_reply(payload)
    if text or thinking:
        return text, thinking, None

    # 再尝试通用字段
    for key in ("content", "text", "output", "reply", "message", "completion"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip(), "", None

    return "", "", {"protocol": "custom", "keys": list(payload.keys())[:20]}


def _http_probe(
    url: str,
    headers: dict[str, str],
    method: str = "GET",
    body: dict[str, Any] | None = None,
    timeout: float = 8.0,
    provider_type: str | None = None,
) -> ModelConfigTestResult:
    """Synchronous HTTP probe using urllib so we don't pull in extra deps."""
    data: bytes | None = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers = {**headers, "Content-Type": "application/json"}

    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            elapsed = int((time.perf_counter() - started) * 1000)
            status = response.status
            raw = response.read(4096).decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        elapsed = int((time.perf_counter() - started) * 1000)
        raw = ""
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            raw = str(exc)
        return ModelConfigTestResult(
            ok=False,
            status_code=exc.code,
            elapsed_ms=elapsed,
            message=f"HTTP {exc.code}",
            sample={"body": raw[:512]},
        )
    except urllib.error.URLError as exc:
        elapsed = int((time.perf_counter() - started) * 1000)
        return ModelConfigTestResult(
            ok=False,
            status_code=None,
            elapsed_ms=elapsed,
            message=f"无法连接: {exc.reason}",
        )
    except Exception as exc:  # noqa: BLE001
        elapsed = int((time.perf_counter() - started) * 1000)
        return ModelConfigTestResult(
            ok=False,
            status_code=None,
            elapsed_ms=elapsed,
            message=f"请求异常: {exc}",
        )

    sample: dict[str, Any] | None = None
    content = ""
    thinking = ""
    try:
        parsed = json.loads(raw) if raw else None
        if isinstance(parsed, dict):
            sample = {"keys": list(parsed.keys())[:20]}
            if provider_type is not None:
                content, thinking, debug = _parse_reply_for_provider(
                    provider_type, parsed
                )
                if not content and debug is not None:
                    sample["reply_debug"] = debug
        elif isinstance(parsed, list):
            sample = {"count": len(parsed), "first": parsed[:3]}
        else:
            sample = {"body": raw[:256]}
    except json.JSONDecodeError:
        sample = {"body": raw[:256]}

    return ModelConfigTestResult(
        ok=200 <= status < 400,
        status_code=status,
        elapsed_ms=elapsed,
        message="连接成功" if 200 <= status < 400 else f"HTTP {status}",
        content=content,
        thinking=thinking,
        sample=sample,
    )


def _build_headers_for_model(model: ModelConfigOut) -> dict[str, str]:
    headers: dict[str, str] = dict(model.extra_headers or {})
    if model.api_key:
        if model.provider_type == "anthropic":
            headers["x-api-key"] = model.api_key
            headers.setdefault("anthropic-version", "2023-06-01")
        else:
            headers["Authorization"] = f"Bearer {model.api_key}"
    return headers


def _probe_for_model(
    model: ModelConfigOut,
    headers: dict[str, str],
) -> ModelConfigTestResult:
    base_url = (model.base_url or "").rstrip("/")
    if not base_url:
        return ModelConfigTestResult(ok=False, message="base_url 未配置")

    # 按 provider_type 选定协议后构造请求，再交给通用 HTTP 探测执行。
    url, body = _build_request_for_provider(model, base_url)
    return _http_probe(
        url,
        headers=headers,
        method="POST",
        body=body,
        provider_type=model.provider_type,
    )


def test_model(
    model_id: int | None = None,
    payload: ModelConfigCreate | None = None,
) -> ModelConfigTestResult:
    """Probe connectivity for either a saved model or a candidate payload.

    - ``model_id`` 提供时：从数据库读取已保存的模型配置进行测试。
    - 否则按 ``payload`` 字段直接测试候选配置，不会持久化。
    """
    if model_id is not None:
        model = get_model(model_id)
    else:
        assert payload is not None, "model_id 与 payload 必须至少提供一个"
        model = ModelConfigOut(
            id="mdl_0",  # 仅作占位（未持久化）
            name=payload.name,
            model_name=payload.model_name,
            base_url=payload.base_url,
            api_key=payload.api_key,
            provider_type=payload.provider_type,
            model_type=payload.model_type,
            enabled=payload.enabled,
            extra_headers=payload.extra_headers,
            parameters=payload.parameters,
            extra_config=payload.extra_config,
            request_path=payload.request_path,
            is_default=payload.is_default,
            remark=payload.remark,
            created_at="",
            updated_at="",
        )
    headers = _build_headers_for_model(model)
    return _probe_for_model(model, headers)