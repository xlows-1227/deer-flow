from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ProviderType = Literal["gaia", "openai", "anthropic"]
ThinkingProtocol = Literal["none", "qwen"]

PROVIDER_USE_MAP: dict[ProviderType, str] = {
    "gaia": "langchain_openai:ChatOpenAI",
    "openai": "langchain_openai:ChatOpenAI",
    "anthropic": "langchain_anthropic:ChatAnthropic",
}

DEFAULT_BASE_URLS: dict[ProviderType, str] = {
    "gaia": "http://api.llm.prd.yumc.local/v1",
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
}

MASKED_API_KEY = "***"


class UserModelRecord(BaseModel):
    id: str
    user_id: str
    name: str
    display_name: str | None = None
    provider: ProviderType
    model: str
    base_url: str | None = None
    enabled: bool = True
    supports_thinking: bool = False
    supports_reasoning_effort: bool = False
    supports_vision: bool = False
    # Legacy column, kept for wire compatibility only. The value is derived
    # from the provider, so the persisted column is no longer authoritative.
    thinking_protocol: ThinkingProtocol = "none"
    capability_warnings: list[str] = Field(default_factory=list)
    has_api_key: bool = False
    api_key_last_four: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class UserModelCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    display_name: str | None = Field(default=None, max_length=160)
    provider: ProviderType
    model: str = Field(..., min_length=1, max_length=128)
    base_url: str | None = Field(default=None, max_length=512)
    api_key: str | None = Field(default=None, max_length=512)
    enabled: bool = True
    supports_thinking: bool | None = Field(
        default=None,
        description="Whether the model supports thinking. Defaults to the provider capability when omitted.",
    )
    supports_vision: bool | None = Field(
        default=None,
        description="Whether the model accepts image inputs directly. Defaults to false.",
    )
    # Accepted but ignored: the reasoning-effort capability is derived from the
    # provider so older clients keep working without a 400.
    supports_reasoning_effort: bool | None = Field(
        default=None,
        description="Deprecated and ignored. Derived from the provider.",
    )
    thinking_protocol: ThinkingProtocol = Field(
        default="none",
        description="Deprecated and ignored. The thinking wire format is derived from the provider.",
    )


class UserModelUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    display_name: str | None = Field(default=None, max_length=160)
    provider: ProviderType | None = None
    model: str | None = Field(default=None, min_length=1, max_length=128)
    base_url: str | None = Field(default=None, max_length=512)
    api_key: str | None = Field(default=None, max_length=512)
    enabled: bool | None = None
    supports_thinking: bool | None = None
    supports_vision: bool | None = None
    # Accepted but ignored, see UserModelCreateRequest.
    supports_reasoning_effort: bool | None = Field(
        default=None,
        description="Deprecated and ignored. Derived from the provider.",
    )
    thinking_protocol: ThinkingProtocol | None = Field(
        default=None,
        description="Deprecated and ignored. The thinking wire format is derived from the provider.",
    )


class UserModelListResponse(BaseModel):
    models: list[UserModelRecord] = Field(default_factory=list)
