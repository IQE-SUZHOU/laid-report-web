"""add email smtp settings

Revision ID: c7a4e2b91f30
Revises: 9f3c2a1b7d4e
Create Date: 2026-12-18 12:00:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c7a4e2b91f30'
down_revision: Union[str, Sequence[str], None] = '9f3c2a1b7d4e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'email_smtp_settings',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('host', sa.String(length=255), nullable=False),
        sa.Column('port', sa.Integer(), nullable=False),
        sa.Column('security', sa.String(length=16), nullable=False),
        sa.Column('username', sa.String(length=512), nullable=False),
        sa.Column('password', sa.String(length=512), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "security IN ('starttls', 'ssl', 'none')",
            name='ck_email_smtp_settings_security',
        ),
        sa.CheckConstraint(
            'port >= 1 AND port <= 65535',
            name='ck_email_smtp_settings_port',
        ),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade() -> None:
    op.drop_table('email_smtp_settings')
