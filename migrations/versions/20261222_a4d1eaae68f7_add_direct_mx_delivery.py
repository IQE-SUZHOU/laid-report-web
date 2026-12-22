"""add direct mx delivery

Revision ID: a4d1eaae68f7
Revises: 9a1c4e7b2f55
Create Date: 2026-12-22 11:24:39.474787
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a4d1eaae68f7"
down_revision: Union[str, Sequence[str], None] = "9a1c4e7b2f55"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "email_smtp_settings",
        sa.Column("direct_mx", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("email_smtp_settings", "direct_mx")
