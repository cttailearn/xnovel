"""Story workflow：把 oh-story Prompt Pack 转为 xnovel 内部工作流。"""
from __future__ import annotations

import json
from typing import Any

from core.id_types import parse_model
from schemas import ProjectArtifactCreate, StoryWorkflowOut, StoryWorkflowRequest
from services.llm import chat_completion, chat_completion_json
from services.novels import get_novel
from services.story_artifacts import get_artifact, list_artifacts, upsert_artifact
from services.story_pack import build_skill_context


class StoryWorkflowInvalid(ValueError):
    pass


def _artifact_context(novel_id: int, paths: list[str]) -> str:
    parts: list[str] = []
    for rel in paths:
        try:
            art = get_artifact(novel_id, rel)
            parts.append(f"## {art.rel_path}\n\n{art.content}")
        except Exception:
            continue
    return "\n\n---\n\n".join(parts)


def _default_context(novel_id: int) -> str:
    arts = list_artifacts(novel_id)
    picked = [a for a in arts if a.rel_path in {
        "设定/题材定位.md",
        "设定/关系.md",
        "设定/角色/主角.md",
        "大纲/大纲.md",
        "追踪/伏笔.md",
        "追踪/时间线.md",
    }]
    return "\n\n---\n\n".join(f"## {a.rel_path}\n\n{a.content[:3000]}" for a in picked)


def _render_prompt(novel_id: int, payload: StoryWorkflowRequest) -> str:
    novel = get_novel(novel_id)
    skill_context = build_skill_context(payload.pack_id, payload.skill_id)
    selected_context = _artifact_context(novel_id, payload.artifact_paths) if payload.artifact_paths else _default_context(novel_id)
    inputs = json.dumps(payload.inputs or {}, ensure_ascii=False, indent=2)
    return f"""{skill_context}

---

# xnovel 当前项目

- novel_id: {novel.id}
- title: {novel.title}
- author: {novel.author}
- remark: {novel.remark}

# 已选项目上下文

{selected_context or '（暂无项目文件）'}

# 用户输入

```json
{inputs}
```

# 执行要求

你正在 xnovel 内部执行 `{payload.skill_id}` 的 `{payload.action}` 工作流。
如需生成或修改项目文件，请输出严格 JSON，格式为：

```json
{{
  "output": "面向用户的总结 Markdown",
  "artifacts": [
    {{
      "rel_path": "大纲/大纲.md",
      "kind": "outline",
      "title": "全书大纲",
      "content": "Markdown 内容"
    }}
  ]
}}
```

不要输出 JSON 以外的解释文字。
"""


def run_workflow(novel_id: int, payload: StoryWorkflowRequest) -> StoryWorkflowOut:
    prompt = _render_prompt(novel_id, payload)
    model_internal_id = parse_model(payload.model_id) if payload.model_id else None
    try:
        data = chat_completion_json(
            [{"role": "user", "content": prompt}],
            model_id=model_internal_id,
            temperature=0.7,
            max_tokens=8192,
        )
    except Exception:
        text = chat_completion(
            [{"role": "user", "content": prompt}],
            model_id=model_internal_id,
            temperature=0.7,
            max_tokens=8192,
        )
        return StoryWorkflowOut(output=text, prompt=prompt, artifacts=[])

    if not isinstance(data, dict):
        raise StoryWorkflowInvalid("workflow 输出不是 JSON 对象")
    artifacts_out = []
    for item in data.get("artifacts") or []:
        if not isinstance(item, dict) or not item.get("rel_path"):
            continue
        art = upsert_artifact(
            novel_id,
            ProjectArtifactCreate(
                rel_path=item["rel_path"],
                kind=item.get("kind") or "note",
                title=item.get("title") or "",
                content=item.get("content") or "",
                source="ai_generated",
            ),
        )
        artifacts_out.append(art)
    return StoryWorkflowOut(output=data.get("output") or "", prompt=prompt, artifacts=artifacts_out)


__all__ = ("StoryWorkflowInvalid", "run_workflow")
