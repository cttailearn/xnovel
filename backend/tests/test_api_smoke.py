"""端到端 smoke 测试：覆盖 novels / model_configs / extraction / skills 几个核心路径。"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

import pytest

# 测试用小说文件（可放到 tests/fixtures/ 下；这里借本机路径）
SAMPLE_NOVEL = Path(
    os.environ.get(
        "XNOVEL_SAMPLE_NOVEL",
        r"C:\Users\cttai\Documents\测试-1.txt",
    )
)


def _req(
    method: str,
    url: str,
    *,
    data=None,
    headers=None,
    timeout: float = 30.0,
):
    if data is not None and not isinstance(data, (bytes, str)):
        data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        headers = {**(headers or {}), "Content-Type": "application/json"}
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", errors="replace")
            try:
                return r.status, json.loads(body) if body else None
            except json.JSONDecodeError:
                return r.status, body
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(body) if body else None
        except json.JSONDecodeError:
            return e.code, body


@pytest.mark.skipif(not SAMPLE_NOVEL.exists(), reason="测试小说未提供")
def test_upload_then_parse(server):
    code, novel = _req(
        "POST",
        f"{server}/novels/import-path",
        data={"path": str(SAMPLE_NOVEL), "title": "pytest-测试"},
    )
    assert code == 201, novel
    nid = novel["id"]
    # import-path 不会自动触发解析，这里手动 reparse
    code, detail = _req("GET", f"{server}/novels/{nid}")
    assert code == 200
    # status 可能是 pending / parsing / ready（按竞态）
    assert detail["parse_status"] in {"pending", "parsing", "ready"}
    # 等几秒看解析是否完成
    import time

    d = detail
    for _ in range(60):
        code, d = _req("GET", f"{server}/novels/{nid}")
        if d["parse_status"] == "ready":
            break
        if d["parse_status"] == "failed":
            pytest.fail(f"parse failed: {d['parse_error']}")
        time.sleep(2)
    assert d["parse_status"] == "ready"
    assert d["chapter_count"] > 100  # 19.4MB 小说 2000+ 章
    # 搜一个常见字（urllib 不自动 encode query，需手动 quote）
    import urllib.parse
    qs = urllib.parse.urlencode({"q": "陈远", "limit": 5})
    code, hits = _req("GET", f"{server}/novels/{nid}/search?{qs}")
    assert code == 200
    assert len(hits) >= 1


def test_model_list_default_returns_envelope(server):
    """默认响应是纯 JSON 数组（最 RESTful），前端可直接遍历渲染。"""
    code, data = _req("GET", f"{server}/models")
    assert code == 200
    assert isinstance(data, list)
    # 数组里每一项都应包含必要的字段
    if data:
        item = data[0]
        assert "id" in item
        assert "name" in item
        assert "model_name" in item
        assert "provider_type" in item
        assert "model_type" in item
        assert "is_default" in item
        assert "api_key_masked" in item


def test_model_list_as_dict_keeps_legacy(server):
    code, data = _req("GET", f"{server}/models?as_dict=true")
    assert code == 200
    assert isinstance(data, dict)


def test_extraction_invalid_novel_returns_404(server):
    code, err = _req(
        "POST", f"{server}/extraction/jobs", data={"novel_id": "nov_99999"}
    )
    assert code == 404


def test_extraction_rejects_malformed_public_id(server):
    """非法前缀必须返回 422（字段 pattern 校验），而不是 404。"""
    code, err = _req(
        "POST", f"{server}/extraction/jobs", data={"novel_id": "bad_1"}
    )
    assert code == 422


def test_extraction_rejects_bare_int_novel_id(server):
    """裸 int 不再被接受（破坏性变更）。"""
    code, err = _req(
        "POST", f"{server}/extraction/jobs", data={"novel_id": 1}
    )
    assert code == 422


def test_skills_validation_rejects_missing_required(server):
    code, err = _req(
        "POST",
        f"{server}/skills/run",
        data={
            "skill_id": "canon_continue",
            "novel_ids": ["nov_1"],
            "inputs": {},  # 缺 start_point（必填）
        },
    )
    assert code == 400
    assert "缺少必填项" in err["detail"]


def test_skills_validation_rejects_out_of_range(server):
    code, err = _req(
        "POST",
        f"{server}/skills/run",
        data={
            "skill_id": "canon_continue",
            "novel_ids": ["nov_1"],
            "inputs": {
                "start_point": "第 100 章",
                "chapter_count": "9999",  # 超过 max=200
                "target_chapter_word_count": "1500",
            },
        },
    )
    assert code == 400
    assert "不能大于" in err["detail"] or "不能小于" in err["detail"]


def test_skills_rejects_malformed_novel_id(server):
    code, err = _req(
        "POST",
        f"{server}/skills/run",
        data={
            "skill_id": "canon_continue",
            "novel_ids": ["book_1"],  # 错前缀
            "inputs": {"start_point": "x"},
        },
    )
    assert code == 422


def test_model_create_returns_public_id(server):
    """创建模型后，响应里的 id 必须是 ``mdl_<int>``。"""
    import time
    name = f"pytest-mdl-{int(time.time())}"
    code, m = _req(
        "POST",
        f"{server}/models",
        data={
            "name": name,
            "model_name": "x",
            "provider_type": "openai",
            "model_type": "llm",
        },
    )
    try:
        assert code in (200, 201), m
        assert isinstance(m["id"], str)
        assert m["id"].startswith("mdl_")
        # 路径参数也应接受 public_id 形式
        code, detail = _req("GET", f"{server}/models/{m['id']}")
        assert code == 200
        assert detail["id"] == m["id"]
    finally:
        _req("DELETE", f"{server}/models/{m['id']}")


def test_model_rejects_bare_int_path(server):
    code, _ = _req("GET", f"{server}/models/1")
    assert code == 422
