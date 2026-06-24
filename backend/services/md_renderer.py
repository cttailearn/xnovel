"""将 LLM 抽取的 JSON 结果渲染为带 YAML front-matter 的 Markdown 文件。

输出目录约定（以 ``{root}/{novel_id}/{job_id}/`` 为根）：

    0_全局概览/
        核心梗概与主题.md
        三幕节拍表.md
        主角弧光轨迹.md
    1_角色/
        主角.md
        重要配角.md
        关系模式库.md
    2_世界观/
        核心设定与规则.md
    3_情节库/
        伏笔与回收记录.md
    4_技法库/
        高光场景索引.md
        语言质地样本.md
    5_分卷内容/
        分卷摘要与功能.md
    _raw/
        per_block_<n>.json     每块原始抽取结果（机器可解析）
        aggregate_<key>.json   聚合阶段各文件原始 JSON
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

# ---------------------------------------------------------------------------
# 目录清单
# ---------------------------------------------------------------------------
MATERIAL_LAYOUT: tuple[tuple[str, str, str], ...] = (
    ("0_全局概览", "核心梗概与主题.md", "core_synopsis"),
    ("0_全局概览", "三幕节拍表.md", "beat_sheet"),
    ("0_全局概览", "主角弧光轨迹.md", "protagonist_arc"),
    ("1_角色", "主角.md", "main_character"),
    ("1_角色", "重要配角.md", "supporting_characters"),
    ("1_角色", "关系模式库.md", "relation_modules"),
    ("2_世界观", "核心设定与规则.md", "worldbuilding"),
    ("3_情节库", "伏笔与回收记录.md", "foreshadowing"),
    ("4_技法库", "高光场景索引.md", "highlight_scenes"),
    ("4_技法库", "语言质地样本.md", "language_samples"),
    ("5_分卷内容", "分卷摘要与功能.md", "block_summaries"),
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _yaml_escape(value: str) -> str:
    return value.replace('"', '\\"')


def front_matter(meta: dict[str, Any]) -> str:
    lines = ["---"]
    for key, value in meta.items():
        if isinstance(value, list):
            if not value:
                lines.append(f"{key}: []")
            else:
                lines.append(f"{key}:")
                for item in value:
                    lines.append(f"  - {_yaml_escape(str(item))}")
        elif value is None or value == "":
            lines.append(f"{key}: \"\"")
        else:
            lines.append(f'{key}: "{_yaml_escape(str(value))}"')
    lines.append("---")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 各级渲染
# ---------------------------------------------------------------------------
def render_core_synopsis(data: dict[str, Any]) -> str:
    synopsis = (data.get("core_synopsis") or "").strip()
    themes = data.get("themes") or []
    tone = (data.get("tone") or "").strip()
    body = ["## 全书一句话梗概", "", synopsis.split("。", 1)[0] + "。" if synopsis else "_待补全_", ""]
    body.append("## 核心梗概")
    body.append("")
    body.append(synopsis or "_待补全_")
    body.append("")
    if themes:
        body.append("## 核心主题")
        body.append("")
        body.extend(f"- {t}" for t in themes)
        body.append("")
    if tone:
        body.append(f"> 整体语调：{tone}")
    return "\n".join(body)


def render_beat_sheet(data: dict[str, Any]) -> str:
    beats = data.get("beats") or []
    lines = ["## 节拍表（救猫咪结构）", ""]
    if not beats:
        lines.append("_尚未生成_")
        return "\n".join(lines)
    lines.append("| # | 节拍 | 位置 | 事件 | 情绪 | 功能 |")
    lines.append("|---|------|------|------|------|------|")
    for i, beat in enumerate(beats, 1):
        lines.append(
            f"| {i} | {beat.get('name', '')} | {beat.get('position', '')} | "
            f"{beat.get('event', '')} | {beat.get('emotion', '')} | {beat.get('function', '')} |"
        )
    return "\n".join(lines)


def render_protagonist_arc(data: dict[str, Any]) -> str:
    lines = [f"## 主角弧光：{data.get('name', '未命名')}", ""]
    lines.append("### 开局状态")
    lines.append("")
    lines.append(data.get("initial_state") or "_待补全_")
    lines.append("")
    lines.append("### 阶段变化")
    lines.append("")
    for phase in data.get("phases") or []:
        lines.append(f"#### {phase.get('stage', '阶段')}")
        lines.append(f"- 触发：{phase.get('trigger', '')}")
        lines.append(f"- 内心转变：{phase.get('inner_shift', '')}")
        lines.append(f"- 情绪值：{phase.get('emotion', '')}/10")
        lines.append("")
    lines.append("### 终局状态")
    lines.append("")
    lines.append(data.get("final_state") or "_待补全_")
    return "\n".join(lines)


def render_main_character(data: dict[str, Any]) -> str:
    if not data:
        return "_待补全_"
    lines = [
        f"## {data.get('name', '主角')}",
        "",
        f"- 身份：{data.get('identity', '')}",
        f"- 角色：{data.get('role', '')}",
        f"- 核心欲望：{data.get('desire', '')}",
        f"- 核心恐惧：{data.get('fear', '')}",
        "",
        "### 性格标签",
        "",
    ]
    tags = data.get("tags") or []
    if tags:
        lines.append("、".join(tags))
    else:
        lines.append("_（无）_")
    lines.append("")
    lines.append("### 弧光综述")
    lines.append("")
    lines.append(data.get("arc_summary") or "_待补全_")
    return "\n".join(lines)


def render_supporting_characters(items: list[dict[str, Any]]) -> str:
    if not items:
        return "_暂无重要配角_"
    out: list[str] = ["## 重要配角", ""]
    for ch in items:
        out.append(f"### {ch.get('name', '未命名')}")
        out.append(f"- 身份：{ch.get('identity', '')}")
        out.append(f"- 与主角关系：{ch.get('relation_to_mc', '')}")
        out.append(f"- 核心欲望：{ch.get('desire', '')}")
        tags = ch.get("tags") or []
        if tags:
            out.append("- 性格标签：" + "、".join(tags))
        out.append("")
    return "\n".join(out)


def render_relation_modules(data: dict[str, Any]) -> str:
    modules = data.get("modules") or []
    if not modules:
        return "_待补全_"
    out = ["## 关系模组库", ""]
    for m in modules:
        out.append(f"### {m.get('name', '模组')}")
        out.append(f"- **情感内核**：{m.get('core', '')}")
        out.append(f"- **关系动态**：{m.get('dynamic', '')}")
        scenes = m.get("scenes") or []
        if scenes:
            out.append("- **典型场景**：" + " / ".join(scenes))
        if m.get("example_pair"):
            out.append(f"- **原作示例**：{m.get('example_pair')}")
        out.append("")
    return "\n".join(out)


def render_worldbuilding(data: dict[str, Any]) -> str:
    out: list[str] = ["## 世界观设定", ""]
    powers = data.get("power_systems") or []
    if powers:
        out.append("### 力量 / 规则体系")
        out.append("")
        for sys in powers:
            out.append(f"- **{sys.get('name', '')}**：" + "；".join(sys.get("rules") or []))
        out.append("")
    social = data.get("social_structure") or []
    if social:
        out.append("### 社会结构")
        out.append("")
        out.extend(f"- {s}" for s in social)
        out.append("")
    history = data.get("history_events") or []
    if history:
        out.append("### 历史事件")
        out.append("")
        out.extend(f"- {h}" for h in history)
        out.append("")
    geo = data.get("geography") or []
    if geo:
        out.append("### 地理与势力范围")
        out.append("")
        out.extend(f"- {g}" for g in geo)
        out.append("")
    other = data.get("other_rules") or []
    if other:
        out.append("### 其它世界规则")
        out.append("")
        out.extend(f"- {o}" for o in other)
    if not any([powers, social, history, geo, other]):
        out.append("_待补全_")
    return "\n".join(out)


def render_foreshadowing(data: dict[str, Any]) -> str:
    items = data.get("foreshadowing") or []
    if not items:
        return "_待补全_"
    out = ["## 伏笔与回收", ""]
    out.append("| ID | 伏笔 | 埋设位置 | 建议回收 | 类型 | 状态 |")
    out.append("|----|------|----------|----------|------|------|")
    for f in items:
        out.append(
            f"| {f.get('id', '')} | {f.get('summary', '')} | {f.get('planted_at', '')} "
            f"| {f.get('expected_payoff_chapter', '')} | {f.get('payoff_hint', '')} "
            f"| {f.get('status', 'open')} |"
        )
    return "\n".join(out)


def render_highlight_scenes(per_block: list[dict[str, Any]]) -> str:
    collected: list[dict[str, Any]] = []
    for b in per_block:
        for hs in b.get("highlight_scenes") or []:
            if isinstance(hs, dict):
                collected.append(hs)
    if not collected:
        return "_待补全_"
    out = ["## 高光场景索引", ""]
    for i, hs in enumerate(collected, 1):
        out.append(f"### {i}. {hs.get('title', '未命名')}")
        out.append(f"- 类型：{hs.get('tag', '')}")
        out.append(f"- 场景：{hs.get('gist', '')}")
        quote = hs.get("quote") or ""
        if quote:
            out.append(f"> {quote}")
        out.append("")
    return "\n".join(out)


def render_language_samples(per_block: list[dict[str, Any]]) -> str:
    samples: list[str] = []
    for b in per_block:
        for s in b.get("language_samples") or []:
            if isinstance(s, str) and s.strip():
                samples.append(s.strip())
    if not samples:
        return "_待补全_"
    out = ["## 语言质地样本", ""]
    for s in samples:
        out.append(f"> {s}")
        out.append("")
    return "\n".join(out)


def render_block_summaries(per_block: list[dict[str, Any]]) -> str:
    if not per_block:
        return "_待补全_"
    out = ["## 分卷/分块摘要", ""]
    for b in per_block:
        idx = b.get("block_index")
        rng = b.get("chapter_range") or "未知章节范围"
        out.append(f"### 块 {idx + 1 if idx is not None else '?'}（{rng}）")
        out.append("")
        out.append(b.get("summary") or "_无摘要_")
        events = b.get("key_events") or []
        if events:
            out.append("")
            out.append("**关键事件**：")
            for ev in events:
                out.append(
                    f"- {ev.get('event', '')}（情绪 {ev.get('emotion_peak', '?')}/10，"
                    f"功能 {ev.get('function', '?')}）"
                )
        if b.get("foreshadowing_summary"):
            out.append("")
            out.append(f"**伏笔**：{b['foreshadowing_summary']}")
        out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# 写入辅助
# ---------------------------------------------------------------------------
def _ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def _write_text(path: Path, body: str) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return len(body)


def write_material_library(
    root: Path,
    *,
    novel_id: int,
    job_id: int,
    job_name: str,
    aggregates: dict[str, Any],
    per_block: list[dict[str, Any]],
    extra_meta: dict[str, Any] | None = None,
) -> list[tuple[str, str, str, int]]:
    """将所有 MD 文件写入指定根目录；返回 (rel_path, category, key, char_count) 列表。"""
    base_meta = {
        "novel_id": novel_id,
        "job_id": job_id,
        "job_name": job_name,
        "generated_at": _now_iso(),
    }
    if extra_meta:
        base_meta.update(extra_meta)

    raw_dir = root / "_raw"
    _ensure_dir(raw_dir)

    # 1) 原始 JSON 备份
    written: list[tuple[str, str, str, int]] = []
    for i, blk in enumerate(per_block):
        rel = f"_raw/per_block_{i:03d}.json"
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(blk, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    for key, payload in aggregates.items():
        rel = f"_raw/aggregate_{key}.json"
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    # 2) MD 渲染
    for category, filename, key in MATERIAL_LAYOUT:
        body = _render_for_key(key, aggregates, per_block)
        fm = front_matter({**base_meta, "category": category, "kind": key})
        rel = f"{category}/{filename}"
        text = f"{fm}\n\n# {filename.replace('.md', '')}\n\n{body}\n"
        char_count = _write_text(root / rel, text)
        written.append((rel, category, key, char_count))
    return written


def _render_for_key(
    key: str, aggregates: dict[str, Any], per_block: list[dict[str, Any]]
) -> str:
    if key == "core_synopsis":
        return render_core_synopsis(aggregates.get("overview") or {})
    if key == "beat_sheet":
        return render_beat_sheet(aggregates.get("beat_sheet") or {})
    if key == "protagonist_arc":
        return render_protagonist_arc(aggregates.get("protagonist_arc") or {})
    if key == "main_character":
        return render_main_character(aggregates.get("main_character") or {})
    if key == "supporting_characters":
        return render_supporting_characters(
            aggregates.get("supporting_characters") or []
        )
    if key == "relation_modules":
        return render_relation_modules(aggregates.get("relations") or {})
    if key == "worldbuilding":
        return render_worldbuilding(aggregates.get("worldbuilding") or {})
    if key == "foreshadowing":
        return render_foreshadowing(aggregates.get("foreshadowing") or {})
    if key == "highlight_scenes":
        return render_highlight_scenes(per_block)
    if key == "language_samples":
        return render_language_samples(per_block)
    if key == "block_summaries":
        return render_block_summaries(per_block)
    return "_待补全_"


__all__ = (
    "MATERIAL_LAYOUT",
    "write_material_library",
    "front_matter",
    "render_core_synopsis",
    "render_beat_sheet",
    "render_protagonist_arc",
    "render_main_character",
    "render_supporting_characters",
    "render_relation_modules",
    "render_worldbuilding",
    "render_foreshadowing",
    "render_highlight_scenes",
    "render_language_samples",
    "render_block_summaries",
)
