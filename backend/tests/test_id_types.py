"""``core.id_types`` 单元测试。

覆盖：
- ``make`` / ``parse`` 的基本行为；
- 非法格式抛 :class:`InvalidPublicId`；
- 前缀校验；
- 便捷函数 ``make_<resource>`` / ``parse_<resource>``。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from core.id_types import (  # noqa: E402
    InvalidPublicId,
    make,
    make_block,
    make_chapter,
    make_job,
    make_material,
    make_model,
    make_novel,
    make_run,
    parse,
    parse_block,
    parse_chapter,
    parse_job,
    parse_material,
    parse_model,
    parse_novel,
    parse_run,
)


# ---------------------------------------------------------------------------
# make / parse
# ---------------------------------------------------------------------------
def test_make_basic():
    assert make("nov", 1) == "nov_1"
    assert make("job", 999) == "job_999"


def test_make_rejects_non_positive():
    with pytest.raises(ValueError):
        make("nov", 0)
    with pytest.raises(ValueError):
        make("nov", -3)


def test_parse_basic():
    assert parse("nov_5") == 5
    assert parse("job_42") == 42


def test_parse_with_prefix_check_ok():
    assert parse("nov_5", expected_prefix="nov") == 5


def test_parse_with_prefix_check_mismatch():
    with pytest.raises(InvalidPublicId):
        parse("job_5", expected_prefix="nov")


@pytest.mark.parametrize(
    "bad",
    [
        "",                  # 空
        "nov",               # 缺下划线
        "_5",                # 缺前缀
        "nov_",              # 缺数字
        "nov_0",             # 0 不允许
        "nov_-1",            # 负数
        "nov_1a",            # 数字尾巴
        "NOV_1",             # 大写不允许
        "nov 1",             # 空格不允许
    ],
)
def test_parse_rejects_invalid(bad: str):
    with pytest.raises(InvalidPublicId):
        parse(bad)


def test_parse_rejects_non_string():
    with pytest.raises(InvalidPublicId):
        parse(5)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 便捷函数
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "fn,prefix",
    [
        (make_novel, "nov"),
        (make_chapter, "chp"),
        (make_job, "job"),
        (make_block, "blk"),
        (make_material, "mat"),
        (make_model, "mdl"),
        (make_run, "run"),
    ],
)
def test_make_helpers(fn, prefix: str):
    assert fn(7) == f"{prefix}_7"


@pytest.mark.parametrize(
    "fn,prefix",
    [
        (parse_novel, "nov"),
        (parse_chapter, "chp"),
        (parse_job, "job"),
        (parse_block, "blk"),
        (parse_material, "mat"),
        (parse_model, "mdl"),
        (parse_run, "run"),
    ],
)
def test_parse_helpers_ok(fn, prefix: str):
    assert fn(f"{prefix}_8") == 8


@pytest.mark.parametrize(
    "fn,prefix",
    [
        (parse_novel, "nov"),
        (parse_chapter, "chp"),
        (parse_job, "job"),
        (parse_block, "blk"),
        (parse_material, "mat"),
        (parse_model, "mdl"),
        (parse_run, "run"),
    ],
)
def test_parse_helpers_rejects_other_prefix(fn, prefix: str):
    other = "zzz"  # 一定不存在的
    with pytest.raises(InvalidPublicId):
        fn(f"{other}_1")


def test_round_trip():
    for i in (1, 2, 100, 99999):
        assert parse_novel(make_novel(i)) == i
        assert parse_job(make_job(i)) == i
        assert parse_chapter(make_chapter(i)) == i
        assert parse_block(make_block(i)) == i
        assert parse_material(make_material(i)) == i
        assert parse_model(make_model(i)) == i
        assert parse_run(make_run(i)) == i
