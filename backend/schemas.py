"""Pydantic schemas for the unified model configuration module."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------
ProviderType = Literal["openai", "anthropic", "custom_http"]
ModelType = Literal["llm", "image", "video", "audio", "embedding", "multimodal"]

PROVIDER_TYPES: tuple[str, ...] = ("openai", "anthropic", "custom_http")
MODEL_TYPES: tuple[str, ...] = (
    "llm",
    "image",
    "video",
    "audio",
    "embedding",
    "multimodal",
)


def _utcnow_iso() -> str:
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"


# ---------------------------------------------------------------------------
# Unified model configuration schemas
# ---------------------------------------------------------------------------
class ModelConfigBase(BaseModel):
    """统一模型配置：每个模型自包含展示名、连接信息、接口协议与模型类型。"""

    name: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="模型名称（展示用，全局唯一）",
    )
    model_name: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="模型连接名称（远端模型 ID，例如 gpt-4o、claude-3-5-sonnet）",
    )
    base_url: str = Field(
        default="",
        max_length=512,
        description="模型连接 URL（OpenAI/Anthropic 时填 API 根地址；自定义 HTTP 时为入口地址）",
    )
    api_key: str = Field(
        default="",
        max_length=512,
        description="模型连接 Key",
    )
    provider_type: ProviderType = Field(
        ...,
        description="接口类型（API 协议规范）：openai / anthropic / custom_http",
    )
    model_type: ModelType = Field(
        ...,
        description="模型类型：llm / image / video / audio / embedding / multimodal",
    )
    enabled: bool = Field(default=True, description="是否启用")
    extra_headers: dict[str, str] = Field(
        default_factory=dict,
        description="自定义 HTTP 请求头（custom_http 接口类型时使用）",
    )
    parameters: dict[str, Any] = Field(
        default_factory=dict,
        description="推理参数（如 temperature、max_tokens，仅 openai/anthropic 生效）",
    )
    extra_config: dict[str, Any] = Field(
        default_factory=dict,
        description="扩展配置（如 region、超时等，custom_http 可用于路径/方法等自定义）",
    )
    request_path: str = Field(
        default="",
        max_length=256,
        description="自定义请求路径（仅 custom_http 使用）",
    )
    is_default: bool = Field(
        default=False, description="设为该模型类型的默认模型"
    )
    remark: str = Field(default="", max_length=512, description="备注")

    @field_validator("name", "model_name")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("字段不能为空")
        return value


class ModelConfigCreate(ModelConfigBase):
    """新增模型配置请求体。"""


class ModelConfigTestRequest(ModelConfigCreate):
    """测试连通性请求体。

    - ``model_id`` 存在时：使用数据库中已保存的模型配置（其余字段忽略）。
    - ``model_id`` 为空时：按请求体字段直接测试候选配置。
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "preview",
                "model_name": "gpt-4o-mini",
                "base_url": "https://api.openai.com/v1",
                "api_key": "sk-your-api-key",
                "provider_type": "openai",
                "model_type": "llm",
                "enabled": True,
                "is_default": False,
                "extra_headers": {"X-Org": "demo"},
                "parameters": {"temperature": 0.7, "max_tokens": 2048},
                "extra_config": {"region": "us-east-1", "timeout": 30},
                "request_path": "",
                "remark": "连通性预览测试",
            },
            "examples": [
                {
                    "summary": "OpenAI 兼容接口",
                    "value": {
                        "name": "preview-openai",
                        "model_name": "gpt-4o-mini",
                        "base_url": "https://api.openai.com/v1",
                        "api_key": "sk-your-api-key",
                        "provider_type": "openai",
                        "model_type": "llm",
                        "parameters": {"temperature": 0.7, "max_tokens": 256},
                    },
                },
                {
                    "summary": "Anthropic 接口",
                    "value": {
                        "name": "preview-anthropic",
                        "model_name": "claude-3-5-sonnet-20241022",
                        "base_url": "https://api.anthropic.com",
                        "api_key": "sk-ant-your-api-key",
                        "provider_type": "anthropic",
                        "model_type": "llm",
                        "parameters": {"max_tokens": 256},
                    },
                },
                {
                    "summary": "自定义 HTTP",
                    "value": {
                        "name": "preview-custom",
                        "model_name": "my-custom-model",
                        "base_url": "https://example.com/api",
                        "api_key": "",
                        "provider_type": "custom_http",
                        "model_type": "llm",
                        "request_path": "/v1/chat",
                        "extra_headers": {"X-Org": "demo", "X-Trace": "1"},
                        "extra_config": {"method": "POST"},
                    },
                },
                {
                    "summary": "按 model_id 复用已保存模型",
                    "value": {"model_id": 1},
                },
            ],
        }
    )

    model_id: int | None = Field(default=None, description="已保存模型的 model_id；为空时按本请求体测试")


class ModelConfigUpdate(BaseModel):
    """局部更新模型配置，未传字段保持不变。"""

    name: str | None = Field(default=None, min_length=1, max_length=64)
    model_name: str | None = Field(default=None, min_length=1, max_length=128)
    base_url: str | None = Field(default=None, max_length=512)
    api_key: str | None = Field(default=None, max_length=512)
    provider_type: ProviderType | None = None
    model_type: ModelType | None = None
    enabled: bool | None = None
    extra_headers: dict[str, str] | None = None
    parameters: dict[str, Any] | None = None
    extra_config: dict[str, Any] | None = None
    request_path: str | None = Field(default=None, max_length=256)
    is_default: bool | None = None
    remark: str | None = Field(default=None, max_length=512)

    @field_validator("name", "model_name")
    @classmethod
    def _strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("字段不能为空")
        return value


class ModelConfigOut(ModelConfigBase):
    """统一对外返回的模型配置。"""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., description="model_id")
    created_at: str
    updated_at: str
    api_key_masked: str = Field(default="", description="脱敏后的 API Key 预览")


class ModelConfigTestResult(BaseModel):
    """连通性测试结果。"""

    ok: bool
    status_code: int | None = None
    elapsed_ms: int = 0
    message: str = ""
    sample: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# Helpers exposed for services
# ---------------------------------------------------------------------------
def utcnow_iso() -> str:
    """Return a stable ISO timestamp string used for created_at/updated_at."""
    return _utcnow_iso()


def mask_key(api_key: str) -> str:
    """Return a UI-safe preview of an API key."""
    if not api_key:
        return ""
    if len(api_key) <= 8:
        return "*" * len(api_key)
    return f"{api_key[:4]}***{api_key[-4:]}"


# ---------------------------------------------------------------------------
# Novel module schemas
# ---------------------------------------------------------------------------
NovelParseStatus = Literal["pending", "parsing", "ready", "failed"]

NOVEL_PARSE_STATUSES: tuple[str, ...] = ("pending", "parsing", "ready", "failed")


class NovelBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    author: str = Field(default="", max_length=128)
    remark: str = Field(default="", max_length=512)

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("书名不能为空")
        return value


class NovelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    author: str
    source_filename: str
    encoding: str
    size_bytes: int
    total_chars: int
    chapter_count: int
    parse_status: NovelParseStatus
    parse_error: str
    remark: str
    content_version: int
    created_at: str
    updated_at: str


class ChapterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    novel_id: int
    order_index: int
    title: str
    char_count: int


class NovelDetail(NovelOut):
    chapters: list[ChapterOut] = Field(default_factory=list)


class ChapterContent(BaseModel):
    id: int
    novel_id: int
    order_index: int
    title: str
    content: str
    prev_id: int | None = None
    next_id: int | None = None


class NovelUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    author: str | None = Field(default=None, max_length=128)
    remark: str | None = Field(default=None, max_length=512)

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("书名不能为空")
        return value


class NovelImportPath(BaseModel):
    path: str = Field(..., min_length=1, max_length=1024)
    title: str | None = Field(default=None, max_length=255)
    author: str | None = Field(default=None, max_length=128)

    @field_validator("path")
    @classmethod
    def _strip_path(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("文件路径不能为空")
        return value


class ChapterEdit(BaseModel):
    content: str = Field(..., description="编辑后的章节正文（含或不含原标题行均可）")


class ReparseRequest(BaseModel):
    pattern: str | None = Field(
        default=None,
        max_length=512,
        description="自定义章节匹配正则（多行模式），留空使用默认规则",
    )


class SearchMatch(BaseModel):
    offset_in_chapter: int
    snippet: str


class SearchHit(BaseModel):
    chapter_id: int
    order_index: int
    title: str
    matches: list[SearchMatch]
    match_count: int


# ---------------------------------------------------------------------------
# 提取模块（Extraction）schemas
# ---------------------------------------------------------------------------
ExtractionStatus = Literal[
    "pending",
    "chunking",
    "extracting",
    "aggregating",
    "writing",
    "done",
    "failed",
    "cancelled",
]

EXTRACTION_STATUSES: tuple[str, ...] = (
    "pending",
    "chunking",
    "extracting",
    "aggregating",
    "writing",
    "done",
    "failed",
    "cancelled",
)

MaterialPhase = Literal["per_block", "aggregate", "final"]
MATERIAL_PHASES: tuple[str, ...] = ("per_block", "aggregate", "final")


class ExtractionJobCreate(BaseModel):
    novel_id: int = Field(..., description="源小说 id")
    model_id: int | None = Field(
        default=None, description="使用的 LLM 配置 id；空则走默认 llm"
    )
    job_name: str = Field(default="", max_length=128)
    chunk_chars: int = Field(default=50_000, ge=2_000, le=200_000)
    overlap_chars: int = Field(default=800, ge=0, le=5_000)
    max_blocks: int = Field(default=0, ge=0, le=200)
    chapter_pattern: str | None = Field(
        default=None,
        max_length=512,
        description="可选自定义章节正则；空则使用默认 / 现有解析结果",
    )


class ExtractionBlockOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: int
    block_index: int
    start_offset: int
    end_offset: int
    char_count: int
    chapter_range: str
    status: str
    error_message: str
    attempts: int


class ExtractionJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    novel_id: int
    model_id: int | None
    job_name: str
    chunk_chars: int
    overlap_chars: int
    max_blocks: int
    status: ExtractionStatus
    progress: float
    stage_label: str
    total_blocks: int
    done_blocks: int
    error_message: str
    material_root: str
    started_at: str
    finished_at: str
    created_at: str
    updated_at: str
    blocks: list[ExtractionBlockOut] = Field(default_factory=list)


class ExtractionJobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    novel_id: int
    model_id: int | None
    job_name: str
    status: ExtractionStatus
    progress: float
    stage_label: str
    total_blocks: int
    done_blocks: int
    error_message: str
    material_root: str
    started_at: str
    finished_at: str
    created_at: str
    updated_at: str


class MaterialFileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: int
    novel_id: int
    rel_path: str
    category: str
    title: str
    phase: MaterialPhase
    char_count: int
    front_matter: str
    created_at: str
    updated_at: str


class MaterialContentOut(BaseModel):
    rel_path: str
    content: str
    char_count: int


class MaterialUpdate(BaseModel):
    content: str = Field(..., description="覆盖保存的素材内容（YAML 头会被保留）")


# ---------------------------------------------------------------------------
# 使用模块（Skills）schemas
# ---------------------------------------------------------------------------
SkillStatus = Literal["pending", "running", "done", "failed"]
SKILL_STATUSES: tuple[str, ...] = ("pending", "running", "done", "failed")


class SkillDefinition(BaseModel):
    """技能元数据（前端动态生成表单）。"""

    id: str
    name: str
    description: str
    triggers: list[str]
    required_files: list[str]
    optional_files: list[str] = Field(default_factory=list)
    inputs: list[dict] = Field(
        default_factory=list,
        description="输入项定义：[{key, label, kind, default, options?, required?}]",
    )
    notes: str = ""


class SkillRunRequest(BaseModel):
    skill_id: str = Field(..., min_length=1, max_length=64)
    novel_ids: list[int] = Field(
        default_factory=list,
        description="参与运行的素材库（novel_id），多用于融合等场景；空表示由 skill 自行决定",
    )
    material_paths: list[str] = Field(
        default_factory=list,
        description="显式指定要加载的素材相对路径，覆盖默认 required_files",
    )
    inputs: dict[str, str] = Field(default_factory=dict)
    model_id: int | None = None


class SkillRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    skill_id: str
    skill_name: str
    model_id: int | None
    status: SkillStatus
    elapsed_ms: int
    error_message: str
    inputs_json: str
    loaded_files_json: str
    output: str
    created_at: str
    updated_at: str


class SkillRunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    skill_id: str
    skill_name: str
    model_id: int | None
    status: SkillStatus
    elapsed_ms: int
    created_at: str