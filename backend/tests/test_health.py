"""健康检查 / DB 自检。"""
from __future__ import annotations

import json
import urllib.request


def _get(base: str, path: str) -> tuple[int, dict | str]:
    with urllib.request.urlopen(f"{base}{path}", timeout=10) as r:
        body = r.read().decode("utf-8")
        try:
            return r.status, json.loads(body)
        except json.JSONDecodeError:
            return r.status, body


def test_root(server):
    code, data = _get(server, "/")
    assert code == 200
    assert data["message"].startswith("xnovel")


def test_health(server):
    code, data = _get(server, "/health")
    assert code == 200
    assert data["status"] == "ok"


def test_db_check_has_all_tables(server):
    code, data = _get(server, "/db-check")
    assert code == 200
    tables = set(data["tables"])
    for t in (
        "novels",
        "novel_chapters",
        "model_configs",
        "extraction_jobs",
        "extraction_blocks",
        "material_files",
        "skill_runs",
    ):
        assert t in tables, f"missing table: {t}"
