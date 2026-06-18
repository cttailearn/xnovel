"""CRUD + connectivity helpers for model_configs."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from core.db import db_session, get_connection
from schemas import (
    ModelConfigCreate,
    ModelConfigOut,
    ModelConfigTestResult,
    ModelConfigUpdate,
    utcnow_iso,
)
from services.providers import (
    ProviderConflict,
    ProviderNotFound,
    get_provider,
    _http_probe,
)

_MODEL_COLUMNS = (
    "id",
    "provider_id",
    "name",
    "model_type",
    "model_name",
    "request_path",
    "enabled",
    "is_default",
    "parameters",
    "extra_config",
    "remark",
    "created_at",
    "updated_at",
)

_JOIN_COLUMNS = (
    "id",
    "provider_id",
    "name",
    "model_type",
    "model_name",
    "request_path",
    "enabled",
    "is_default",
    "parameters",
    "extra_config",
    "remark",
    "created_at",
    "updated_at",
    "provider_name",
    "provider_type",
)

_JOIN_COLUMNS_SQL = (
    "m.id AS id, m.provider_id AS provider_id, m.name AS name, "
    "m.model_type AS model_type, m.model_name AS model_name, "
    "m.request_path AS request_path, m.enabled AS enabled, "
    "m.is_default AS is_default, m.parameters AS parameters, "
    "m.extra_config AS extra_config, m.remark AS remark, "
    "m.created_at AS created_at, m.updated_at AS updated_at, "
    "p.name AS provider_name, p.provider_type AS provider_type"
)


class ModelNotFound(LookupError):
    """Raised when the requested model config does not exist."""


# Re-export for callers
__all__ = [
    "ModelNotFound",
    "ProviderNotFound",
    "ProviderConflict",
    "list_models",
    "get_model",
    "create_model",
    "update_model",
    "delete_model",
    "test_model",
]


def _row_to_out(row: sqlite3.Row) -> ModelConfigOut:
    keys = row.keys()
    provider_name = row["provider_name"] if "provider_name" in keys else None
    provider_type = row["provider_type"] if "provider_type" in keys else None
    # The joined columns expose provider_type as a string; coerce to the schema union.
    if provider_type not in {"openai", "anthropic", "custom_http"}:
        provider_type = None
    return ModelConfigOut(
        id=row["id"],
        provider_id=row["provider_id"],
        name=row["name"],
        model_type=row["model_type"],
        model_name=row["model_name"],
        request_path=row["request_path"] or "",
        enabled=bool(row["enabled"]),
        is_default=bool(row["is_default"]),
        parameters=json.loads(row["parameters"] or "{}"),
        extra_config=json.loads(row["extra_config"] or "{}"),
        remark=row["remark"] or "",
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        provider_name=provider_name,
        provider_type=provider_type,
    )


def _ensure_provider_exists(provider_id: int) -> None:
    get_provider(provider_id)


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
    provider_id: int | None = None,
    model_type: str | None = None,
    enabled_only: bool = False,
) -> list[ModelConfigOut]:
    sql = (
        f"SELECT {_JOIN_COLUMNS_SQL} FROM model_configs m "
        "LEFT JOIN model_providers p ON p.id = m.provider_id"
    )
    clauses: list[str] = []
    params: list[Any] = []
    if provider_id is not None:
        clauses.append("m.provider_id = ?")
        params.append(provider_id)
    if model_type:
        clauses.append("m.model_type = ?")
        params.append(model_type)
    if enabled_only:
        clauses.append("m.enabled = 1")
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY m.id ASC"

    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_out(r) for r in rows]


def get_model(model_id: int) -> ModelConfigOut:
    with get_connection() as conn:
        row = conn.execute(
            f"SELECT {_JOIN_COLUMNS_SQL} FROM model_configs m "
            "LEFT JOIN model_providers p ON p.id = m.provider_id WHERE m.id = ?",
            (model_id,),
        ).fetchone()
    if row is None:
        raise ModelNotFound(f"model {model_id} not found")
    return _row_to_out(row)


def create_model(payload: ModelConfigCreate) -> ModelConfigOut:
    _ensure_provider_exists(payload.provider_id)
    now = utcnow_iso()
    try:
        with db_session() as conn:
            if payload.is_default:
                _clear_default_for_type(conn, payload.model_type)
            cursor = conn.execute(
                """
                INSERT INTO model_configs (
                    provider_id, name, model_type, model_name, request_path,
                    enabled, is_default, parameters, extra_config, remark,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload.provider_id,
                    payload.name,
                    payload.model_type,
                    payload.model_name,
                    payload.request_path,
                    int(payload.enabled),
                    int(payload.is_default),
                    json.dumps(payload.parameters, ensure_ascii=False),
                    json.dumps(payload.extra_config, ensure_ascii=False),
                    payload.remark,
                    now,
                    now,
                ),
            )
            new_id = cursor.lastrowid
    except sqlite3.IntegrityError as exc:
        raise ProviderConflict(f"模型名称已存在或违反约束: {exc}") from exc
    return get_model(new_id)


def update_model(model_id: int, payload: ModelConfigUpdate) -> ModelConfigOut:
    updates = payload.model_dump(exclude_unset=True)
    current = get_model(model_id)
    json_fields = {"parameters", "extra_config"}
    serialised: dict[str, Any] = {}
    for key, value in updates.items():
        if key in json_fields and value is not None:
            serialised[key] = json.dumps(value, ensure_ascii=False)
        else:
            serialised[key] = value

    if "provider_id" in serialised:
        _ensure_provider_exists(int(serialised["provider_id"]))

    target_type = serialised.get("model_type", current.model_type)

    if not serialised:
        return current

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
        raise ProviderConflict(f"更新失败: {exc}") from exc
    return get_model(model_id)


def delete_model(model_id: int) -> None:
    with db_session() as conn:
        cursor = conn.execute("DELETE FROM model_configs WHERE id = ?", (model_id,))
        if cursor.rowcount == 0:
            raise ModelNotFound(f"model {model_id} not found")


# ---------------------------------------------------------------------------
# Connectivity probing for a single model
# ---------------------------------------------------------------------------
def test_model(model_id: int) -> ModelConfigTestResult:
    model = get_model(model_id)
    provider = get_provider(model.provider_id)

    base_url = (provider.base_url or "").rstrip("/")
    if not base_url:
        return ModelConfigTestResult(ok=False, message="提供商 base_url 未配置")

    headers: dict[str, str] = dict(provider.extra_headers or {})
    if provider.api_key:
        if provider.provider_type == "anthropic":
            headers["x-api-key"] = provider.api_key
            headers.setdefault("anthropic-version", "2023-06-01")
        else:
            headers["Authorization"] = f"Bearer {provider.api_key}"

    if provider.provider_type == "openai":
        url = f"{base_url}/chat/completions"
        body = {
            "model": model.model_name,
            "messages": [{"role": "user", "content": "ping"}],
            "max_tokens": 8,
            "stream": False,
            **model.parameters,
        }
        probe = _http_probe(url, headers=headers, method="POST", body=body)
    elif provider.provider_type == "anthropic":
        url = f"{base_url}/v1/messages"
        body = {
            "model": model.model_name,
            "max_tokens": 8,
            "messages": [{"role": "user", "content": "ping"}],
            **model.parameters,
        }
        probe = _http_probe(url, headers=headers, method="POST", body=body)
    else:
        path = (model.request_path or "/").strip() or "/"
        if not path.startswith("/"):
            path = "/" + path
        url = f"{base_url}{path}"
        body = {"model": model.model_name, **model.parameters}
        method = "POST"
        probe = _http_probe(url, headers=headers, method=method, body=body)

    return ModelConfigTestResult(
        ok=probe.ok,
        status_code=probe.status_code,
        elapsed_ms=probe.elapsed_ms,
        message=probe.message,
        sample=probe.sample,
    )