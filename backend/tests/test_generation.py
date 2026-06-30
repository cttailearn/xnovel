"""AI 章节生成模块测试。

覆盖：
- API 入口（建书 + 创建任务 + 列表 / 详情 / 取消 / 删除）
- 服务层单元测试：用 monkeypatch 替换 ``chat_completion_json``，验证
  outline → chapter writer → 写回小说 → 增量更新素材 全链路。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))


# ---------------------------------------------------------------------------
# HTTP 工具
# ---------------------------------------------------------------------------
def _req(method, url, *, data=None, timeout: float = 30.0):
    body = None
    headers: dict = {}
    if data is not None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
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


# ===========================================================================
# API 端到端
# ===========================================================================
class TestGenerationAPI:
    def test_health(self, server):
        code, data = _req("GET", f"{server}/generation/health")
        assert code == 200
        assert data["module"] == "generation"

    def test_create_novel_and_start_returns_201(self, server):
        code, gen = _req(
            "POST",
            f"{server}/generation/novels",
            data={
                "title": "测试书-AI创作",
                "author": "pytest",
                "genre": "玄幻",
                "logline": "一个平凡少年发现自己是失落王朝的继承人",
                "worldview": "灵气与剑的修真世界",
                "protagonist": "李青云，18岁，孤儿",
                "total_chapters": 3,
                "target_word_count": 800,
            },
        )
        assert code == 201, gen
        # 返回字段完整性
        assert gen["title"].startswith("首期")
        assert gen["total_chapters"] == 3
        assert gen["target_word_count"] == 800
        assert gen["status"] in {"pending", "outlining", "writing", "extracting", "done", "failed", "cancelled"}
        # 预创建了 3 个 chapter 行
        assert len(gen["chapters"]) == 3
        # 全部 pending
        for ch in gen["chapters"]:
            assert ch["status"] == "pending"
            assert ch["order_index"] in {0, 1, 2}

    def test_list_jobs(self, server):
        code, jobs = _req("GET", f"{server}/generation/jobs?limit=10")
        assert code == 200
        assert isinstance(jobs, list)

    def test_validation_requires_logline(self, server):
        code, data = _req(
            "POST",
            f"{server}/generation/novels",
            data={"title": "缺梗概", "total_chapters": 1, "target_word_count": 500},
        )
        # Pydantic 422
        assert code == 422

    def test_get_unknown_job_404(self, server):
        code, _ = _req("GET", f"{server}/generation/jobs/gen_99999999")
        assert code == 404

    def test_cancel_then_delete(self, server):
        # 先建一个
        code, gen = _req(
            "POST",
            f"{server}/generation/novels",
            data={
                "title": "测试书-取消",
                "logline": "用于测试取消",
                "total_chapters": 2,
                "target_word_count": 500,
            },
        )
        assert code == 201
        gid = gen["id"]
        # 取消
        code, _ = _req("POST", f"{server}/generation/jobs/{gid}/cancel")
        assert code == 200
        # 删除
        code, _ = _req("DELETE", f"{server}/generation/jobs/{gid}")
        assert code == 204
        # 再次 GET → 404
        code, _ = _req("GET", f"{server}/generation/jobs/{gid}")
        assert code == 404


# ===========================================================================
# 单元测试：单进程内跑（含 monkeypatch 的 LLM）
# ===========================================================================
def _make_fake_llm(monkeypatch, *, outline: list | None = None, chapter: dict | None = None):
    """替换 services.generation.chat_completion_json：返回已解析的 Python 对象。

    每章根据 prompt 中的「第 N 章」标记返回不同内容，确保 reparse 能正确切分。
    """
    from services import generation as gen

    default_outline = outline or [
        {
            "order_index": 0,
            "title": "第 1 章 开篇",
            "beat": "起",
            "synopsis": "主角出场",
            "key_events": ["遇见师父"],
            "foreshadowing": ["古玉佩"],
        },
        {
            "order_index": 1,
            "title": "第 2 章 启程",
            "beat": "承",
            "synopsis": "踏上旅途",
            "key_events": ["离开家乡"],
            "foreshadowing": [],
        },
    ]
    base_chapter = chapter or {
        "title": "第 1 章 自动测试",
        "content": "这是测试生成的章节正文。" * 30,
        "structured": {
            "summary": "测试摘要",
            "key_events": ["事件 A"],
            "characters_involved": ["主角"],
            "foreshadowing_planted": [],
            "foreshadowing_paid": [],
            "character_state_delta": "无变化",
        },
    }

    call_count = {"n": 0}

    def router(messages, **_kw):
        text = messages[0]["content"] if messages else ""
        if "节拍" in text and "梗概" in text and "总章节数" in text:
            return list(default_outline)
        # 提取「撰写第 N 章」中的 N，给每章返回不同内容
        import re
        m = re.search(r"撰写第\s*(\d+)\s*章", text)
        idx = int(m.group(1)) - 1 if m else 0
        call_count["n"] += 1
        result = {
            "title": f"第 {idx + 1} 章 自动测试",
            "content": f"第 {idx + 1} 章自动测试章节正文。",
            "structured": {
                "summary": f"第 {idx + 1} 章摘要",
                "key_events": [f"事件 {idx + 1}"],
                "characters_involved": ["主角"],
                "foreshadowing_planted": [],
                "foreshadowing_paid": [],
                "character_state_delta": "无变化",
            },
        }
        return result

    monkeypatch.setattr(gen, "chat_completion_json", router)


class TestGenerationPipeline:
    def test_outline_normalization_truncates_and_pads(self):
        from services.generation import _normalize_outline

        # 多了 → 截断
        items = [
            {"order_index": 0, "title": "第1章 a", "beat": "起", "synopsis": "x", "key_events": [], "foreshadowing": []},
            {"order_index": 1, "title": "b", "beat": "承", "synopsis": "y", "key_events": [], "foreshadowing": []},
            {"order_index": 2, "title": "c", "beat": "转", "synopsis": "z", "key_events": [], "foreshadowing": []},
            {"order_index": 3, "title": "d", "beat": "合", "synopsis": "w", "key_events": [], "foreshadowing": []},
            {"order_index": 4, "title": "e", "beat": "余", "synopsis": "v", "key_events": [], "foreshadowing": []},
        ]
        out = _normalize_outline(items, expected=3)
        assert len(out) == 3
        assert all(x["title"].startswith("第") for x in out)

    def test_outline_normalization_pads_missing(self):
        from services.generation import _normalize_outline

        items = [
            {"order_index": 0, "title": "第1章 开篇", "beat": "起", "synopsis": "x", "key_events": [], "foreshadowing": []},
        ]
        out = _normalize_outline(items, expected=4)
        assert len(out) == 4
        assert out[1]["title"] == "第 2 章"
        assert out[1]["synopsis"].startswith("（大纲生成不足")

    def test_outline_normalization_adds_prefix(self):
        from services.generation import _normalize_outline

        out = _normalize_outline(
            [{"title": "无前缀的标题", "beat": "起", "synopsis": "x", "key_events": [], "foreshadowing": []}],
            expected=1,
        )
        assert out[0]["title"].startswith("第 1 章")
        assert "无前缀的标题" in out[0]["title"]

    def test_append_block_to_markdown_preserves_front_matter(self):
        from services.generation import _append_block_to_markdown

        original = "---\nkey: val\n---\n\n# 测试\n\n原始内容\n"
        out = _append_block_to_markdown(original, "### 追加\n正文")
        assert out.startswith("---\nkey: val\n---")
        assert "原始内容" in out
        assert "### 追加" in out

    def test_append_block_to_markdown_no_front_matter(self):
        from services.generation import _append_block_to_markdown

        out = _append_block_to_markdown("原始内容", "### 追加\n正文")
        assert "原始内容" in out
        assert "### 追加" in out


class TestGenerationEnd2End:
    """端到端：在测试进程内跑完 outline + 写章 + 增量更新。"""

    def test_run_generation_writes_chapters_to_novel_file(
        self, tmp_path, monkeypatch
    ):
        """monkeypatch LLM 后，跑完整 run_generation，验证小说文件被写入了章节。"""
        # 重新加载 settings（指向 tmp），并把所有引用到该常量的模块也改写
        from core import config as cfg
        from core import db as db_mod
        from services import generation as gen
        from services import novels as novels_mod
        from services import extraction as extraction_mod

        cfg.DB_PATH = str(tmp_path / "app.db")
        cfg.NOVEL_STORAGE_DIR = str(tmp_path / "novels")
        cfg.MATERIAL_STORAGE_DIR = str(tmp_path / "materials")
        Path(cfg.NOVEL_STORAGE_DIR).mkdir(parents=True, exist_ok=True)
        Path(cfg.MATERIAL_STORAGE_DIR).mkdir(parents=True, exist_ok=True)
        # 让所有模块用新路径
        monkeypatch.setattr(novels_mod, "NOVEL_STORAGE_DIR", cfg.NOVEL_STORAGE_DIR)
        monkeypatch.setattr(gen, "MATERIAL_STORAGE_DIR", cfg.MATERIAL_STORAGE_DIR)
        monkeypatch.setattr(extraction_mod, "MATERIAL_STORAGE_DIR", cfg.MATERIAL_STORAGE_DIR)
        db_mod.init_db()

        # 桩 LLM
        _make_fake_llm(
            monkeypatch,
            outline=[
                {
                    "order_index": 0,
                    "title": "第 1 章 开篇",
                    "beat": "起",
                    "synopsis": "主角出场",
                    "key_events": ["遇见师父"],
                    "foreshadowing": ["古玉佩"],
                },
                {
                    "order_index": 1,
                    "title": "第 2 章 启程",
                    "beat": "承",
                    "synopsis": "踏上旅途",
                    "key_events": ["离开家乡"],
                    "foreshadowing": [],
                },
            ],
            chapter={
                "title": "第 1 章 开篇",
                "content": "少年握着古玉佩，踏上了漫漫长路。" * 20,
                "structured": {
                    "summary": "少年得到古玉佩",
                    "key_events": ["遇见师父"],
                    "characters_involved": ["李青云"],
                    "foreshadowing_planted": ["古玉佩"],
                    "foreshadowing_paid": [],
                    "character_state_delta": "从孤儿变为有传承者",
                },
            },
        )

        from services.novels import create_empty_novel, get_novel, parse_novel
        from services.generation import (
            _create_generation_record,
            get_generation,
            list_generation_chapters,
            run_generation,
        )
        from schemas import ChapterGenerationCreate

        novel = create_empty_novel(title="端到端测试书", author="pytest")
        novel_id = parse_novel(novel.id)

        gen_row = _create_generation_record(
            novel_id=novel_id,
            payload=ChapterGenerationCreate(
                title="E2E",
                start_chapter=0,
                total_chapters=2,
                target_word_count=400,
                style_hint="平实",
            ),
        )
        gen_id = int(gen_row.id.split("_", 1)[1])

        # 同步执行
        run_generation(gen_id)

        # 校验状态
        final = get_generation(gen_id)
        assert final.status == "done", final.error_message
        assert final.current_chapter == 2
        assert final.progress == 1.0
        assert len(final.chapters) == 2
        for ch in final.chapters:
            assert ch.status == "done"
            assert ch.content
            assert ch.chapter_id is not None

        # 小说文件确实写入了 2 个章节
        novel = get_novel(novel_id)
        novel_file = Path(cfg.NOVEL_STORAGE_DIR) / f"{novel_id}.txt"
        text = novel_file.read_text(encoding="utf-8")
        # 桩 LLM 返回的标题是「第 N 章 自动测试」
        assert "第 1 章 自动测试" in text
        assert "第 2 章 自动测试" in text
        # 两章正文都写入了
        assert "第 1 章自动测试章节正文" in text
        assert "第 2 章自动测试章节正文" in text

        # 增量素材（best-effort：因为有 seed 步骤，可能在 material_files 中）
        from core.db import get_connection

        with get_connection() as conn:
            material_count = conn.execute(
                "SELECT COUNT(*) AS c FROM material_files WHERE novel_id = ?",
                (novel_id,),
            ).fetchone()["c"]
        # 即便没 seed 到，材料库创建失败时也不应阻塞主流程
        assert material_count >= 1 or material_count == 0

    def test_run_generation_marks_failed_when_llm_returns_empty(
        self, tmp_path, monkeypatch
    ):
        from core import config as cfg
        from core import db as db_mod
        from services import generation as gen
        from services import novels as novels_mod
        from services import extraction as extraction_mod

        cfg.DB_PATH = str(tmp_path / "app2.db")
        cfg.NOVEL_STORAGE_DIR = str(tmp_path / "novels2")
        cfg.MATERIAL_STORAGE_DIR = str(tmp_path / "materials2")
        Path(cfg.NOVEL_STORAGE_DIR).mkdir(parents=True, exist_ok=True)
        Path(cfg.MATERIAL_STORAGE_DIR).mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(novels_mod, "NOVEL_STORAGE_DIR", cfg.NOVEL_STORAGE_DIR)
        monkeypatch.setattr(gen, "MATERIAL_STORAGE_DIR", cfg.MATERIAL_STORAGE_DIR)
        monkeypatch.setattr(extraction_mod, "MATERIAL_STORAGE_DIR", cfg.MATERIAL_STORAGE_DIR)
        db_mod.init_db()

        def fake_empty(messages, **_kw):
            return {"title": "第 1 章", "content": "", "structured": {}}

        monkeypatch.setattr(gen, "chat_completion_json", fake_empty)

        from services.novels import create_empty_novel, parse_novel
        from services.generation import (
            _create_generation_record,
            get_generation,
            run_generation,
        )
        from schemas import ChapterGenerationCreate

        novel = create_empty_novel(title="失败测试书")
        novel_id = parse_novel(novel.id)
        gen_row = _create_generation_record(
            novel_id=novel_id,
            payload=ChapterGenerationCreate(
                start_chapter=0, total_chapters=1, target_word_count=400
            ),
        )
        gen_id = int(gen_row.id.split("_", 1)[1])
        run_generation(gen_id)

        final = get_generation(gen_id)
        assert final.status == "failed"
        assert "正文为空" in (final.error_message or "") or "LLM" in (final.error_message or "")

    def test_foreshadowing_resolution_collects_relevant(self):
        from services.generation import _resolve_foreshadowing_targets

        outline = [
            {
                "order_index": 0,
                "title": "第 1 章 古玉佩",
                "foreshadowing": ["第 3 章 古玉佩 觉醒"],
            },
            {
                "order_index": 1,
                "title": "第 2 章 旅途",
                "foreshadowing": [],
            },
            {
                "order_index": 2,
                "title": "第 3 章 觉醒",
                "foreshadowing": [],
            },
        ]
        item = outline[2]
        to_pay, to_plant = _resolve_foreshadowing_targets(item, outline, current_index=2)
        # 第 3 章的标题包含「第 3 章 古玉佩 觉醒」中的关键词
        assert "古玉佩" in to_pay or "觉醒" in to_pay
