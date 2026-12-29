from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Index, String, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from deerflow.persistence.base import Base


def _now() -> datetime:
    return datetime.now(UTC)


class UserModelRow(Base):
    __tablename__ = "user_models"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(160))
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    base_url: Mapped[str | None] = mapped_column(String(512))
    api_key_ref: Mapped[str | None] = mapped_column(String(512))
    api_key_last_four: Mapped[str | None] = mapped_column(String(4))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    supports_thinking: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    supports_reasoning_effort: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Whether the model accepts image inputs directly. Off by default: a
    # text-only model must not be handed images it would silently drop.  The
    # server default mirrors the Alembic revision, so a database created from
    # the metadata and a database migrated from the previous revision behave
    # the same for rows that do not carry the column.
    supports_vision: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    # JSON array of effort labels the target model accepts (e.g. ["low","medium","xhigh"]).
    # NULL means "not declared" and lets the factory fall back to protocol defaults.
    supported_reasoning_efforts: Mapped[str | None] = mapped_column(Text)
    # Legacy: how DeerFlow tells the provider to switch thinking on/off.
    # "none" keeps the provider defaults; "qwen" sends
    # extra_body.chat_template_kwargs.enable_thinking (vLLM / Qwen template).
    # The wire format is now derived from the provider — the stored value is
    # kept for compatibility only and is not read as the source of truth.
    thinking_protocol: Mapped[str] = mapped_column(String(32), nullable=False, default="none", server_default="none")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


Index("ix_user_models_user_enabled", UserModelRow.user_id, UserModelRow.enabled)
