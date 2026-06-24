"""将长篇小说正文切分为适合单次 LLM 调用的「块」。

设计：
- 默认目标每块 50,000 字符，相邻块尾部 800 字符重叠（保证上下文连续）。
- 优先在章/卷边界处切分（若可获得章节列表），其次按段落边界。
- 每个分块带 start_offset / end_offset（字符偏移）以供后续回溯。
"""
from __future__ import annotations

import bisect
import re
from dataclasses import dataclass
from typing import Iterable, Sequence


@dataclass(frozen=True)
class TextBlock:
    """一个待抽取的文本块。"""

    index: int
    start_offset: int
    end_offset: int
    text: str
    chapter_range: str  # "第3章 - 第5章"，无章节信息时为空

    @property
    def char_count(self) -> int:
        return self.end_offset - self.start_offset


@dataclass(frozen=True)
class ChapterSpan:
    """轻量的章节范围描述（避免依赖 pydantic 公共 schema）。"""

    order_index: int
    title: str
    start_offset: int
    end_offset: int


# 候选切分点：段落换行；中文段首标点
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n+")
# 中文自然段中也可能没有空行；为避免在长难句中切断，这里再退一步
_LINE_BREAK = re.compile(r"\n+")
# 章节标题常见前缀（用于"在标题行处优先切分"）
_CHAPTER_PREFIX = re.compile(
    r"(?m)^\s*(第\s*[\d零一二三四五六七八九十百千万两]+\s*[章卷节回部篇集]"
    r"|序章|楔子|引子|前言|后记|Chapter\s*\d+)",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# 章节索引：把线性搜索换成 bisect，长文下能减少几个数量级
# ---------------------------------------------------------------------------
class _ChapterIndex:
    __slots__ = ("_starts", "_chapters")

    def __init__(self, chapters: Sequence[ChapterSpan]):
        self._chapters = sorted(chapters, key=lambda c: c.start_offset)
        self._starts = [c.start_offset for c in self._chapters]

    def find(self, offset: int) -> ChapterSpan | None:
        if not self._chapters:
            return None
        idx = bisect.bisect_right(self._starts, offset) - 1
        if idx < 0:
            return self._chapters[0] if self._starts[0] == 0 else None
        ch = self._chapters[idx]
        if offset < ch.end_offset:
            return ch
        if idx + 1 < len(self._chapters):
            return self._chapters[idx + 1]
        return ch


def _chapter_label(ch: ChapterSpan) -> str:
    return ch.title.strip() or f"第{ch.order_index + 1}章"


def _describe_range(
    idx: _ChapterIndex | None, start: int, end: int
) -> str:
    if idx is None:
        return ""
    start_ch = idx.find(start)
    end_ch = idx.find(max(start, end - 1))
    if start_ch is None and end_ch is None:
        return ""
    if start_ch is None:
        return _chapter_label(end_ch)
    if end_ch is None:
        return _chapter_label(start_ch)
    if start_ch.order_index == end_ch.order_index:
        return _chapter_label(start_ch)
    return f"{_chapter_label(start_ch)} - {_chapter_label(end_ch)}"


def _find_paragraph_break(text: str, target: int, *, window: int) -> int:
    """在 [target - window, target + window] 区间寻找最近的段落边界位置。

    找不到时返回 ``-1``。
    """
    if target <= 0 or target >= len(text):
        return -1
    left = max(0, target - window)
    right = min(len(text), target + window)
    seg = text[left:right]
    m = _PARAGRAPH_BREAK.search(seg)
    if m:
        return left + m.end()
    m = _LINE_BREAK.search(seg)
    if m:
        return left + m.end()
    return -1


def _find_chapter_break(
    text: str, target: int, *, window: int
) -> int:
    """在 [target - window, target + window] 寻找最近的章节标题位置。"""
    if target <= 0 or target >= len(text):
        return -1
    left = max(0, target - window)
    right = min(len(text), target + window)
    seg = text[left:right]
    m = _CHAPTER_PREFIX.search(seg)
    if m:
        return left + m.start()
    return -1


def split_text_into_blocks(
    text: str,
    *,
    chunk_chars: int = 50_000,
    overlap_chars: int = 800,
    chapters: Iterable[ChapterSpan] | None = None,
    max_blocks: int = 0,
) -> list[TextBlock]:
    """将全文切分为块。

    切分策略：
    1. 若提供了章节信息且能容纳在 chunk_chars 内，则按「若干连续章节」组合。
    2. 否则按段落边界（\\n\\n）切分，回退到 \\n 单换行；最后退到硬切。
    """
    text = text or ""
    if not text.strip():
        return []
    if chunk_chars <= 0:
        raise ValueError("chunk_chars 必须大于 0")
    overlap_chars = max(0, min(overlap_chars, chunk_chars - 1))

    spans: list[ChapterSpan] | None = None
    if chapters:
        spans = [
            ChapterSpan(
                order_index=c.order_index,
                title=c.title,
                start_offset=c.start_offset,
                end_offset=c.end_offset,
            )
            for c in chapters
        ]
    index = _ChapterIndex(spans) if spans else None

    blocks: list[TextBlock] = []
    pos = 0
    n = len(text)
    block_index = 0
    while pos < n and (not max_blocks or block_index < max_blocks):
        ideal_end = min(n, pos + chunk_chars)
        if ideal_end == n:
            chunk_text = text[pos:ideal_end]
            blocks.append(
                TextBlock(
                    index=block_index,
                    start_offset=pos,
                    end_offset=ideal_end,
                    text=chunk_text,
                    chapter_range=_describe_range(index, pos, ideal_end),
                )
            )
            break

        # 优先寻找章节边界，window 放大到 chunk_chars 的 5%
        window = max(800, chunk_chars // 20)
        cut = _find_chapter_break(text, ideal_end, window=window)
        if cut <= pos:
            cut = _find_paragraph_break(text, ideal_end, window=window // 2)
        if cut <= pos:
            cut = ideal_end  # 硬切

        chunk_text = text[pos:cut]
        if not chunk_text.strip():
            pos = cut
            continue
        blocks.append(
            TextBlock(
                index=block_index,
                start_offset=pos,
                end_offset=cut,
                text=chunk_text,
                chapter_range=_describe_range(index, pos, cut),
            )
        )
        block_index += 1
        # 下一块起点：当前块末尾向前回退 overlap 字符，但保证向前推进
        next_start = max(cut - overlap_chars, pos + 1)
        pos = next_start

    return blocks


__all__ = ("TextBlock", "ChapterSpan", "split_text_into_blocks")
