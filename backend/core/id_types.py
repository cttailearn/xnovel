"""对外 ID 类型 + 公共 ID 编/解码。

设计：
- 数据库主键仍是 ``INTEGER AUTOINCREMENT``（性能 + 兼容性 + 关联查询最优）；
- 对外（API/JSON/SSE）暴露**带语义前缀的"公共 ID"**：``nov_5`` / ``job_12`` / ``mat_a8f1k2``。
- 优势：URL/JSON 中一眼能看出资源类型；将来要换 ULID 也只需改本模块。

资源 → 前缀映射
-----------------
    novels            -> ``nov``
    novel_chapters    -> ``chp``
    extraction_jobs   -> ``job``
    extraction_blocks -> ``blk``
    material_files    -> ``mat``
    model_configs     -> ``mdl``
    skill_runs        -> ``run``

使用约束
--------
- 内部 (services / DB 层) 仍使用 ``int``，避免改动所有 SQL；
- 边界 (schema / API / SSE) 全部使用 ``str`` 形式的公共 ID；
- 解析/编码集中在本模块，避免在业务代码里写 ``f"nov_{i}"`` 这种 magic string。
"""
from __future__ import annotations

import re
from typing import Annotated

from fastapi import Path, Query
from pydantic import BeforeValidator


# ---------------------------------------------------------------------------
# 前缀常量
# ---------------------------------------------------------------------------
PFX_NOVEL = "nov"
PFX_CHAPTER = "chp"
PFX_JOB = "job"
PFX_BLOCK = "blk"
PFX_MATERIAL = "mat"
PFX_MODEL = "mdl"
PFX_RUN = "run"
PFX_GENERATION = "gen"


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------
class InvalidPublicId(ValueError):
    """公共 ID 格式错误。"""


# ---------------------------------------------------------------------------
# 正则
# ---------------------------------------------------------------------------
# 整体形式：<prefix>_<positive int>。prefix 全小写字母；后缀十进制。
_ID_RE = re.compile(r"^([a-z]+)_(\d+)$")


def make(prefix: str, internal_id: int) -> str:
    """``("nov", 5)`` -> ``"nov_5"``。仅做拼装，不做查表。"""
    if not isinstance(internal_id, int) or internal_id <= 0:
        raise ValueError(f"internal_id 必须是正整数，得到 {internal_id!r}")
    return f"{prefix}_{internal_id}"


def parse(value: str, *, expected_prefix: str | None = None) -> int:
    """``"nov_5"`` -> ``5``。

    - ``expected_prefix`` 提供时，会校验前缀；不匹配抛 :class:`InvalidPublicId`。
    - 不提供时，只校验 ``<prefix>_<int>`` 形式。
    - 内部 ID 必须 >= 1（与数据库 ``AUTOINCREMENT`` 起始一致，``0`` 一律拒绝）。
    """
    if not isinstance(value, str):
        raise InvalidPublicId(
            f"公共 ID 必须是字符串，得到 {type(value).__name__}"
        )
    m = _ID_RE.match(value.strip())
    if not m:
        raise InvalidPublicId(
            f"无效的公共 ID: {value!r}，期望形如 'nov_5' / 'job_12'"
        )
    prefix, raw = m.group(1), m.group(2)
    if expected_prefix is not None and prefix != expected_prefix:
        raise InvalidPublicId(
            f"公共 ID {value!r} 的前缀是 {prefix!r}，期望 {expected_prefix!r}"
        )
    internal_id = int(raw)
    if internal_id <= 0:
        raise InvalidPublicId(
            f"公共 ID {value!r} 的内部编号必须 >= 1"
        )
    return internal_id


# ---------------------------------------------------------------------------
# 便捷函数：每个资源一个
# ---------------------------------------------------------------------------
def make_novel(internal_id: int) -> str:
    return make(PFX_NOVEL, internal_id)


def make_chapter(internal_id: int) -> str:
    return make(PFX_CHAPTER, internal_id)


def make_job(internal_id: int) -> str:
    return make(PFX_JOB, internal_id)


def make_block(internal_id: int) -> str:
    return make(PFX_BLOCK, internal_id)


def make_material(internal_id: int) -> str:
    return make(PFX_MATERIAL, internal_id)


def make_model(internal_id: int) -> str:
    return make(PFX_MODEL, internal_id)


def make_run(internal_id: int) -> str:
    return make(PFX_RUN, internal_id)


def make_generation(internal_id: int) -> str:
    return make(PFX_GENERATION, internal_id)


def parse_novel(value: str) -> int:
    return parse(value, expected_prefix=PFX_NOVEL)


def parse_chapter(value: str) -> int:
    return parse(value, expected_prefix=PFX_CHAPTER)


def parse_job(value: str) -> int:
    return parse(value, expected_prefix=PFX_JOB)


def parse_block(value: str) -> int:
    return parse(value, expected_prefix=PFX_BLOCK)


def parse_material(value: str) -> int:
    return parse(value, expected_prefix=PFX_MATERIAL)


def parse_model(value: str) -> int:
    return parse(value, expected_prefix=PFX_MODEL)


def parse_run(value: str) -> int:
    return parse(value, expected_prefix=PFX_RUN)


def parse_generation(value: str) -> int:
    return parse(value, expected_prefix=PFX_GENERATION)


# ---------------------------------------------------------------------------
# FastAPI Annotated 类型
#
# - ``*Path``  用在路由函数的路径参数：``def get(novel_id: NovelId)``。
#   FastAPI 会用 ``pattern`` 自动做 422 校验，OpenAPI 文档自带正则示例。
# - ``*Q``    用在 ``Query()`` 位置：``?novel_id=nov_1``。
# - ``*Body`` 用在 Pydantic 模型的字段上（``ExtractionJobCreate.novel_id`` 等）。
# ---------------------------------------------------------------------------
def _pattern(prefix: str) -> str:
    return rf"^{prefix}_\d+$"


def _example(prefix: str) -> str:
    return f"{prefix}_1"


def _make_path(prefix: str) -> type:
    return Annotated[str, Path(pattern=_pattern(prefix), examples=[_example(prefix)])]


def _make_query_required(prefix: str) -> type:
    # 必填：路由签名写 ``novel_id: NovelIdQ``（不要再叠加 Query()，会与 Annotated 冲突）。
    return Annotated[str, Query(pattern=_pattern(prefix), examples=[_example(prefix)])]


def _make_query_optional(prefix: str) -> type:
    # 可选：路由签名写 ``novel_id: JobIdQ = None`` 或干脆不写默认值。
    return Annotated[
        str | None,
        Query(pattern=_pattern(prefix), examples=[_example(prefix)]),
    ]


# 路径参数
NovelId = _make_path(PFX_NOVEL)
ChapterId = _make_path(PFX_CHAPTER)
JobId = _make_path(PFX_JOB)
BlockId = _make_path(PFX_BLOCK)
MaterialId = _make_path(PFX_MATERIAL)
ModelIdPath = _make_path(PFX_MODEL)
RunIdPath = _make_path(PFX_RUN)
GenerationId = _make_path(PFX_GENERATION)

# Query 必填 / 可选
NovelIdQ = _make_query_required(PFX_NOVEL)
ChapterIdQ = _make_query_required(PFX_CHAPTER)
JobIdQ = _make_query_optional(PFX_JOB)
ModelIdQ = _make_query_optional(PFX_MODEL)

# Request body 字段
def _coerce_body_field(prefix: str):
    """生成 Pydantic BeforeValidator：自动校验公共 ID 格式。"""

    def _coerce(value):
        if value is None or value == "":
            return None
        if isinstance(value, int):
            # 兼容：开发期间直接传 int 时也接受
            if value <= 0:
                raise ValueError(f"{prefix}_<id> 必须是正整数")
            return make(prefix, value)
        if isinstance(value, str):
            parse(value, expected_prefix=prefix)  # 仅校验
            return value
        raise ValueError(
            f"{prefix}_<id> 字段必须是字符串（形如 '{prefix}_1'）或正整数"
        )

    return _coerce


NovelIdBody = Annotated[
    str | None, BeforeValidator(_coerce_body_field(PFX_NOVEL))
]
JobIdBody = Annotated[
    str | None, BeforeValidator(_coerce_body_field(PFX_JOB))
]
ModelIdBody = Annotated[
    str | None, BeforeValidator(_coerce_body_field(PFX_MODEL))
]


__all__ = [
    # 前缀
    "PFX_NOVEL",
    "PFX_CHAPTER",
    "PFX_JOB",
    "PFX_BLOCK",
    "PFX_MATERIAL",
    "PFX_MODEL",
    "PFX_RUN",
    # 异常
    "InvalidPublicId",
    # 编/解码
    "make",
    "parse",
    "make_novel",
    "make_chapter",
    "make_job",
    "make_block",
    "make_material",
    "make_model",
    "make_run",
    "make_generation",
    "parse_novel",
    "parse_chapter",
    "parse_job",
    "parse_block",
    "parse_material",
    "parse_model",
    "parse_run",
    "parse_generation",
    # FastAPI Annotated
    "NovelId",
    "ChapterId",
    "JobId",
    "BlockId",
    "MaterialId",
    "ModelIdPath",
    "RunIdPath",
    "GenerationId",
    "NovelIdQ",
    "ChapterIdQ",
    "JobIdQ",
    "ModelIdQ",
    "NovelIdBody",
    "JobIdBody",
    "ModelIdBody",
]
