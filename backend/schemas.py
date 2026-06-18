"""Pydantic schemas for the model configuration module."""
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
# Provider schemas
# ---------------------------------------------------------------------------
class ProviderBase(BaseModel):
    """Common fields shared by provider create/update/read models."""

    name: str = Field(..., min_length=1, max_length=64, description="Unique provider name")
    provider_type: ProviderType = Field(..., description="openai / anthropic / custom_http")
    base_url: str = Field(default="", max_length=512, description="API root URL")
    api_key: str = Field(default="", max_length=512, description="Provider API key")
    enabled: bool = Field(default=True, description="Whether the provider is enabled")
    extra_headers: dict[str, str] = Field(
        default_factory=dict, description="Extra HTTP headers"
    )
    extra_config: dict[str, Any] = Field(
        default_factory=dict, description="Provider-specific configuration"
    )
    remark: str = Field(default="", max_length=512)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("名称不能为空")
        return value


class ProviderCreate(ProviderBase):
    """Payload for creating a provider."""


class ProviderUpdate(BaseModel):
    """Payload for partial updates. All fields optional."""

    name: str | None = Field(default=None, min_length=1, max_length=64)
    provider_type: ProviderType | None = None
    base_url: str | None = Field(default=None, max_length=512)
    api_key: str | None = Field(default=None, max_length=512)
    enabled: bool | None = None
    extra_headers: dict[str, str] | None = None
    extra_config: dict[str, Any] | None = None
    remark: str | None = Field(default=None, max_length=512)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("名称不能为空")
        return value


class ProviderOut(ProviderBase):
    """Provider payload returned to the frontend (no secrets leaked separately)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: str
    updated_at: str
    # Mask the key by default; clients can request a "reveal" if explicitly allowed.
    api_key_masked: str = Field(default="", description="Masked preview of the API key")


class ProviderTestResult(BaseModel):
    """Result of probing a provider's connectivity."""

    ok: bool
    status_code: int | None = None
    elapsed_ms: int = 0
    message: str = ""
    sample: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# Model configuration schemas
# ---------------------------------------------------------------------------
class ModelConfigBase(BaseModel):
    provider_id: int = Field(..., ge=1, description="Foreign key to model_providers.id")
    name: str = Field(..., min_length=1, max_length=64, description="Unique model name")
    model_type: ModelType = Field(
        ..., description="llm / image / video / audio / embedding / multimodal"
    )
    model_name: str = Field(..., min_length=1, max_length=128, description="Remote model id")
    request_path: str = Field(
        default="", max_length=256, description="Override API path (custom_http only)"
    )
    enabled: bool = True
    is_default: bool = Field(default=False, description="Use as the default model for the type")
    parameters: dict[str, Any] = Field(
        default_factory=dict, description="Inference parameters (temperature, max_tokens…)"
    )
    extra_config: dict[str, Any] = Field(default_factory=dict)
    remark: str = Field(default="", max_length=512)

    @field_validator("name", "model_name")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("字段不能为空")
        return value


class ModelConfigCreate(ModelConfigBase):
    """Payload for creating a model configuration."""


class ModelConfigUpdate(BaseModel):
    provider_id: int | None = Field(default=None, ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=64)
    model_type: ModelType | None = None
    model_name: str | None = Field(default=None, min_length=1, max_length=128)
    request_path: str | None = Field(default=None, max_length=256)
    enabled: bool | None = None
    is_default: bool | None = None
    parameters: dict[str, Any] | None = None
    extra_config: dict[str, Any] | None = None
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
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: str
    updated_at: str
    provider_name: str | None = Field(default=None, description="Joined from providers")
    provider_type: ProviderType | None = None


class ModelConfigTestResult(BaseModel):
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