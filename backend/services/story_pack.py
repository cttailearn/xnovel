"""Story Prompt Pack loader：加载内部 oh-story Prompt Pack。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from schemas import StoryPackOut, StoryPackSkillOut

PACK_ROOT = Path(__file__).resolve().parent.parent / "data" / "skill_packs"


class StoryPackNotFound(LookupError):
    pass


class StoryPackInvalid(ValueError):
    pass


def _pack_dir(pack_id: str) -> Path:
    path = PACK_ROOT / pack_id
    if not path.exists() or not path.is_dir():
        raise StoryPackNotFound(f"story pack {pack_id!r} 不存在")
    return path


def get_pack(pack_id: str = "oh-story") -> StoryPackOut:
    root = _pack_dir(pack_id)
    manifest = root / "manifest.json"
    if not manifest.exists():
        raise StoryPackInvalid(f"story pack {pack_id!r} 缺少 manifest.json")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    return StoryPackOut(
        id=data.get("id") or pack_id,
        name=data.get("name") or pack_id,
        version=data.get("version") or "",
        source=data.get("source") or "",
        license=data.get("license") or "",
        description=data.get("description") or "",
        skills=[StoryPackSkillOut(**s) for s in data.get("skills") or []],
    )


def list_packs() -> list[StoryPackOut]:
    if not PACK_ROOT.exists():
        return []
    out: list[StoryPackOut] = []
    for child in sorted(PACK_ROOT.iterdir()):
        if child.is_dir():
            try:
                out.append(get_pack(child.name))
            except Exception:
                continue
    return out


def get_skill(pack_id: str, skill_id: str) -> StoryPackSkillOut:
    pack = get_pack(pack_id)
    for skill in pack.skills:
        if skill.id == skill_id:
            return skill
    raise StoryPackNotFound(f"skill {skill_id!r} 不存在于 pack {pack_id!r}")


def read_pack_file(pack_id: str, rel_path: str) -> str:
    root = _pack_dir(pack_id).resolve()
    target = (root / rel_path).resolve()
    if not str(target).startswith(str(root)):
        raise StoryPackInvalid("非法 pack 文件路径")
    if not target.exists() or not target.is_file():
        raise StoryPackNotFound(f"pack 文件不存在：{rel_path}")
    return target.read_text(encoding="utf-8")


def build_skill_context(pack_id: str, skill_id: str, *, references: list[str] | None = None) -> str:
    skill = get_skill(pack_id, skill_id)
    parts = [f"# Skill: {skill.id}\n", read_pack_file(pack_id, skill.entry)]
    ref_paths = references if references is not None else skill.references
    for rel in ref_paths:
        try:
            parts.append(f"\n\n---\n\n# Reference: {rel}\n\n" + read_pack_file(pack_id, rel))
        except StoryPackNotFound:
            continue
    return "\n".join(parts)


__all__ = (
    "StoryPackNotFound",
    "StoryPackInvalid",
    "list_packs",
    "get_pack",
    "get_skill",
    "read_pack_file",
    "build_skill_context",
)
