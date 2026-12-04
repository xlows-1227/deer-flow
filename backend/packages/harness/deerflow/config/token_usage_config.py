from pydantic import BaseModel, Field


class TokenUsageConfig(BaseModel):
    """Configuration for token usage tracking."""

    enabled: bool = Field(default=True, description="Enable token usage tracking middleware")
    heuristic_scale: float = Field(
        default=1.0,
        ge=0.1,
        le=3.0,
        description=(
            "Multiplier for the CJK-aware token estimate used when a model has no usable tokenizer. "
            "1.0 is calibrated for Qwen/DeepSeek-style tokenizers; raise it for models that tokenize more aggressively."
        ),
    )
