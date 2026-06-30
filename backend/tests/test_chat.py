"""Ad-hoc chat 路由。"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _req(method, url, *, data=None):
    body = None
    headers = {}
    if data is not None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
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


def test_chat_without_llm_returns_400(server):
    """没有可用 LLM 时，前端调用应得到 400 + 清晰错误。"""
    code, data = _req(
        "POST",
        f"{server}/chat/completions",
        data={
            "messages": [{"role": "user", "content": "hi"}],
        },
    )
    # 没有 LLM → 400（ModelNotFound）
    assert code == 400
    assert data and "detail" in data


def test_chat_validates_messages(server):
    """messages 至少要有 1 条。"""
    code, data = _req("POST", f"{server}/chat/completions", data={"messages": []})
    # Pydantic validation 422
    assert code == 422


def test_chat_validates_role(server):
    code, data = _req(
        "POST",
        f"{server}/chat/completions",
        data={"messages": [{"role": "hacker", "content": "x"}]},
    )
    assert code == 422
