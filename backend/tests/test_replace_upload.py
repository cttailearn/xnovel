"""replace=True 路径：覆盖同书名旧记录。"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SAMPLE_NOVEL = Path(
    r"C:\Users\cttai\Documents\测试-1.txt"
)


def _req(method, url, *, data=None):
    body = None
    headers = {}
    if data is not None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=20) as resp:
            text = resp.read().decode("utf-8", errors="replace")
            if not text:
                return resp.status, None
            try:
                return resp.status, json.loads(text)
            except json.JSONDecodeError:
                return resp.status, text
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(text) if text else None
        except json.JSONDecodeError:
            return e.code, text


@pytest.mark.skipif(not SAMPLE_NOVEL.exists(), reason="测试小说未提供")
def test_replace_removes_old(server):
    # 1) 先导入一次
    code, n1 = _req(
        "POST",
        f"{server}/novels/import-path",
        data={"path": str(SAMPLE_NOVEL), "title": "测试-覆盖"},
    )
    assert code == 201
    nid_1 = n1["id"]
    # 2) 等待解析完成
    for _ in range(60):
        code, d = _req("GET", f"{server}/novels/{nid_1}")
        if d["parse_status"] in {"ready", "failed"}:
            break
        time.sleep(2)
    assert d["parse_status"] == "ready"
    # 3) replace=true 再导入同书名
    code, n2 = _req(
        "POST",
        f"{server}/novels/import-path",
        data={"path": str(SAMPLE_NOVEL), "title": "测试-覆盖", "replace": True},
    )
    assert code == 201
    nid_2 = n2["id"]
    assert nid_2 != nid_1, "replace 应该返回新 id（旧的被删）"
    # 4) 老 id 应当 404
    code, _ = _req("GET", f"{server}/novels/{nid_1}")
    assert code == 404
    # 5) 新 id 应当处于 pending 或 ready
    code, d2 = _req("GET", f"{server}/novels/{nid_2}")
    assert code == 200
    assert d2["title"] == "测试-覆盖"


def test_replace_false_appends_suffix(server):
    # 不传 replace：默认追加 " (1)"
    code, n1 = _req(
        "POST",
        f"{server}/novels/import-path",
        data={"path": str(SAMPLE_NOVEL), "title": "测试-追加"},
    )
    assert code == 201
    code, n2 = _req(
        "POST",
        f"{server}/novels/import-path",
        data={"path": str(SAMPLE_NOVEL), "title": "测试-追加"},
    )
    assert code == 201
    # 第二个应该自动追加 (1)
    assert n2["title"] != n1["title"]


def test_models_default_counts(server):
    # 创建一个 llm 默认模型
    code, m1 = _req("POST", f"{server}/models", data={
        "name": f"pytest-llm-{int(time.time())}",
        "model_name": "x", "provider_type": "openai",
        "model_type": "llm", "is_default": True,
    })
    assert code in (200, 201)
    try:
        code, data = _req("GET", f"{server}/models")
        assert code == 200
        # 纯数组形式：默认至少存在一个 llm 默认模型
        assert isinstance(data, list)
        llm_defaults = [
            m for m in data
            if m.get("model_type") == "llm" and m.get("is_default")
        ]
        assert len(llm_defaults) >= 1
    finally:
        _req("DELETE", f"{server}/models/{m1['id']}")
