"""Configuration for the credential-scoped public Agent API.

Covers the attachment budget split into four independent ceilings so a caller
that sends one huge image cannot starve text and vice versa. Bytes are counted
on the *model-bound* representation: text is UTF-8 bytes, images are the
materialised base64 payload, videos are reference metadata only (this release
never inlines video frames).
"""

from pydantic import BaseModel, Field


class PublicApiConfig(BaseModel):
    """Budgets applied to one public-Agent run request body."""

    text_bytes: int = Field(
        default=512_000,
        ge=1,
        description="Maximum cumulative UTF-8 bytes of all text parts in one message.",
    )
    image_bytes: int = Field(
        default=4_000_000,
        ge=1,
        description=(
            "Maximum cumulative image bytes (base64 payload, i.e. inline data URIs "
            "plus materialised file_path images) in one message."
        ),
    )
    video_bytes: int = Field(
        default=2_000,
        ge=0,
        description=(
            "Maximum cumulative bytes of video references in one message. Video is "
            "reference-only in this release (no inline base64, no frame sampling)."
        ),
    )
    total_bytes: int = Field(
        default=8_000_000,
        ge=1,
        description="Maximum cumulative bytes across every part type in one message.",
    )
