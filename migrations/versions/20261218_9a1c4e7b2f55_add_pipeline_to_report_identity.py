"""add pipeline to report identity and delivery snapshots

Revision ID: 9a1c4e7b2f55
Revises: 3f6d1c9b8a20
Create Date: 2026-12-18 16:00:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '9a1c4e7b2f55'
down_revision: Union[str, Sequence[str], None] = '3f6d1c9b8a20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                'pipeline',
                sa.String(length=200),
                nullable=False,
                server_default='',
            )
        )
    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.drop_constraint('uq_reports_identity', type_='unique')
        batch_op.create_unique_constraint(
            'uq_reports_identity',
            ['jenkins', 'pipeline', 'report_type', 'build_id', 'branch'],
        )
        batch_op.alter_column('pipeline', server_default=None)

    with op.batch_alter_table('email_deliveries', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                'pipeline',
                sa.String(length=200),
                nullable=False,
                server_default='',
            )
        )


def downgrade() -> None:
    with op.batch_alter_table('email_deliveries', schema=None) as batch_op:
        batch_op.drop_column('pipeline')
    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.drop_constraint('uq_reports_identity', type_='unique')
        batch_op.create_unique_constraint(
            'uq_reports_identity',
            ['jenkins', 'report_type', 'build_id', 'branch'],
        )
        batch_op.drop_column('pipeline')
