"""add default flag to email recipients

Revision ID: 4b8e0f2a6d17
Revises: c7a4e2b91f30
Create Date: 2026-12-18 12:30:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '4b8e0f2a6d17'
down_revision: Union[str, Sequence[str], None] = 'c7a4e2b91f30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('email_recipients', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('is_default', sa.Boolean(), nullable=False, server_default=sa.false())
        )
    op.execute(
        'UPDATE email_recipients SET is_default = TRUE '
        'WHERE id = (SELECT MIN(id) FROM email_recipients)'
    )
    with op.batch_alter_table('email_recipients', schema=None) as batch_op:
        batch_op.alter_column('is_default', server_default=None)


def downgrade() -> None:
    with op.batch_alter_table('email_recipients', schema=None) as batch_op:
        batch_op.drop_column('is_default')
