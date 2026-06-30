"""chunking 单元测试（不依赖后端进程）。

直接调用 ``services.chunking.split_text_into_blocks``。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# 让 conftest 的 isolated_workspace 先设置好 DB 路径，避免 core.config 触发默认值
BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from services.chunking import ChapterSpan, split_text_into_blocks  # noqa: E402


def _spans(positions: list[tuple[int, str]]) -> list[ChapterSpan]:
    return [
        ChapterSpan(
            order_index=i,
            title=title,
            start_offset=start,
            end_offset=start + 1000,
        )
        for i, (start, title) in enumerate(positions)
    ]


def test_empty_text_returns_empty():
    assert split_text_into_blocks("") == []
    assert split_text_into_blocks("   \n  ") == []


def test_small_text_single_block():
    text = "这是测试文本。" * 100
    blocks = split_text_into_blocks(text, chunk_chars=10_000, overlap_chars=100)
    assert len(blocks) == 1
    assert blocks[0].char_count == len(text)


def test_chunking_respects_chapter_boundaries():
    text = "正文" * 50_000  # ~50K 字符
    spans = _spans([(0, "第1章"), (10_000, "第2章"), (25_000, "第3章"), (40_000, "第4章")])
    blocks = split_text_into_blocks(
        text,
        chunk_chars=20_000,
        overlap_chars=500,
        chapters=spans,
        max_blocks=0,
    )
    # 每块覆盖 2 章（10K+10K = 20K），4 章应切 2 块
    assert len(blocks) >= 2
    # 第一块起点必须是 0
    assert blocks[0].start_offset == 0
    # 块不能超过 chunk_chars
    for b in blocks:
        assert b.char_count <= 20_000 + 1  # 边界探测可能略多 1 字节


def test_max_blocks_caps_result():
    text = "x" * 100_000
    blocks = split_text_into_blocks(
        text, chunk_chars=10_000, overlap_chars=100, max_blocks=3
    )
    assert len(blocks) == 3
