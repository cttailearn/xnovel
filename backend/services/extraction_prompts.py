"""提取模块（Extraction）使用的 LLM 提示词模板。

集中维护两轮任务的所有 prompt 字符串，便于：
- 后续按作品类型/语种切换 prompt 风格
- 在前端 UI 中预览、调试 prompt
- 在不回源码的情况下做"换 prompt 重跑"实验
"""
from __future__ import annotations

import json
from typing import Any

# ---------------------------------------------------------------------------
# 通用系统 prompt
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = (
    "你是一名严谨的中文长篇小说分析助手。任务是阅读用户提供的小说片段并完成结构化抽取。"
    "请严格按 JSON 格式输出；除 JSON 外不要输出任何解释、Markdown 围栏或前后缀。"
    "所有抽取内容必须能在原文中找到依据；无法判断的字段请填 null 或空数组，"
    "切勿凭空虚构。涉及原创表达时只提炼'思想 / 模组'，不要照抄原文长段。"
)

# ---------------------------------------------------------------------------
# 第一轮：分块级"场景节拍 + 角色出场 + 伏笔"抽取
# ---------------------------------------------------------------------------
PER_BLOCK_USER_PROMPT = """小说：《{title}》
当前块覆盖章节范围：{chapter_range}
本块字符数：{char_count}

请阅读下面的"小说片段"，抽取并以严格 JSON 形式返回（不要包在 ```json 等围栏里）：
{{
  "summary": "用一段话（<= 200 字）简述本块的情节发展",
  "new_characters": [
    {{
      "name": "姓名（无则空）",
      "identity": "身份简述",
      "tags": ["性格标签"],
      "desire": "核心欲望",
      "relation_to_mc": "与主角的关系"
    }}
  ],
  "key_events": [
    {{
      "event": "事件描述",
      "emotion_peak": 1,
      "function": "铺垫|转折|高潮|情感|揭示",
      "foreshadowing": "埋设伏笔描述，无则空字符串"
    }}
  ],
  "world_building": [
    {{
      "topic": "主题（力量体系/社会结构/历史事件/地理/规则）",
      "content": "设定简述"
    }}
  ],
  "highlight_scenes": [
    {{
      "title": "高光场景名",
      "tag": "对话|心理|动作|氛围|悬念|反转",
      "gist": "场景梗概（<= 100 字）",
      "quote": "可作为风格参考的原文短句（<= 60 字）"
    }}
  ],
  "language_samples": [
    "可作为语言风格参考的短句/段落片段，每条 <= 80 字"
  ]
}}

限制：
- new_characters 至多 8 个，key_events 至多 5 个
- highlight_scenes 至多 3 个
- language_samples 至多 5 条

小说片段：
\"\"\"
{chunk_text}
\"\"\"
"""


# ---------------------------------------------------------------------------
# 第二轮：聚合阶段
# ---------------------------------------------------------------------------
AGG_OVERVIEW_PROMPT = """小说：《{title}》

请根据下面的「分块摘要」生成全书级 Markdown 文档，输出严格 JSON：
{{
  "core_synopsis": "全书一句话梗概 + 300 字以内的核心梗概（不要分点）",
  "themes": ["主题1", "主题2", "主题3"],
  "tone": "整体语调/类型标签（例：硬核科幻·史诗叙事）"
}}

分块摘要：
{per_block_summaries}
"""

AGG_BEAT_SHEET_PROMPT = """小说：《{title}》

请根据分块摘要 + 主角弧光碎片，输出三幕/救猫咪节拍表 JSON（最多 20 个节拍）：
{{
  "beats": [
    {{
      "name": "节拍名（如：开场画面、触发事件、推陈出新...）",
      "position": "大致位置（卷/章）",
      "event": "事件简述",
      "emotion": 1,
      "function": "节拍在全书中承担的功能"
    }}
  ]
}}

分块摘要：
{per_block_summaries}

主角弧光碎片：
{protagonist_arc}
"""

AGG_PROTAGONIST_ARC_PROMPT = """小说：《{title}》

请根据分块摘要与角色档案，输出主角内心弧光轨迹 JSON：
{{
  "name": "主角姓名",
  "initial_state": "开局时内心状态（欲望/恐惧/认知）",
  "phases": [
    {{
      "stage": "阶段名（例：觉醒 / 试炼 / 幻灭 / 觉醒 / 加冕）",
      "trigger": "触发事件",
      "inner_shift": "内心转变",
      "emotion": 1
    }}
  ],
  "final_state": "结局内心状态"
}}

分块摘要：
{per_block_summaries}

主角档案：
{protagonist_profile}
"""

AGG_RELATIONS_PROMPT = """小说：《{title}》

请根据下面的角色档案与分块摘要，提炼 5-10 个可跨作品复用的「关系模组」。
- 模组必须抽象通用，**不出现**原作具体人名/地名/作品名。
- 同一关系动态（如：亦师亦友的反派）只能出现一次。

输出严格 JSON：
{{
  "modules": [
    {{
      "name": "模组名",
      "core": "情感内核（<= 10 字）",
      "dynamic": "关系动态描述（<= 80 字）",
      "scenes": ["典型场景 1", "典型场景 2", "典型场景 3"],
      "example_pair": "原作中的示例角色对（保留原作名以供溯源，但不要扩展为剧情）"
    }}
  ]
}}

角色档案：
{characters}

分块摘要：
{per_block_summaries}
"""

AGG_WORLDBUILDING_PROMPT = """小说：《{title}》

请将各块的世界观设定聚合为结构化 JSON，输出后我方会渲染为 Markdown：
{{
  "power_systems": [{{"name": "体系名", "rules": ["规则1", "规则2"]}}],
  "social_structure": ["社会结构要点"],
  "history_events": ["重要历史事件"],
  "geography": ["重要地点 / 地理特征"],
  "other_rules": ["其它世界规则"]
}}

各块的世界观条目：
{world_building}
"""

AGG_FOREShadow_PROMPT = """小说：《{title}》

根据各块标出的伏笔，绘制伏笔网络并给出回收建议。输出严格 JSON：
{{
  "foreshadowing": [
    {{
      "id": "FS-001",
      "summary": "伏笔内容",
      "planted_at": "埋设位置（卷/章）",
      "expected_payoff_chapter": "建议回收章节",
      "payoff_hint": "回收思路/类型（揭示/反转/对照）",
      "status": "open"
    }}
  ]
}}

伏笔条目（来自各块抽取）：
{foreshadowing}
"""

AGG_TECHNIQUE_PROMPT = """小说：《{title}》

请从已标记的高光场景 + 语言样本中提炼写作技法。每条技法包含：技法名、适用情境、操作要点、可参考原作例（短引用）。

输出严格 JSON：
{{
  "techniques": [
    {{
      "name": "技法名",
      "applies_to": "适用情境（对话/心理/动作/氛围/悬念...）",
      "how_to": ["操作要点 1", "操作要点 2"],
      "reference_quote": "原作短引用（<= 60 字）"
    }}
  ]
}}

高光场景：
{highlight_scenes}

语言样本：
{language_samples}
"""

# ---------------------------------------------------------------------------
# 角色档案合并：把分块级角色卡合并为统一档案
# ---------------------------------------------------------------------------
CHAR_MERGE_PROMPT = """小说：《{title}》

以下是该角色在各分块中的抽取记录，请合并为一份角色档案 JSON：
{{
  "name": "角色姓名",
  "role": "主角|重要配角|反派|群像",
  "identity": "身份与背景",
  "tags": ["性格标签（去重合并）"],
  "desire": "核心欲望",
  "fear": "核心恐惧 / 弱点（可推断）",
  "arc_summary": "弧光综述（<= 150 字）",
  "appearance_chapters": ["主要出场章节"]
}}

各分块记录（JSON 数组）：
{per_role_blocks}
"""


# ---------------------------------------------------------------------------
# 渲染辅助
# ---------------------------------------------------------------------------
def render_per_block_prompt(
    *, title: str, chapter_range: str, char_count: int, chunk_text: str
) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": _safe_format(
                PER_BLOCK_USER_PROMPT,
                title=title,
                chapter_range=chapter_range or "未知章节范围",
                char_count=char_count,
                chunk_text=chunk_text,
            ),
        },
    ]


def _join_blocks(blocks: list[dict[str, Any]], keys: tuple[str, ...]) -> str:
    """将若干分块结构化结果以「分块 N」形式拼成纯文本，供聚合 prompt 使用。"""
    parts: list[str] = []
    for i, b in enumerate(blocks, start=1):
        parts.append(f"--- 分块 {i} ---")
        for k in keys:
            v = b.get(k)
            if v in (None, "", [], {}):
                continue
            parts.append(f"{k}: {json.dumps(v, ensure_ascii=False)}")
    return "\n".join(parts)


def _safe_format(template: str, **kwargs: Any) -> str:
    """``str.format`` 的安全包装：先转义模板中残留的 ``{`` / ``}``，再做替换。"""
    # 把模板里所有孤立的 { } 转义为 {{ }}，但保留我们已知的命名占位符
    safe = template
    for key in kwargs:
        safe = safe.replace("{" + key + "}", "\x00" + key + "\x01")
    safe = safe.replace("{", "{{").replace("}", "}}")
    for key, value in kwargs.items():
        token = "{{" + "\x00" + key + "\x01" + "}}"
        safe = safe.replace(token, "{" + key + "}")
    safe = safe.replace("\x00", "").replace("\x01", "")
    return safe.format(**kwargs)


def render_aggregate_prompts(per_block_results: list[dict[str, Any]]) -> dict[str, list[dict[str, str]]]:
    """一次性生成所有聚合阶段所需的 messages 字典。"""
    summaries = _join_blocks(per_block_results, ("summary",))
    characters = _join_blocks(per_block_results, ("new_characters",))
    world = _join_blocks(per_block_results, ("world_building",))
    highlights = _join_blocks(per_block_results, ("highlight_scenes",))
    samples = _join_blocks(per_block_results, ("language_samples",))
    fores = []
    for b in per_block_results:
        for ev in b.get("key_events") or []:
            if isinstance(ev, dict) and ev.get("foreshadowing"):
                fores.append(
                    {
                        "block": b.get("block_index"),
                        "summary": ev.get("foreshadowing"),
                        "planted_at": ev.get("event"),
                    }
                )
    foreshadowing = json.dumps(fores, ensure_ascii=False, indent=2)

    protagonist_seed = next(
        (
            ch
            for b in per_block_results
            for ch in (b.get("new_characters") or [])
            if isinstance(ch, dict) and (ch.get("relation_to_mc") or "").strip()
        ),
        None,
    )
    protagonist_name = (
        protagonist_seed.get("name", "未命名") if protagonist_seed else "未命名"
    )
    protagonist_profile = json.dumps(
        protagonist_seed or {}, ensure_ascii=False, indent=2
    )

    return {
        "overview": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": _safe_format(
                    AGG_OVERVIEW_PROMPT,
                    title=protagonist_name,
                    per_block_summaries=summaries,
                ),
            },
        ],
        "beat_sheet": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": _safe_format(
                    AGG_BEAT_SHEET_PROMPT,
                    title=protagonist_name,
                    per_block_summaries=summaries,
                    protagonist_arc="（由聚合阶段同步生成）",
                ),
            },
        ],
        "protagonist_arc": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": _safe_format(
                    AGG_PROTAGONIST_ARC_PROMPT,
                    title=protagonist_name,
                    per_block_summaries=summaries,
                    protagonist_profile=protagonist_profile or "{}",
                ),
            },
        ],
        "relations": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": _safe_format(
                    AGG_RELATIONS_PROMPT,
                    title=protagonist_name,
                    characters=characters or "（无）",
                    per_block_summaries=summaries,
                ),
            },
        ],
        "worldbuilding": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": _safe_format(
                    AGG_WORLDBUILDING_PROMPT,
                    title=protagonist_name,
                    world_building=world or "（无）",
                ),
            },
        ],
        "foreshadowing": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": _safe_format(
                    AGG_FOREShadow_PROMPT,
                    title=protagonist_name,
                    foreshadowing=foreshadowing or "[]",
                ),
            },
        ],
        "technique": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": _safe_format(
                    AGG_TECHNIQUE_PROMPT,
                    title=protagonist_name,
                    highlight_scenes=highlights or "（无）",
                    language_samples=samples or "（无）",
                ),
            },
        ],
    }


__all__ = (
    "SYSTEM_PROMPT",
    "render_per_block_prompt",
    "render_aggregate_prompts",
    "CHAR_MERGE_PROMPT",
)
