"""CRUD + connectivity helpers for model_providers."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from core.db import db_session, get_connection
from schemas import (
    ProviderCreate,
    ProviderOut,
    ProviderTestResult,
    ProviderUpdate,
    mask_key,
    utcnow_iso,
)

_PROVIDER_COLUMNS = (
    "id",
    "name",
    "provider_type",
    "base_url",
    "api_key",
    "enabled",
    "extra_headers",
    "extra_config",
    "remark",
    "created_at",
    "updated_at",
)
_PROVIDER_COLUMNS_SQL = ", ".join(_PROVIDER_COLUMNS)


class ProviderNotFound(LookupError):
    """Raised when the requested provider does not exist."""


class ProviderConflict(ValueError):
    """Raised on uniqueness violations (e.g. duplicate provider name)."""


def _row_to_out(row: sqlite3.Row) -> ProviderOut:
    api_key = row["api_key"] or ""
    return ProviderOut(
        id=row["id"],
        name=row["name"],
        provider_type=row["provider_type"],
        base_url=row["base_url"] or "",
        api_key=api_key,
        api_key_masked=mask_key(api_key),
        enabled=bool(row["enabled"]),
        extra_headers=json.loads(row["extra_headers"] or "{}"),
        extra_config=json.loads(row["extra_config"] or "{}"),
        remark=row["remark"] or "",
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_providers(
    provider_type: str | None = None,
    enabled_only: bool = False,
) -> list[ProviderOut]:
    sql = f"SELECT {_PROVIDER_COLUMNS_SQL} FROM model_providers"
    clauses: list[str] = []
    params: list[Any] = []
    if provider_type:
        clauses.append("provider_type = ?")
        params.append(provider_type)
    if enabled_only:
        clauses.append("enabled = 1")
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY id ASC"

    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_out(r) for r in rows]


def get_provider(provider_id: int) -> ProviderOut:
    with get_connection() as conn:
        row = conn.execute(
            f"SELECT {_PROVIDER_COLUMNS_SQL} FROM model_providers WHERE id = ?",
            (provider_id,),
        ).fetchone()
    if row is None:
        raise ProviderNotFound(f"provider {provider_id} not found")
    return _row_to_out(row)


def create_provider(payload: ProviderCreate) -> ProviderOut:
    now = utcnow_iso()
    try:
        with db_session() as conn:
            cursor = conn.execute(
                """
                INSERT INTO model_providers (
                    name, provider_type, base_url, api_key, enabled,
                    extra_headers, extra_config, remark, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload.name,
                    payload.provider_type,
                    payload.base_url,
                    payload.api_key,
                    int(payload.enabled),
                    json.dumps(payload.extra_headers, ensure_ascii=False),
                    json.dumps(payload.extra_config, ensure_ascii=False),
                    payload.remark,
                    now,
                    now,
                ),
            )
            new_id = cursor.lastrowid
    except sqlite3.IntegrityError as exc:
        raise ProviderConflict(f"提供商名称已存在或违反约束: {exc}") from exc
    return get_provider(new_id)


def update_provider(provider_id: int, payload: ProviderUpdate) -> ProviderOut:
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return get_provider(provider_id)

    json_fields = {"extra_headers", "extra_config"}
    serialised: dict[str, Any] = {}
    for key, value in updates.items():
        if key in json_fields and value is not None:
            serialised[key] = json.dumps(value, ensure_ascii=False)
        else:
            serialised[key] = value

    assignments = ", ".join(f"{col} = ?" for col in serialised)
    params: list[Any] = list(serialised.values())
    params.extend([utcnow_iso(), provider_id])

    try:
        with db_session() as conn:
            cursor = conn.execute(
                f"UPDATE model_providers SET {assignments}, updated_at = ? WHERE id = ?",
                params,
            )
            if cursor.rowcount == 0:
                raise ProviderNotFound(f"provider {provider_id} not found")
    except sqlite3.IntegrityError as exc:
        raise ProviderConflict(f"更新失败: {exc}") from exc
    return get_provider(provider_id)


def delete_provider(provider_id: int) -> None:
    with db_session() as conn:
        cursor = conn.execute(
            "DELETE FROM model_providers WHERE id = ?", (provider_id,)
        )
        if cursor.rowcount == 0:
            raise ProviderNotFound(f"provider {provider_id} not found")


# ---------------------------------------------------------------------------
# Connectivity probing
# ---------------------------------------------------------------------------
def _http_probe(
    url: str,
    headers: dict[str, str],
    method: str = "GET",
    body: dict[str, Any] | None = None,
    timeout: float = 8.0,
) -> ProviderTestResult:
    """Synchronous HTTP probe using urllib so we don't pull in extra deps."""
    import time
    import urllib.error
    import urllib.request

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
        return ProviderTestResult(
            ok=False,
            status_code=exc.code,
            elapsed_ms=elapsed,
            message=f"HTTP {exc.code}",
            sample={"body": raw[:512]},
        )
    except urllib.error.URLError as exc:
        elapsed = int((time.perf_counter() - started) * 1000)
        return ProviderTestResult(
            ok=False,
            status_code=None,
            elapsed_ms=elapsed,
            message=f"无法连接: {exc.reason}",
        )
    except Exception as exc:  # noqa: BLE001
        elapsed = int((time.perf_counter() - started) * 1000)
        return ProviderTestResult(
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

    return ProviderTestResult(
        ok=200 <= status < 400,
        status_code=status,
        elapsed_ms=elapsed,
        message="连接成功" if 200 <= status < 400 else f"HTTP {status}",
        sample=sample,
    )


def test_provider(provider_id: int) -> ProviderTestResult:
    """Probe a saved provider using its declared base_url + api_key."""
    provider = get_provider(provider_id)
    base_url = (provider.base_url or "").rstrip("/")
    if not base_url:
        return ProviderTestResult(ok=False, message="base_url 未配置")

    headers: dict[str, str] = dict(provider.extra_headers or {})
    if provider.api_key:
        if provider.provider_type == "anthropic":
            headers["x-api-key"] = provider.api_key
            headers.setdefault("anthropic-version", "2023-06-01")
        else:
            headers["Authorization"] = f"Bearer {provider.api_key}"

    # OpenAI/Anthropic both expose /models; custom_http just pings the base URL.
    if provider.provider_type in {"openai", "anthropic"}:
        probe_path = "/models" if provider.provider_type == "openai" else "/v1/models"
        url = f"{base_url}{probe_path}"
    else:
        url = base_url

    return _http_probe(url, headers=headers)


def test_provider_payload(payload: ProviderCreate) -> ProviderTestResult:
    """Probe a candidate provider without persisting it."""
    base_url = (payload.base_url or "").rstrip("/")
    if not base_url:
        return ProviderTestResult(ok=False, message="base_url 未配置")

    headers: dict[str, str] = dict(payload.extra_headers or {})
    if payload.api_key:
        if payload.provider_type == "anthropic":
            headers["x-api-key"] = payload.api_key
            headers.setdefault("anthropic-version", "2023-06-01")
        else:
            headers["Authorization"] = f"Bearer {payload.api_key}"

    if payload.provider_type in {"openai", "anthropic"}:
        probe_path = "/models" if payload.provider_type == "openai" else "/v1/models"
        url = f"{base_url}{probe_path}"
    else:
        url = base_url
    return _http_probe(url, headers=headers)