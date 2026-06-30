"""Pydantic schemas for the unified model configuration module."""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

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


class ModelConfigTestRequest(BaseModel):
    """测试已保存模型连通性的请求体。

    只需传入 ``model_id``，后端从数据库读取对应配置发起一次轻量探测，
    返回 ``ok`` / ``status_code`` / ``elapsed_ms`` / ``message``。
    """

    model_id: str = Field(
        ...,
        pattern=r"^mdl_\d+$",
        description="已保存模型的公共 ID（形如 ``mdl_1``）",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "model_id": "mdl_1",
            },
        }
    )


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

    id: str = Field(..., description="模型公共 ID（形如 ``mdl_3``）")
    created_at: str
    updated_at: str
    api_key_masked: str = Field(default="", description="脱敏后的 API Key 预览")


class ModelConfigTestResult(BaseModel):
    """连通性测试结果。"""

    ok: bool
    status_code: int | None = None
    elapsed_ms: int = 0
    message: str = ""
    content: str = Field(
        default="",
        description="模型返回的文本内容（仅 ``text`` 块，即用户可见的最终回复）",
    )
    thinking: str = Field(
        default="",
        description="模型的思考/推理内容（Anthropic ``thinking`` 块或类似扩展思考字段），与正文分开存储",
    )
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

    id: str = Field(..., description="小说公共 ID（形如 ``nov_5``）")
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

    id: str = Field(..., description="章节公共 ID（形如 ``chp_12``）")
    novel_id: str = Field(..., description="所属小说公共 ID（形如 ``nov_5``）")
    order_index: int
    title: str
    char_count: int


class NovelDetail(NovelOut):
    chapters: list[ChapterOut] = Field(default_factory=list)


class ChapterContent(BaseModel):
    id: str = Field(..., description="章节公共 ID（形如 ``chp_12``）")
    novel_id: str = Field(..., description="所属小说公共 ID（形如 ``nov_5``）")
    order_index: int
    title: str
    content: str
    prev_id: str | None = Field(default=None, description="上一章公共 ID（形如 ``chp_11``）")
    next_id: str | None = Field(default=None, description="下一章公共 ID（形如 ``chp_13``）")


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
    replace: bool = Field(
        default=False,
        description="若同书名已存在：true=删除旧记录+素材再写入；false=自动追加 (1)(2) 后缀",
    )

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
    chapter_id: str = Field(..., description="命中的章节公共 ID（形如 ``chp_12``）")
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
    novel_id: str = Field(
        ...,
        pattern=r"^nov_\d+$",
        description="源小说公共 ID（形如 ``nov_5``）",
    )
    model_id: str | None = Field(
        default=None,
        pattern=r"^mdl_\d+$",
        description="LLM 公共 ID（形如 ``mdl_3``），空则走默认 llm",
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

    id: str = Field(..., description="块公共 ID（形如 ``blk_99``）")
    job_id: str = Field(..., description="所属任务公共 ID（形如 ``job_3``）")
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

    id: str = Field(..., description="任务公共 ID（形如 ``job_3``）")
    novel_id: str = Field(..., description="源小说公共 ID（形如 ``nov_5``）")
    model_id: str | None = Field(default=None, description="LLM 公共 ID（形如 ``mdl_3``）")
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

    id: str = Field(..., description="任务公共 ID（形如 ``job_3``）")
    novel_id: str = Field(..., description="源小说公共 ID（形如 ``nov_5``）")
    model_id: str | None = Field(default=None, description="LLM 公共 ID（形如 ``mdl_3``）")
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

    id: str = Field(..., description="素材公共 ID（形如 ``mat_a8f1``）")
    job_id: str = Field(..., description="所属任务公共 ID（形如 ``job_3``）")
    novel_id: str = Field(..., description="所属小说公共 ID（形如 ``nov_5``）")
    rel_path: str
    category: str
    title: str
    phase: MaterialPhase
    char_count: int
    front_matter: str
    # 解析后的 front_matter（dict）。支持新格式（JSON）与旧格式
    # "category=...;key=..."。
    front_matter_meta: dict[str, Any] = Field(
        default_factory=dict,
        description="front_matter 字段解析后的字典，UI 可直接读取 category/key 等",
    )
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
        description=(
            "输入项定义：[{key, label, kind, default, options?, required?, min?, max?, pattern?, placeholder?, help?}]。"
            "其中 kind=text/textarea/number；min/max 仅对 number 生效；pattern 为可选正则。"
        ),
    )
    notes: str = ""


class SkillRunRequest(BaseModel):
    skill_id: str = Field(..., min_length=1, max_length=64)
    novel_ids: list[Annotated[str, Field(pattern=r"^nov_\d+$")]] = Field(
        default_factory=list,
        description="参与运行的素材库公共 ID（形如 ``['nov_5', 'nov_7']``），多用于融合等场景；空表示由 skill 自行决定",
    )
    material_paths: list[str] = Field(
        default_factory=list,
        description="显式指定要加载的素材相对路径，覆盖默认 required_files",
    )
    inputs: dict[str, str] = Field(default_factory=dict)
    model_id: str | None = Field(
        default=None,
        pattern=r"^mdl_\d+$",
        description="LLM 公共 ID（形如 ``mdl_3``），空则走默认 llm",
    )


class SkillRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str = Field(..., description="运行记录公共 ID（形如 ``run_99``）")
    skill_id: str
    skill_name: str
    model_id: str | None = Field(default=None, description="LLM 公共 ID（形如 ``mdl_3``）")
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

    id: str = Field(..., description="运行记录公共 ID（形如 ``run_99``）")
    skill_id: str
    skill_name: str
    model_id: str | None = Field(default=None, description="LLM 公共 ID（形如 ``mdl_3``）")
    status: SkillStatus
    elapsed_ms: int
    created_at: str


# ---------------------------------------------------------------------------
# 创作模块：AI 章节生成
# ---------------------------------------------------------------------------
GenerationStatus = Literal[
    "pending",
    "outlining",
    "writing",
    "extracting",
    "done",
    "failed",
    "cancelled",
]
GENERATION_STATUSES: tuple[str, ...] = (
    "pending",
    "outlining",
    "writing",
    "extracting",
    "done",
    "failed",
    "cancelled",
)
GenerationChapterStatus = Literal[
    "pending",
    "writing",
    "extracting",
    "done",
    "failed",
    "skipped",
]


class NovelCreationRequest(BaseModel):
    """从零开始 AI 创作小说的元信息（不要求上传 txt）。"""

    title: str = Field(..., min_length=1, max_length=255)
    author: str = Field(default="", max_length=128)
    genre: str = Field(default="", max_length=64, description="题材/类型，如：玄幻、言情、科幻")
    logline: str = Field(..., min_length=1, max_length=1024, description="一句话故事梗概")
    worldview: str = Field(default="", max_length=4096, description="世界观与背景设定")
    protagonist: str = Field(default="", max_length=1024, description="主角简介")
    total_chapters: int = Field(default=10, ge=1, le=200)
    target_word_count: int = Field(default=2000, ge=200, le=20000)
    style_hint: str = Field(default="", max_length=512, description="风格提示，如：仿鲁迅、冷硬派、轻松日常")
    model_id: str | None = Field(default=None, pattern=r"^mdl_\d+$")

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("书名不能为空")
        return value


class ChapterGenerationCreate(BaseModel):
    """在已有小说上启动一次章节生成任务。"""

    title: str = Field(default="", max_length=128, description="本次任务名，留空自动生成")
    start_chapter: int = Field(default=0, ge=0, description="从哪一章开始生成（0=续接末尾）")
    total_chapters: int = Field(default=3, ge=1, le=50)
    target_word_count: int = Field(default=2000, ge=200, le=20000)
    style_hint: str = Field(default="", max_length=512)
    model_id: str | None = Field(default=None, pattern=r"^mdl_\d+$")
    outline_json: str | None = Field(
        default=None,
        description="可选：直接提供完整大纲（JSON 数组），跳过 outline 阶段",
    )


class GenerationChapterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    generation_id: str
    novel_id: str
    chapter_id: str | None = None
    order_index: int
    title: str
    target_word_count: int
    status: GenerationChapterStatus
    content: str
    error_message: str
    elapsed_ms: int
    created_at: str
    updated_at: str


class GenerationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str = Field(..., description="生成任务公共 ID（形如 ``gen_3``）")
    novel_id: str
    model_id: str | None = None
    title: str
    total_chapters: int
    target_word_count: int
    style_hint: str
    status: GenerationStatus
    current_chapter: int
    progress: float
    stage_label: str
    outline_json: str
    error_message: str
    elapsed_ms: int
    started_at: str
    finished_at: str
    created_at: str
    updated_at: str
    chapters: list[GenerationChapterOut] = Field(default_factory=list)


class GenerationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    novel_id: str
    model_id: str | None = None
    title: str
    total_chapters: int
    status: GenerationStatus
    current_chapter: int
    progress: float
    stage_label: str
    error_message: str
    elapsed_ms: int
    created_at: str
    updated_at: str


class GenerationChapterGenerateRequest(BaseModel):
    """在已有大纲基础上对指定章节序号生成正文。"""

    target_word_count: int = Field(default=2000, ge=200, le=20000)
    style_hint: str = Field(default="", max_length=512)
    model_id: str | None = Field(default=None, pattern=r"^mdl_\d+$")
    regenerate: bool = Field(
        default=False,
        description="若该章已有内容：true=覆盖；false=跳过",
    )


# ---------------------------------------------------------------------------
# Story Prompt Pack / Workflow Pack schemas
# ---------------------------------------------------------------------------
ArtifactKind = Literal["setting", "outline", "chapter", "tracking", "note", "analysis", "revision", "asset"]
ArtifactSource = Literal["manual", "ai_generated", "imported", "extracted", "revision"]


class StoryPackSkillOut(BaseModel):
    id: str
    name: str
    entry: str
    references: list[str] = Field(default_factory=list)


class StoryPackOut(BaseModel):
    id: str
    name: str
    version: str
    source: str = ""
    license: str = ""
    description: str = ""
    skills: list[StoryPackSkillOut] = Field(default_factory=list)


class ProjectArtifactBase(BaseModel):
    rel_path: str = Field(..., min_length=1, max_length=512)
    kind: ArtifactKind = "note"
    title: str = Field(default="", max_length=255)
    content: str = ""
    source: ArtifactSource = "manual"


class ProjectArtifactCreate(ProjectArtifactBase):
    pass


class ProjectArtifactUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    content: str | None = None
    kind: ArtifactKind | None = None
    source: ArtifactSource | None = None


class ProjectArtifactOut(ProjectArtifactBase):
    model_config = ConfigDict(from_attributes=True)

    id: str
    novel_id: str
    version: int
    created_at: str
    updated_at: str


class StoryWorkflowRequest(BaseModel):
    pack_id: str = Field(default="oh-story", max_length=64)
    skill_id: str = Field(..., max_length=64)
    action: str = Field(..., max_length=64, description="outline / deslop / import 等")
    inputs: dict[str, Any] = Field(default_factory=dict)
    model_id: str | None = Field(default=None, pattern=r"^mdl_\d+$")
    artifact_paths: list[str] = Field(default_factory=list)


class StoryWorkflowOut(BaseModel):
    output: str
    prompt: str
    artifacts: list[ProjectArtifactOut] = Field(default_factory=list)