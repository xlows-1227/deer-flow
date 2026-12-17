"""Add supports_vision to user_models.

User-defined models had no way to declare whether they accept image inputs, so
a vision-capable gateway could not be used for images and a text-only model
would receive images it silently drops.

``supports_vision`` defaults to false: an undeclared model must be treated as
text-only, and the public API rejects image attachments with
``vision_not_supported`` until the flag is turned on.

Revision ID: 2026_12_17_umodel_vision
Revises: 2026_12_02_umodel_efforts
Create Date: 2026-12-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "2026_12_17_umodel_vision"
down_revision = "2026_12_02_umodel_efforts"
branch_labels = None
depends_on = None


def _column_names(table_name: str) -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table_name)}


def upgrade() -> None:
    if "user_models" not in sa.inspect(op.get_bind()).get_table_names():
        return

    if "supports_vision" not in _column_names("user_models"):
        op.add_column(
            "user_models",
            sa.Column("supports_vision", sa.Boolean(), nullable=False, server_default=sa.false()),
        )


def downgrade() -> None:
    if "user_models" not in sa.inspect(op.get_bind()).get_table_names():
        return

    if "supports_vision" in _column_names("user_models"):
        op.drop_column("user_models", "supports_vision")
