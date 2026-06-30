"""_safe_format 单元测试。"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from services.extraction_prompts import _safe_format  # noqa: E402


def test_basic_substitution():
    out = _safe_format("Hello {name}", name="Tom")
    assert out == "Hello Tom"


def test_escaped_braces_preserved():
    out = _safe_format("JSON: {{a: {x}}}", x="1")
    assert out == "JSON: {a: 1}"


def test_value_with_braces_does_not_break():
    out = _safe_format("Hi {name}, code: {{ {v} }}", name="Tom", v="if (x) { return; }")
    assert "Hi Tom" in out
    # 模板 `{{` 还原为 `{`、原值的 `{` 也保留为字面，所以出现两次 `{`
    assert "if (x) { return; }" in out
    assert out.count("{") == 2  # 一个来自 {{ 一个来自 value
    assert out.count("}") == 2


def test_unknown_placeholder_left_intact():
    # 模板里有未传入的 {unknown} 占位符——按 str.format 行为保留字面
    out = _safe_format("Hello {name}, {unknown}", name="Tom")
    assert "Hello Tom" in out
    assert "{unknown}" in out
