"""Add supported_reasoning_efforts to user_models.

Some OpenAI-compatible gateways expose a different reasoning-effort vocabulary
than DeerFlow's internal minimal/low/medium/high (for example
``low/medium/xhigh``) and reject unknown values with HTTP 400.

``supported_reasoning_efforts`` stores the model-specific allow-list as a JSON
array in a nullable text column. NULL means "not declared" so the factory falls
back to the provider protocol default.

Revision ID: 2026_12_02_umodel_efforts
Revises: 2026_11_24_gaia_reasoning_off
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "2026_12_02_umodel_efforts"
down_revision = "2026_11_24_gaia_reasoning_off"
branch_labels = None
depends_on = None


def _column_names(table_name: str) -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table_name)}


def upgrade() -> None:
    if "user_models" not in sa.inspect(op.get_bind()).get_table_names():
        return

    if "supported_reasoning_efforts" not in _column_names("user_models"):
        op.add_column(
            "user_models",
            sa.Column("supported_reasoning_efforts", sa.Text(), nullable=True),
        )


def downgrade() -> None:
    if "user_models" not in sa.inspect(op.get_bind()).get_table_names():
        return

    if "supported_reasoning_efforts" in _column_names("user_models"):
        op.drop_column("user_models", "supported_reasoning_efforts")
