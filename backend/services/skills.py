"""使用模块（Skills）服务层：6 个创作场景技能。

设计：
- 每个 Skill 描述 = 元数据 + 默认必加载素材路径列表 + 用户输入项 + 提示词模板。
- ``run_skill`` 按 ``required_files`` 从 ``material_files`` 表中加载对应 MD 文本，
  把 ``{{knowledge:rel_path}}`` 占位符替换为实际内容；多作品融合时按 ``novel_ids``
  顺序展开 ``{novel_id}/`` 前缀。
- 所有执行历史落入 ``skill_runs`` 表，状态机：pending → running → done / failed。
"""
from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from core.db import db_session, get_connection
from core.id_types import make_model, make_novel, make_run, parse_model, parse_novel
from schemas import (
    SkillDefinition,
    SkillRunOut,
    SkillRunRequest,
    SkillRunSummary,
    utcnow_iso,
)
from services.extraction import (
    ExtractionNotFound,
    list_materials,
    read_material,
)
from services.llm import LLMError, chat_completion
from services.novels import get_novel


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------
class SkillNotFound(LookupError):
    pass


class SkillInvalidInput(ValueError):
    pass


# ---------------------------------------------------------------------------
# Skill 描述数据结构
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SkillSpec:
    id: str
    name: str
    description: str
    triggers: tuple[str, ...]
    required_files: tuple[str, ...] = ()
    optional_files: tuple[str, ...] = ()
    inputs: tuple[dict[str, Any], ...] = ()
    prompt_template: str = ""
    notes: str = ""
    multi_novel: bool = False  # 是否支持多素材库

    def to_definition(self) -> SkillDefinition:
        return SkillDefinition(
            id=self.id,
            name=self.name,
            description=self.description,
            triggers=list(self.triggers),
            required_files=list(self.required_files),
            optional_files=list(self.optional_files),
            inputs=[dict(i) for i in self.inputs],
            notes=self.notes,
        )


# ---------------------------------------------------------------------------
# 输入项定义统一表
# ---------------------------------------------------------------------------
def _input(key: str, label: str, kind: str = "text", **kwargs: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"key": key, "label": label, "kind": kind}
    base.update(kwargs)
    return base


# ---------------------------------------------------------------------------
# 6 个 Skill 描述
# ---------------------------------------------------------------------------
SKILL_CONTINUE = SkillSpec(
    id="canon_continue",
    name="续写原著",
    description="从原著某节点继续生成符合原作风味的后续章节。",
    triggers=("续写《xxx》", "写个后传", "继续写", "写下一章"),
    required_files=(
        "0_全局概览/核心梗概与主题.md",
        "0_全局概览/三幕节拍表.md",
        "0_全局概览/主角弧光轨迹.md",
        "1_角色/主角.md",
        "1_角色/重要配角.md",
        "1_角色/关系模式库.md",
        "3_情节库/伏笔与回收记录.md",
        "4_技法库/语言质地样本.md",
    ),
    optional_files=("5_分卷内容/分卷摘要与功能.md",),
    inputs=(
        _input("start_point", "续写起点（如：第 3 卷之后 / 第 100 章）", "text", required=True),
        _input("chapter_count", "计划生成章节数", "number", default="1", min=1, max=200),
        _input("target_chapter_word_count", "单章目标字数", "number", default="2000", min=200, max=20000),
        _input("focus_foreshadowing", "本次重点回收的伏笔 ID（逗号分隔）", "text", default=""),
        _input("user_direction", "额外创作方向/限制", "textarea", default=""),
    ),
    prompt_template="""你是一名擅长模仿特定作家风格的故事接龙大师。
以下是原作《{title}》的全部设定与风格指南。

## 原著核心与主题
{knowledge:0_全局概览/核心梗概与主题.md}

## 三幕节拍表
{knowledge:0_全局概览/三幕节拍表.md}

## 主角弧光轨迹
{knowledge:0_全局概览/主角弧光轨迹.md}

## 主角与重要配角
{knowledge:1_角色/主角.md}
{knowledge:1_角色/重要配角.md}

## 关系模组（必须保留）
{knowledge:1_角色/关系模式库.md}

## 未回收的伏笔
{knowledge:3_情节库/伏笔与回收记录.md}

## 语言风格样本
{knowledge:4_技法库/语言质地样本.md}

## 分卷摘要（如有）
{knowledge:5_分卷内容/分卷摘要与功能.md}

---

现在请基于以上信息开始续写。

【续写起点】{start_point}
【计划章节数】{chapter_count}
【单章目标字数】{target_chapter_word_count}
【重点回收伏笔】{focus_foreshadowing}
【额外方向】{user_direction}

请先给出后续章节梗概（每章 100-200 字），再写出第 1 章的完整正文。
要求：
1. 严格保持人物性格、世界规则和语言风格的一致性；
2. 优先回收「重点回收伏笔」中提到的伏笔；
3. 不要照搬已有桥段；用全新的场景呈现已知的关系动态。""",
    notes="推荐在续写前先在「提取模块」跑完核心与人物相关素材。",
)

SKILL_AU_FANFIC = SkillSpec(
    id="au_fanfic",
    name="同人 / AU 创作",
    description="保留原有人物关系与基本性格，但置换世界观或关键事件。",
    triggers=("写个现代 AU", "如果反派胜利了", "科幻版", "如果 x 死了"),
    required_files=(
        "1_角色/主角.md",
        "1_角色/重要配角.md",
        "1_角色/关系模式库.md",
        "2_世界观/核心设定与规则.md",
        "4_技法库/高光场景索引.md",
    ),
    optional_files=("4_技法库/语言质地样本.md",),
    inputs=(
        _input(
            "new_world",
            "新世界观设定（类型 / 时代 / 关键规则）",
            "textarea",
            required=True,
        ),
        _input("change_event", "关键事件改动（if 线 / AU 锚点）", "textarea", default=""),
        _input("target_scene", "要改写的原作名场面（留空则自行挑选）", "text", default=""),
        _input("twist", "额外反转 / 隐藏线索", "text", default=""),
    ),
    prompt_template="""你将进行同人创作：保留原作《{title}》的人物核心与关系动态，但将其植入全新世界观。

## 原作品人物关系模组（必须保留）
{knowledge:1_角色/关系模式库.md}

## 人物档案
{knowledge:1_角色/主角.md}
{knowledge:1_角色/重要配角.md}

## 原世界观（用于识别需要被改造的部分）
{knowledge:2_世界观/核心设定与规则.md}

## 高光场景索引（寻找可复现的名场面）
{knowledge:4_技法库/高光场景索引.md}

## 语言风格参考
{knowledge:4_技法库/语言质地样本.md}

---

【新世界观设定】
{new_world}

【关键事件改动 / IF 线锚点】
{change_event}

【要改写的原作名场面】
{target_scene}

【额外反转 / 隐藏线索】
{twist}

任务：
1. 为新世界观设计适配的人物身份（保留原性格与核心欲望）。
2. 写出 3 个再现原作经典关系模组的全新场景梗概（每段 100-200 字）。
3. 挑选原作一个「高光场景」，将其改写为新设定下的版本（不少于 1500 字）。
4. 简述这次改写对原作主题的呼应或颠覆。""",
    notes="可使用「融合」Skill 同时引入其他作品的元素。",
)

SKILL_FUSION = SkillSpec(
    id="fusion_creation",
    name="多作品融合",
    description="从作品 A 取结构、 B 取人物模组、 C 取世界观，融合成一个新故事。",
    triggers=("把 A 的结构和 B 的人物放进 C 的世界", "多作品融合"),
    required_files=(),
    optional_files=(
        "0_全局概览/三幕节拍表.md",
        "1_角色/关系模式库.md",
        "2_世界观/核心设定与规则.md",
        "1_角色/主角.md",
    ),
    multi_novel=True,
    inputs=(
        _input(
            "structure_source",
            "结构蓝本来源小说（提供 novel_id）",
            "text",
            required=True,
        ),
        _input(
            "character_source",
            "人物关系模组来源小说（提供 novel_id）",
            "text",
            required=True,
        ),
        _input(
            "world_source",
            "世界观来源小说（提供 novel_id）",
            "text",
            required=True,
        ),
        _input("user_idea", "你的融合构想", "textarea", required=True),
    ),
    prompt_template="""你是一名跨作品融合的创意总监。

## 结构蓝本（取自作品 A：{structure_source}）
{knowledge:A/0_全局概览/三幕节拍表.md}

## 人物关系模组（取自作品 B：{character_source}）
{knowledge:B/1_角色/关系模式库.md}
{knowledge:B/1_角色/主角.md}

## 世界设定（取自作品 C：{world_source}）
{knowledge:C/2_世界观/核心设定与规则.md}

---

【融合构想】
{user_idea}

请设计一个新故事的整体大纲，确保：
- 节拍骨架来自 A，但情节事件完全适配 C 的世界观。
- 人物关系模组来自 B，但人物身份和背景已融入 C 的社会结构中。
- 给出新故事的「一句话梗概」「三幕节拍表（≤ 12 节拍）」「核心人物关系图（文字描述）」「首章梗概（200 字）」。""",
    notes="请在 novel_ids 列表中按 [A, B, C] 顺序传入三个素材库。",
)

SKILL_TECHNIQUE = SkillSpec(
    id="technique_reference",
    name="写作参考 / 技法学习",
    description="分析参考作品中的技法并给出可操作的修改建议。",
    triggers=("参考 XX 的节奏", "学一下对话技巧", "分析这段为什么感人"),
    required_files=(),
    optional_files=(
        "4_技法库/高光场景索引.md",
        "4_技法库/语言质地样本.md",
        "5_分卷内容/分卷摘要与功能.md",
    ),
    inputs=(
        _input("focus_area", "想学习的技法维度（节奏/对话/心理/动作/氛围）", "text", required=True),
        _input("reference_quote", "想参考的原作片段（粘贴进来）", "textarea", default=""),
        _input("user_draft", "你自己的初稿", "textarea", required=True),
        _input("target_word_count", "改写后目标字数", "number", default="800", min=100, max=20000),
    ),
    prompt_template="""你是一位写作教练。用户希望学习参考作品的技法并改进自己的初稿。

## 参考作品的技法索引
{knowledge:4_技法库/高光场景索引.md}

## 参考作品的语言样本
{knowledge:4_技法库/语言质地样本.md}

## 参考作品的分卷节奏
{knowledge:5_分卷内容/分卷摘要与功能.md}

【用户希望学习的技法维度】
{focus_area}

【用户粘贴的原作片段（可空）】
{reference_quote}

【用户自己的初稿】
{user_draft}

【改写后目标字数】
{target_word_count}

任务：
1. 分析参考作品在「{focus_area}」维度的具体做法（不超过 200 字）。
2. 指出用户初稿的 3 个最关键问题。
3. 在保留用户初稿意图的前提下，对关键段落提供改写示例。
4. 确保建议不直接复制参考作品的文本，只传授可操作的技巧。""",
)

SKILL_ENRICH = SkillSpec(
    id="content_enrich",
    name="加料 / 扩写",
    description="在原著指定位置插入新场景、心理描写、扩写战斗或感情戏。",
    triggers=("给第 X 章加一段心理戏", "扩写那场战斗", "增加一个日常插曲"),
    required_files=(
        "5_分卷内容/分卷摘要与功能.md",
        "1_角色/主角.md",
        "1_角色/重要配角.md",
    ),
    optional_files=("4_技法库/语言质地样本.md",),
    inputs=(
        _input("target_chapter", "目标章节 / 卷", "text", required=True),
        _input("enrich_type", "加料类型（心理/战斗/日常/感情/对话）", "text", required=True),
        _input("extra_constraint", "风格 / 人设 / 时代限制", "textarea", default=""),
        _input("insert_position", "插入位置（开头/中段/末尾）", "text", default="中段"),
        _input("target_word_count", "目标字数", "number", default="1000", min=100, max=20000),
    ),
    prompt_template="""你将在不破坏原著情节的前提下，为指定章节添加新内容。

## 上下文（参考分卷摘要）
{knowledge:5_分卷内容/分卷摘要与功能.md}

## 人物状态
{knowledge:1_角色/主角.md}
{knowledge:1_角色/重要配角.md}

## 风格参考
{knowledge:4_技法库/语言质地样本.md}

【目标章节/卷】{target_chapter}
【加料类型】{enrich_type}
【插入位置】{insert_position}
【目标字数】{target_word_count}
【额外约束】{extra_constraint}

请生成可直接插入的片段，要求：
1. 保持人称、时态和语调与原作一致；
2. 不引入与已有情节矛盾的信息；
3. 标注出插入点上下文（"应插入在 XXX 之后"）以及片段的开头第一句。""",
)

SKILL_REMIX = SkillSpec(
    id="story_remix",
    name="修改 / 平行宇宙",
    description="修改某个情节走向、让角色做出不同选择、改写结局。",
    triggers=("如果主角没有 XX 会怎样", "改写第 X 卷的结局", "让反派获得救赎"),
    required_files=(
        "0_全局概览/三幕节拍表.md",
        "1_角色/关系模式库.md",
        "3_情节库/伏笔与回收记录.md",
    ),
    optional_files=("0_全局概览/主角弧光轨迹.md", "0_全局概览/核心梗概与主题.md"),
    inputs=(
        _input("change_point", "修改触发点（章/事件/角色）", "text", required=True),
        _input(
            "change_description",
            "具体的修改方式",
            "textarea",
            required=True,
        ),
        _input("extend_impact", "是否要推导蝴蝶效应（是/否）", "text", default="是"),
    ),
    prompt_template="""你是一名平行宇宙故事生成器。用户想对原作的某个节点进行修改。

## 原作节拍表
{knowledge:0_全局概览/三幕节拍表.md}

## 人物关系模组
{knowledge:1_角色/关系模式库.md}

## 伏笔网络
{knowledge:3_情节库/伏笔与回收记录.md}

## 主角弧光
{knowledge:0_全局概览/主角弧光轨迹.md}

## 核心梗概
{knowledge:0_全局概览/核心梗概与主题.md}

【修改触发点】{change_point}
【修改方式】{change_description}
【是否推导蝴蝶效应】{extend_impact}

任务：
1. 分析这个修改对后续节拍、人物关系和伏笔的连锁影响（{extend_impact} == "是" 时展开）。
2. 重新规划从修改点开始的后续节拍表（不超过 12 个节拍）。
3. 写出修改点处的新场景梗概（300 字）和第一段正文（不少于 500 字）。""",
)


SKILL_REGISTRY: dict[str, SkillSpec] = {
    spec.id: spec
    for spec in (
        SKILL_CONTINUE,
        SKILL_AU_FANFIC,
        SKILL_FUSION,
        SKILL_TECHNIQUE,
        SKILL_ENRICH,
        SKILL_REMIX,
    )
}


# ---------------------------------------------------------------------------
# 创作模块专用 Skill：story_outline / chapter_writer
#
# 这两个 Skill 供 services.generation 内部调用（不走 API 路由），不注册到
# SKILL_REGISTRY 也不暴露给前端。设计目标：
#
# - story_outline：输入题材/梗概/主角/世界观，输出全书章节梗概（JSON 数组）。
# - chapter_writer：输入大纲当前节拍 + 上一章末段 + 素材片段，输出该章正文
#   与结构化 JSON（角色/伏笔/情节点）。
# ---------------------------------------------------------------------------
def _input2(key, label, kind="text", **kw):
    return _input(key, label, kind, **kw)


SKILL_STORY_OUTLINE = SkillSpec(
    id="story_outline",
    name="生成全书大纲",
    description="内部 Skill：根据题材/主角/世界观生成章节级三幕节拍大纲（JSON）。",
    triggers=(),
    inputs=(
        _input2("title", "书名", "text", required=True),
        _input2("genre", "题材", "text", default=""),
        _input2("logline", "一句话梗概", "textarea", required=True),
        _input2("worldview", "世界观设定", "textarea", default=""),
        _input2("protagonist", "主角简介", "textarea", default=""),
        _input2("total_chapters", "总章节数", "number", default="10", min=1, max=200),
        _input2("style_hint", "风格提示", "text", default=""),
    ),
    prompt_template="""你是一名长篇小说策划编辑。请基于以下信息，为一本新书规划一份**章节级三幕大纲**。

## 书名
{title}

## 题材
{genre}

## 一句话梗概
{logline}

## 世界观
{worldview}

## 主角
{protagonist}

## 风格
{style_hint}

【总章节数】{total_chapters}

## 输出要求（严格 JSON 格式）

只输出 **一个合法 JSON 数组**，不要任何额外说明、Markdown 围栏或注释。
每个元素形如：

{{
  "order_index": 0,                    // 从 0 开始
  "title": "第 1 章 章节标题",        // 含「第 N 章」前缀
  "beat": "节拍功能，如：起、触发事件、首次挫败、转折点、中点、危机、高潮、收束", 
  "synopsis": "200-400 字本章梗概，包含冲突/转折/结尾钩子",
  "key_events": ["事件 1", "事件 2"],  // 至少 1 项
  "foreshadowing": ["本章埋设的伏笔 ID 或描述"]   // 可空数组
}}

要点：
- 严格三幕结构：起（~25%）→承转（~50%）→合（~25%）。
- 主角弧光在高潮章完成关键转变。
- 最后 1-2 章给出收束 + 钩子（便于续写）。
- 总章节数 = {total_chapters}。""",
)


SKILL_CHAPTER_WRITER = SkillSpec(
    id="chapter_writer",
    name="生成单章正文",
    description="内部 Skill：根据当前节拍 + 上下文生成单章正文与结构化摘要。",
    triggers=(),
    required_files=(),  # 由调用方动态注入
    inputs=(
        _input2("title", "书名", "text", required=True),
        _input2("chapter_index", "章序号（从 1 开始）", "number", required=True, min=1, max=200),
        _input2("chapter_title", "本章标题", "text", required=True),
        _input2("beat", "节拍功能", "text", required=True),
        _input2("synopsis", "本章梗概", "textarea", required=True),
        _input2("previous_chapter_tail", "上一章末段（≤1500 字）", "textarea", default=""),
        _input2("running_state", "当前主角/世界状态摘要", "textarea", default=""),
        _input2("foreshadowing_to_pay", "本章应回收的伏笔", "textarea", default=""),
        _input2("foreshadowing_to_plant", "本章应埋设的伏笔", "textarea", default=""),
        _input2("style_hint", "风格提示", "text", default=""),
        _input2("target_word_count", "目标字数", "number", default="2000", min=200, max=20000),
    ),
    prompt_template="""你是一位长篇小说作家，正在为《{title}》撰写第 {chapter_index} 章。

## 本章节拍
{beat}

## 本章梗概（200-400 字）
{synopsis}

## 上一章末尾（用于衔接，约 1500 字内）
{previous_chapter_tail}

## 当前主角/世界状态
{running_state}

## 本章应回收的伏笔
{foreshadowing_to_pay}

## 本章应埋设的新伏笔
{foreshadowing_to_plant}

## 风格
{style_hint}

【目标字数】{target_word_count}

## 输出要求

只输出**严格 JSON**，包含两个字段：

{{
  "title": "{chapter_title}",
  "content": "本章正文…（目标 {target_word_count} 字左右）",
  "structured": {{
    "summary": "本章 80-150 字内容摘要",
    "key_events": ["事件 1", "事件 2"],
    "characters_involved": ["人物 1", "人物 2"],
    "foreshadowing_planted": ["本章新埋的伏笔"],
    "foreshadowing_paid":   ["本章回收的伏笔"],
    "character_state_delta": "主角/关键配角的状态变化（80 字内）"
  }}
}}

写作约束：
- 章首第一行必须是「{chapter_title}」，与 {chapter_index} 匹配。
- 直接写正文，不要「好的/以下是」之类客套。
- 时态/视角/语调与上一章保持一致。
- 不要为了凑字数空话注水。""",
)


# 内部 Skill 集合（不通过 /skills 路由暴露）
INTERNAL_SKILLS: dict[str, SkillSpec] = {
    SKILL_STORY_OUTLINE.id: SKILL_STORY_OUTLINE,
    SKILL_CHAPTER_WRITER.id: SKILL_CHAPTER_WRITER,
}


# ---------------------------------------------------------------------------
# Skill 元数据
# ---------------------------------------------------------------------------
def list_skills() -> list[SkillDefinition]:
    return [spec.to_definition() for spec in SKILL_REGISTRY.values()]


def get_skill(skill_id: str) -> SkillSpec:
    spec = SKILL_REGISTRY.get(skill_id)
    if spec is None:
        raise SkillNotFound(f"skill {skill_id!r} 不存在")
    return spec


# ---------------------------------------------------------------------------
# 素材解析
# ---------------------------------------------------------------------------
def _coerce_novel_ids(payload: SkillRunRequest) -> list[int]:
    """把 payload 中的公共 ID 列表转换为内部 int 列表。

    - 接受 ``SkillRunRequest.novel_ids``（list[str]），逐个校验 + 解析；
    - 跳过空串与非法格式（Pydantic 字段级 ``pattern`` 已保证格式）。
    """
    out: list[int] = []
    for n in payload.novel_ids or []:
        if not n:
            continue
        try:
            out.append(parse_novel(n))
        except Exception:
            # 非法格式：忽略（不应到达这里，schema 已校验）
            continue
    return out


def _resolve_materials(
    spec: SkillSpec, payload: SkillRunRequest
) -> dict[str, str]:
    """根据 Skill 描述与请求解析要注入的素材文件。

    返回 ``{placeholder_key: text}``，如
    ``{"0_全局概览/核心梗概与主题.md": "..."}``。
    """
    novel_ids = _coerce_novel_ids(payload)
    if not novel_ids:
        raise SkillInvalidInput("请至少提供一份素材库 novel_id")

    # 单素材库场景：直接使用第一个 novel_id
    primary_novel_id = novel_ids[0]
    # 多素材库时按 A/B/C 顺序
    if spec.multi_novel and len(novel_ids) >= 3:
        aliases = {
            "A": novel_ids[0],
            "B": novel_ids[1],
            "C": novel_ids[2],
        }
    else:
        aliases = {}

    # 显式 material_paths 优先
    explicit = list(payload.material_paths or [])

    def _load(novel_id: int, rel_path: str) -> str | None:
        """素材加载：先 material_files，再 project_artifacts（oh-story 体系）。"""
        # 1) 老 material_files
        try:
            return read_material(novel_id, rel_path)
        except ExtractionNotFound:
            pass
        # 2) project_artifacts：精确路径
        try:
            from services.story_artifacts import get_artifact
            art = get_artifact(novel_id, rel_path)
            return art.content
        except Exception:
            pass
        # 3) project_artifacts：按 basename 兜底（兼容 oh-story 路径命名）
        try:
            from services.story_artifacts import list_artifacts
            base = rel_path.rsplit("/", 1)[-1]
            for art in list_artifacts(novel_id):
                if art.rel_path.rsplit("/", 1)[-1] == base:
                    return art.content
        except Exception:
            pass
        return None

    selected: dict[str, str] = {}
    pending = explicit or list(spec.required_files) + list(spec.optional_files)
    for entry in pending:
        # 形如 "A/0_全局概览/三幕节拍表.md"
        if "/" in entry and entry.split("/", 1)[0] in aliases:
            alias, rel = entry.split("/", 1)
            text = _load(aliases[alias], rel)
            if text is not None:
                selected[entry] = text
            continue
        # 普通相对路径：优先 primary_novel_id
        text = _load(primary_novel_id, entry)
        if text is not None:
            selected[entry] = text

    return selected


# ---------------------------------------------------------------------------
# Prompt 渲染
# ---------------------------------------------------------------------------
def _render_prompt(
    spec: SkillSpec,
    payload: SkillRunRequest,
    materials: dict[str, str],
) -> str:
    inputs = payload.inputs or {}
    novel_ids = _coerce_novel_ids(payload)
    primary_title = _safe_title(novel_ids[0]) if novel_ids else "（未指定）"
    template = spec.prompt_template

    # 替换 {input:KEY}
    for key in [i["key"] for i in spec.inputs]:
        template = template.replace("{" + key + "}", str(inputs.get(key, "")))

    # 替换 {title}
    template = template.replace("{title}", primary_title)
    # 替换多作品标记
    if spec.multi_novel:
        mapping = {
            "structure_source": _safe_title(novel_ids[0]) if len(novel_ids) > 0 else "",
            "character_source": _safe_title(novel_ids[1]) if len(novel_ids) > 1 else "",
            "world_source": _safe_title(novel_ids[2]) if len(novel_ids) > 2 else "",
        }
        for k, v in mapping.items():
            template = template.replace("{" + k + "}", v)

    # 替换 {knowledge:rel_path}
    import re as _re

    pattern = _re.compile(r"\{knowledge:([^}]+)\}")

    def _sub(match: _re.Match[str]) -> str:
        key = match.group(1).strip()
        text = materials.get(key)
        if text is None:
            return f"_（未提供 {key}）_"
        # 去除 YAML 头，保留正文（更利于 LLM 理解）
        if text.startswith("---"):
            end = text.find("\n---", 3)
            if end != -1:
                text = text[end + 4 :].lstrip("\n")
        return text.strip()

    return pattern.sub(_sub, template)


def _safe_title(novel_id: int) -> str:
    try:
        return get_novel(novel_id).title
    except Exception:  # noqa: BLE001
        return f"novel_{novel_id}"


# ---------------------------------------------------------------------------
# Skill 执行
# ---------------------------------------------------------------------------
def run_skill(payload: SkillRunRequest) -> SkillRunOut:
    spec = get_skill(payload.skill_id)
    novel_id = _coerce_novel_ids(payload)
    primary_novel_id = novel_id[0] if novel_id else None
    model_internal_id = parse_model(payload.model_id) if payload.model_id else None

    # 0) 前置校验：必填项 / 必填素材库应当立刻抛 SkillInvalidInput，
    #    这样 API 层会返回 400 而不是把错误吞到 skill_runs.error_message。
    #    这些校验失败不会污染历史记录。
    _validate_required_inputs(spec, payload.inputs or {})
    if not primary_novel_id:
        raise SkillInvalidInput("请至少提供一份素材库 novel_id")

    # 1) 先入库 pending
    now = utcnow_iso()
    inputs_json = json.dumps(payload.inputs or {}, ensure_ascii=False)
    with db_session() as conn:
        cursor = conn.execute(
            """
            INSERT INTO skill_runs (
                skill_id, skill_name, model_id, inputs_json,
                loaded_files_json, prompt, output, status,
                elapsed_ms, error_message, created_at, updated_at
            ) VALUES (?, ?, ?, ?, '[]', '', '', 'pending', 0, '', ?, ?)
            """,
            (spec.id, spec.name, model_internal_id, inputs_json, now, now),
        )
        run_id = cursor.lastrowid

    return _execute_run(run_id, spec, payload, primary_novel_id)


def _validate_required_inputs(spec: SkillSpec, inputs: dict[str, str]) -> None:
    """校验必填输入项 + 数字范围 + 正则。失败抛 SkillInvalidInput。

    规则：
    - ``required=True`` 时字段非空；
    - ``kind=number`` 时：尝试把值解析为 float，按 ``min``/``max`` 截断校验；
    - ``pattern``：用 ``re.fullmatch`` 校验字符串。
    """
    import re

    for item in spec.inputs:
        key = item.get("key")
        if not key:
            continue
        label = item.get("label") or key
        raw = (inputs.get(key) or "").strip()
        if item.get("required") and not raw:
            raise SkillInvalidInput(f"技能 {spec.id} 缺少必填项：{label}")
        if not raw:
            continue
        if item.get("kind") == "number":
            try:
                num = float(raw)
            except ValueError as exc:
                raise SkillInvalidInput(
                    f"技能 {spec.id} 字段 {label} 必须是数字：{raw!r}"
                ) from exc
            lo = item.get("min")
            hi = item.get("max")
            if lo is not None and num < float(lo):
                raise SkillInvalidInput(
                    f"技能 {spec.id} 字段 {label} 不能小于 {lo}"
                )
            if hi is not None and num > float(hi):
                raise SkillInvalidInput(
                    f"技能 {spec.id} 字段 {label} 不能大于 {hi}"
                )
        pattern = item.get("pattern")
        if pattern:
            try:
                if not re.fullmatch(pattern, raw):
                    raise SkillInvalidInput(
                        f"技能 {spec.id} 字段 {label} 格式不正确"
                    )
            except re.error as exc:
                # 配置错误不应阻塞用户——记录到错误消息里但放行
                raise SkillInvalidInput(
                    f"技能 {spec.id} 字段 {label} 校验规则非法: {exc}"
                ) from exc


def _execute_run(
    run_id: int, spec: SkillSpec, payload: SkillRunRequest, primary_novel_id: int | None
) -> SkillRunOut:
    started = time.perf_counter()
    model_internal_id = parse_model(payload.model_id) if payload.model_id else None
    try:
        materials = _resolve_materials(spec, payload)
        prompt = _render_prompt(spec, payload, materials)
        loaded = sorted(materials.keys())

        with db_session() as conn:
            conn.execute(
                "UPDATE skill_runs SET status='running', prompt=?, "
                "loaded_files_json=?, updated_at=? WHERE id=?",
                (
                    prompt,
                    json.dumps(loaded, ensure_ascii=False),
                    utcnow_iso(),
                    run_id,
                ),
            )

        try:
            output = chat_completion(
                [{"role": "user", "content": prompt}],
                model_id=model_internal_id,
                temperature=0.7,
                max_tokens=4096,
            )
        except LLMError as exc:
            raise SkillInvalidInput(f"LLM 调用失败：{exc}") from exc

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        with db_session() as conn:
            conn.execute(
                "UPDATE skill_runs SET status='done', output=?, elapsed_ms=?, "
                "updated_at=? WHERE id=?",
                (output, elapsed_ms, utcnow_iso(), run_id),
            )
        return get_run(run_id)
    except Exception as exc:  # noqa: BLE001
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        with db_session() as conn:
            conn.execute(
                "UPDATE skill_runs SET status='failed', error_message=?, "
                "elapsed_ms=?, updated_at=? WHERE id=?",
                (str(exc), elapsed_ms, utcnow_iso(), run_id),
            )
        return get_run(run_id)


def schedule_run(payload: SkillRunRequest) -> SkillRunOut:
    """异步入口：先创建 pending 行，再后台执行。"""
    spec = get_skill(payload.skill_id)
    novel_id = _coerce_novel_ids(payload)
    primary_novel_id = novel_id[0] if novel_id else None
    model_internal_id = parse_model(payload.model_id) if payload.model_id else None
    now = utcnow_iso()
    inputs_json = json.dumps(payload.inputs or {}, ensure_ascii=False)
    with db_session() as conn:
        cursor = conn.execute(
            """
            INSERT INTO skill_runs (
                skill_id, skill_name, model_id, inputs_json,
                loaded_files_json, prompt, output, status,
                elapsed_ms, error_message, created_at, updated_at
            ) VALUES (?, ?, ?, ?, '[]', '', '', 'pending', 0, '', ?, ?)
            """,
            (spec.id, spec.name, model_internal_id, inputs_json, now, now),
        )
        run_id = cursor.lastrowid

    # BackgroundTasks 接收可调用对象；这里我们包一层闭包以捕获 run_id
    import threading

    def _runner():
        try:
            _execute_run(run_id, spec, payload, primary_novel_id)
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=_runner, daemon=True).start()
    return get_run(run_id)


# ---------------------------------------------------------------------------
# 任务历史
# ---------------------------------------------------------------------------
def get_run(run_id: int) -> SkillRunOut:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM skill_runs WHERE id = ?", (run_id,)
        ).fetchone()
    if row is None:
        raise SkillNotFound(f"skill run {run_id} not found")
    return _row_to_run(row)


def list_runs(skill_id: str | None = None, limit: int = 50) -> list[SkillRunSummary]:
    sql = "SELECT * FROM skill_runs"
    params: list[Any] = []
    if skill_id:
        sql += " WHERE skill_id = ?"
        params.append(skill_id)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(limit, 200)))
    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_run_summary(r) for r in rows]


def _row_to_run(row: sqlite3.Row) -> SkillRunOut:
    return SkillRunOut(
        id=make_run(row["id"]),
        skill_id=row["skill_id"],
        skill_name=row["skill_name"] or "",
        model_id=make_model(row["model_id"]) if row["model_id"] else None,
        status=row["status"],
        elapsed_ms=row["elapsed_ms"] or 0,
        error_message=row["error_message"] or "",
        inputs_json=row["inputs_json"] or "{}",
        loaded_files_json=row["loaded_files_json"] or "[]",
        output=row["output"] or "",
        created_at=row["created_at"] or "",
        updated_at=row["updated_at"] or "",
    )


def _row_to_run_summary(row: sqlite3.Row) -> SkillRunSummary:
    return SkillRunSummary(
        id=make_run(row["id"]),
        skill_id=row["skill_id"],
        skill_name=row["skill_name"] or "",
        model_id=make_model(row["model_id"]) if row["model_id"] else None,
        status=row["status"],
        elapsed_ms=row["elapsed_ms"] or 0,
        created_at=row["created_at"] or "",
    )


__all__ = (
    "SkillSpec",
    "SKILL_REGISTRY",
    "SkillNotFound",
    "SkillInvalidInput",
    "list_skills",
    "get_skill",
    "run_skill",
    "schedule_run",
    "get_run",
    "list_runs",
)
