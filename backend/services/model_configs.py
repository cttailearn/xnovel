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
        id=row["id"],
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
    return {str(r["id"]): _row_to_out(r) for r in rows}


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
def _http_probe(
    url: str,
    headers: dict[str, str],
    method: str = "GET",
    body: dict[str, Any] | None = None,
    timeout: float = 8.0,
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
    try:
        parsed = json.loads(raw) if raw else None
        if isinstance(parsed, dict):
            sample = {"keys": list(parsed.keys())[:20]}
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

    if model.provider_type == "openai":
        url = f"{base_url}/chat/completions"
        body = {
            "model": model.model_name,
            "messages": [{"role": "user", "content": "ping"}],
            "max_tokens": 8,
            "stream": False,
            **model.parameters,
        }
        return _http_probe(url, headers=headers, method="POST", body=body)
    if model.provider_type == "anthropic":
        url = f"{base_url}/v1/messages"
        body = {
            "model": model.model_name,
            "max_tokens": 8,
            "messages": [{"role": "user", "content": "ping"}],
            **model.parameters,
        }
        return _http_probe(url, headers=headers, method="POST", body=body)

    # custom_http: ping the configured request_path so headers are exercised.
    path = (model.request_path or "/").strip() or "/"
    if not path.startswith("/"):
        path = "/" + path
    url = f"{base_url}{path}"
    body = {"model": model.model_name, **model.parameters}
    return _http_probe(url, headers=headers, method="POST", body=body)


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
            id=0,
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